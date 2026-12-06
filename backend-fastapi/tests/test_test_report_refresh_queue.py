#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_refresh_queue.py
@Desc: 汇总刷新队列单测（静默期合并、单飞补算、重试与放弃、启停）
"""
import asyncio
from pathlib import Path

from app.config import settings
from core.test_report.refresh_queue import (
    SummaryRefreshQueue,
    retry_delay,
    summary_refresh_queue,
)

MAIN_PY = Path(__file__).resolve().parents[1] / "main.py"


class InstantSleep:
    """静默期睡眠立即返回，只记录睡了多少秒"""

    def __init__(self):
        self.sleeps = []

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        await asyncio.sleep(0)


class GatedSleep:
    """睡眠时挂起、等测试放行：模拟静默期内又来了上报"""

    def __init__(self):
        self.sleeps = []
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.entered.set()
        await self.release.wait()


def make_queue(refresh, max_retries=2, retry_base_seconds=5, sleep=None):
    """静默期固定 2 秒（默认值）；重试基数可调小，避免测试真等 5 秒"""
    time = InstantSleep()
    queue = SummaryRefreshQueue(
        refresh=refresh,
        debounce_seconds=2,
        max_retries=max_retries,
        retry_base_seconds=retry_base_seconds,
        sleep=sleep or time.sleep,
    )
    return queue, time


async def wait_until(condition):
    for _ in range(1000):
        if condition():
            return
        await asyncio.sleep(0.001)
    raise AssertionError("条件在预期时间内没有满足")


async def wait_idle(queue):
    await wait_until(lambda: queue.is_idle)


async def test_requests_arriving_during_debounce_are_merged():
    """取出任务后先等静默期：这期间同任务的连续上报合成一次计算"""
    calls = []

    async def refresh(task_id):
        calls.append(task_id)

    gate = GatedSleep()
    queue, _ = make_queue(refresh, sleep=gate.sleep)
    queue.start()
    try:
        queue.request("t1")
        await gate.entered.wait()  # 消费者已取出 t1，正处在静默期
        queue.request("t1")
        queue.request("t1")  # 静默期内又来了两个文件
        gate.release.set()
        await wait_idle(queue)
    finally:
        await queue.stop()

    assert calls == ["t1"]
    assert gate.sleeps == [2]


async def test_request_during_compute_triggers_one_follow_up():
    """计算进行中又来了上报：只补算一次"""
    calls = []
    entered = asyncio.Event()
    release = asyncio.Event()

    async def refresh(task_id):
        calls.append(task_id)
        if len(calls) == 1:
            entered.set()
            await release.wait()

    queue, _ = make_queue(refresh)
    queue.start()
    try:
        queue.request("t1")
        await entered.wait()  # 第一次计算进行中
        queue.request("t1")
        queue.request("t1")
        release.set()
        await wait_idle(queue)
    finally:
        await queue.stop()

    assert calls == ["t1", "t1"]


async def test_failure_retries_then_succeeds():
    calls = []

    async def refresh(task_id):
        calls.append(task_id)
        if len(calls) <= 2:
            raise RuntimeError("数据库抖动")

    queue, time = make_queue(refresh, max_retries=3, retry_base_seconds=0.02)
    queue.start()
    try:
        queue.request("t1")
        await wait_idle(queue)
    finally:
        await queue.stop()

    assert calls == ["t1", "t1", "t1"]
    assert time.sleeps == [2, 2, 2]  # 每次尝试前都先过静默期


def test_retry_delay_doubles_from_five_seconds():
    """重试间隔 5 秒起逐次加倍"""
    assert [retry_delay(attempts) for attempts in range(5)] == [5, 10, 20, 40, 80]


async def test_gives_up_after_max_retries():
    calls = []

    async def refresh(task_id):
        calls.append(task_id)
        raise RuntimeError("一直失败")

    queue, _ = make_queue(refresh, max_retries=2, retry_base_seconds=0.02)
    queue.start()
    try:
        queue.request("t1")
        await wait_idle(queue)
    finally:
        await queue.stop()

    assert calls == ["t1", "t1", "t1"]  # 首次 + 2 次重试
    assert queue.pending_task_ids == []


async def test_retry_wait_does_not_block_other_tasks():
    calls = []

    async def refresh(task_id):
        calls.append(task_id)
        if task_id == "broken":
            raise RuntimeError("这个任务的数据有问题")

    queue, _ = make_queue(refresh, max_retries=1, retry_base_seconds=0.2)
    queue.start()
    try:
        queue.request("broken")
        await wait_until(lambda: calls == ["broken"])  # broken 第一次失败，进入重试等待
        queue.request("healthy")
        await wait_idle(queue)
    finally:
        await queue.stop()

    assert calls == ["broken", "healthy", "broken"]  # healthy 没有陪着重试等待


async def test_requests_before_start_are_computed_once_started():
    calls = []

    async def refresh(task_id):
        calls.append(task_id)

    queue, _ = make_queue(refresh)
    queue.request("t1")  # 消费者还没启动（应用启动早期）
    assert queue.pending_task_ids == ["t1"]

    queue.start()
    try:
        await wait_idle(queue)
    finally:
        await queue.stop()

    assert calls == ["t1"]


async def test_stop_cancels_worker_and_later_requests_do_not_compute():
    calls = []

    async def refresh(task_id):
        calls.append(task_id)
        if len(calls) == 1:
            await asyncio.sleep(60)  # 第一次一直算不完

    time = InstantSleep()
    queue = SummaryRefreshQueue(refresh=refresh, debounce_seconds=0, max_retries=2, sleep=time.sleep)
    queue.start()
    queue.request("t1")
    await wait_until(lambda: calls == ["t1"])

    await queue.stop()
    queue.request("t2")
    await asyncio.sleep(0.01)

    assert calls == ["t1"]  # 停止后入队不再触发计算
    assert queue.pending_task_ids == ["t2"]  # 但任务留着，重新启动后补算

    queue.start()
    queue.request("t3")
    await wait_until(lambda: "t3" in calls)
    await queue.stop()

    assert calls == ["t1", "t2", "t3"]


async def test_request_ignores_empty_id_and_never_raises(monkeypatch):
    calls = []

    async def refresh(task_id):
        calls.append(task_id)

    queue, _ = make_queue(refresh)

    queue.request("")
    queue.request(None)
    assert queue.pending_task_ids == []

    class BrokenEvent:
        def set(self):
            raise RuntimeError("事件循环已关闭")

    monkeypatch.setattr(queue, "_wake", BrokenEvent())
    queue.request("t1")  # 内部出错也不抛到接口层

    assert queue.pending_task_ids == ["t1"]


def test_singleton_uses_default_settings():
    assert isinstance(summary_refresh_queue, SummaryRefreshQueue)
    assert summary_refresh_queue.debounce_seconds == settings.TEST_REPORT_REFRESH_DEBOUNCE_SECONDS
    assert summary_refresh_queue.max_retries == settings.TEST_REPORT_REFRESH_MAX_RETRIES


def test_lifespan_starts_and_stops_the_queue():
    """消费者随应用启动（所有 worker）并在关闭时停止"""
    source = MAIN_PY.read_text(encoding="utf-8")

    assert "summary_refresh_queue.start()" in source
    assert "await summary_refresh_queue.stop()" in source
