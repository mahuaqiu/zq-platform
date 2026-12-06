#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试报告汇总刷新队列 - 上报触发、异步、不阻塞上传

每个服务进程一个消费者：静默期合并连续上报、单飞补算、失败退避重试。
进程重启时队列里等待的任务会丢，由读时校验（summary_refresh.ensure_fresh）兜底。
"""
import asyncio
import time
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional

from app.config import settings
from app.database import AsyncSessionLocal
from core.test_report.summary_refresh import refresh_summary
from utils.background_tasks import spawn_background_task
from utils.logging_config import get_logger

logger = get_logger("test_report.refresh")

# 重试间隔的起点，逐次加倍
RETRY_BASE_SECONDS = 5


def retry_delay(attempts: int, base_seconds: float = RETRY_BASE_SECONDS) -> float:
    """第 attempts 次失败后的重试等待秒数：5、10、20、40、80"""
    return base_seconds * (2 ** attempts)


async def refresh_with_new_session(task_id: str) -> None:
    """队列默认使用的重算入口：每次重算用独立会话，不占用上传请求的会话"""
    async with AsyncSessionLocal() as db:
        await refresh_summary(db, task_id)


@dataclass
class _Pending:
    attempts: int = 0        # 已重试次数
    not_before: float = 0.0  # 早于这个时刻（monotonic）不处理，重试等待用


class SummaryRefreshQueue:
    """每进程一个的汇总刷新队列"""

    def __init__(
        self,
        refresh: Optional[Callable[[str], Awaitable[None]]] = None,
        debounce_seconds: Optional[float] = None,
        max_retries: Optional[int] = None,
        retry_base_seconds: float = RETRY_BASE_SECONDS,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._refresh = refresh if refresh is not None else refresh_with_new_session
        self.debounce_seconds = (
            debounce_seconds if debounce_seconds is not None
            else settings.TEST_REPORT_REFRESH_DEBOUNCE_SECONDS
        )
        self.max_retries = (
            max_retries if max_retries is not None
            else settings.TEST_REPORT_REFRESH_MAX_RETRIES
        )
        self._retry_base_seconds = retry_base_seconds
        self._sleep = sleep
        self._clock = clock
        self._pending: dict = {}  # task_id → _Pending，保持入队先后
        self._wake: Optional[asyncio.Event] = None
        self._worker: Optional[asyncio.Task] = None
        self._running = False
        self._active: Optional[str] = None  # 正在静默期或计算中的任务

    @property
    def pending_task_ids(self) -> list:
        """队列里的任务 ID（含正在静默期或计算中的）"""
        task_ids = list(self._pending)
        if self._active is not None and self._active not in self._pending:
            task_ids.append(self._active)
        return task_ids

    @property
    def is_idle(self) -> bool:
        return self._active is None and not self._pending

    def request(self, task_id: str) -> None:
        """入队：只动内存集合，不抛异常到接口层"""
        try:
            if not task_id:
                return
            self._pending.setdefault(task_id, _Pending())
            if self._wake is not None:
                self._wake.set()
        except Exception as e:
            logger.error(f"测试报告汇总刷新入队失败: task_project_id={task_id}, error={e}")

    def start(self) -> None:
        """随应用启动调用（每个 worker 各一次）；重复调用无效果"""
        if self._worker is not None:
            return
        self._wake = asyncio.Event()
        self._running = True
        self._worker = spawn_background_task(self._run(), name="test-report-refresh-queue")

    async def stop(self) -> None:
        """应用关闭时调用：停止消费者；还在等待的任务丢弃，由读时校验兜底"""
        self._running = False
        worker, self._worker = self._worker, None
        if worker is None:
            return
        worker.cancel()
        try:
            await worker
        except asyncio.CancelledError:
            pass

    async def _run(self) -> None:
        while self._running:
            task_id = self._peek_due()
            if task_id is None:
                await self._wait_for_work()
                continue
            self._active = task_id
            attempts = self._pending[task_id].attempts
            try:
                # 静默期：取出后先等一会儿再算，这期间同任务的新上报并进这一次计算
                if self.debounce_seconds > 0:
                    await self._sleep(self.debounce_seconds)
                # 真正开始算之前才出队：计算期间再来的上报会重新入队，算完后补算一次
                self._pending.pop(task_id, None)
                await self._refresh(task_id)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self._schedule_retry(task_id, attempts, e)
            finally:
                self._active = None

    def _peek_due(self) -> Optional[str]:
        """最早一条到期任务的 ID；都在等重试间隔时返回 None"""
        now = self._clock()
        for task_id, pending in self._pending.items():
            if pending.not_before <= now:
                return task_id
        return None

    async def _wait_for_work(self) -> None:
        """等新任务入队；有任务在等重试间隔时，最多等到它到期"""
        self._wake.clear()
        due_times = [pending.not_before for pending in self._pending.values()]
        delay = max(min(due_times) - self._clock(), 0) if due_times else None
        if not delay:
            await self._wake.wait()
            return
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=delay)
        except asyncio.TimeoutError:
            pass  # 重试到期

    def _schedule_retry(self, task_id: str, attempts: int, error: Exception) -> None:
        """重算失败：按 5 秒起逐次加倍的间隔重新排队，超过最大次数放弃（交给读时校验兜底）"""
        if attempts >= self.max_retries:
            logger.error(
                f"测试报告汇总重算失败，已放弃（已重试 {attempts} 次）: task_project_id={task_id}, error={error}"
            )
            return
        delay = retry_delay(attempts, self._retry_base_seconds)
        # 计算期间如果有新上报把它重新入队了，保留那条（立即到期），不覆盖成延后重试
        self._pending.setdefault(task_id, _Pending(attempts + 1, self._clock() + delay))
        logger.error(
            f"测试报告汇总重算失败，{delay:g} 秒后重试（第 {attempts + 1}/{self.max_retries} 次）: "
            f"task_project_id={task_id}, error={error}"
        )


# 每个进程一个；上报接口入队，应用启动时 start()、关闭时 stop()
summary_refresh_queue = SummaryRefreshQueue()
