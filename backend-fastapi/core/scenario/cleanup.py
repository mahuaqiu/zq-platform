# core/scenario/cleanup.py
"""录制会话超时兜底：draft 超 30 分钟未保存 → 强制释放 + 软删会话标记。"""
from datetime import datetime, timedelta

from sqlalchemy import select

from app.database import AsyncSessionLocal
from core.scenario.model import ScenarioScenario
from core.scenario.service import SCENARIO_MAX_OCCUPY_MINUTES
from utils.logging_config import get_logger

logger = get_logger("scheduler.scenario")

CLEANUP_JOB_ID = "scenario_recording_cleanup"
CLEANUP_INTERVAL_MINUTES = 2


async def cleanup_expired_recordings(job_code: str = None, **kwargs) -> int:
    """超时 draft：强制 release 并清空会话标记（场景保留为 draft，可重新开始录制）。"""
    cleaned = 0
    deadline = datetime.now() - timedelta(minutes=SCENARIO_MAX_OCCUPY_MINUTES)
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(ScenarioScenario).where(
                ScenarioScenario.status == "draft",
                ScenarioScenario.is_deleted == False,  # noqa: E712
                ScenarioScenario.recording_started_at.isnot(None),
                ScenarioScenario.recording_started_at < deadline,
            )
        )
        # 再校验一次阈值：查询到处理之间状态可能已被正常结束/续期，也便于单测覆盖过滤逻辑
        expired = [
            scn for scn in result.scalars()
            if scn.recording_started_at and scn.recording_started_at < deadline
        ]
        for scn in expired:
            machines = scn.machines or {}
            for user, m in machines.items():
                try:
                    from core.env_machine.pool_manager import EnvPoolManager
                    await EnvPoolManager.release_machine(db, m["id"])
                except Exception as exc:
                    logger.warning(f"超时释放失败 scenario={scn.id} machine={m['id']}: {exc}")
            # 幽灵录制防护：兜底清理必须通知旧 worker stop，否则 worker 侧 is_active 恒真，
            # 设备被他人申请后步骤仍会写入本 draft 场景。通知无 DB 依赖（独立会话），best-effort。
            if machines:
                try:
                    from core.scenario.service import _notify_worker_record
                    await _notify_worker_record(machines, scn.id, scn.recording_session_id or "", start=False)
                except Exception as exc:
                    logger.warning(f"超时清理通知 worker stop 失败 scenario={scn.id}: {exc}")
            scn.recording_session_id = None
            scn.recording_started_at = None
            scn.machines = None
            cleaned += 1
        await db.commit()
    if cleaned:
        logger.info(f"清理超时录制会话 {cleaned} 个")
    return cleaned


async def setup_scenario_scheduler() -> bool:
    from core.scheduler.service import scheduler_service
    from apscheduler.triggers.interval import IntervalTrigger

    scheduler = scheduler_service.get_scheduler()
    if not scheduler:
        logger.warning("调度器未初始化，无法设置场景清理任务")
        return False
    await scheduler.configure_task(CLEANUP_JOB_ID, func=cleanup_expired_recordings)
    await scheduler.add_schedule(
        func_or_task_id=CLEANUP_JOB_ID,
        trigger=IntervalTrigger(minutes=CLEANUP_INTERVAL_MINUTES),
        id=CLEANUP_JOB_ID,
    )
    logger.info("场景超时清理任务已注册(每 2 分钟)")
    return True
