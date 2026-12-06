#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试报告汇总刷新 - 单任务重算与读时校验
"""
from datetime import datetime
from typing import List, Optional

from sqlalchemy import desc, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from core.test_report.model import TestReportDetail, TestReportSummary, TestReportUploadLog
from core.test_report.stats import FailRecord, RawStats, compute_summary, is_stale
from core.test_report.utils import parse_task_base_name
from utils.logging_config import get_logger

logger = get_logger("test_report.service")


async def acquire_task_lock(db: AsyncSession, task_id: str) -> None:
    """
    获取该任务的事务级咨询锁，事务提交或回滚时自动释放。

    多进程下同一任务的文件可能落在不同进程上，锁保证同一任务一次只有一个进程在重算；
    后拿到锁的一定在先拿到锁的提交之后才读数据，最后写入的就是最新状态。
    """
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:task_id))"), {"task_id": task_id})


async def get_summary_any(db: AsyncSession, task_id: str) -> Optional[TestReportSummary]:
    """按任务 ID 取汇总行，已软删除的也算（重算时要识别「报告已删除」）"""
    result = await db.execute(
        select(TestReportSummary).where(TestReportSummary.task_project_id == task_id)
    )
    return result.scalar_one_or_none()


async def load_raw_stats(db: AsyncSession, task_id: str) -> RawStats:
    """读取一个任务的原始数据：上传日志按轮次计数、失败明细逐条"""
    upload_filters = (
        TestReportUploadLog.task_project_id == task_id,
        TestReportUploadLog.is_deleted.is_(False),
    )
    round_result = await db.execute(
        select(TestReportUploadLog.round, func.count())
        .where(*upload_filters)
        .group_by(TestReportUploadLog.round)
    )
    upload_round_counts = {round_no: count for round_no, count in round_result.all()}

    time_result = await db.execute(
        select(
            func.min(TestReportUploadLog.upload_time),
            func.max(TestReportUploadLog.upload_time),
        ).where(*upload_filters)
    )
    first_upload_time, last_upload_time = time_result.one()

    # 上传日志里第一个非空的任务名称
    name_result = await db.execute(
        select(TestReportUploadLog.task_name)
        .where(*upload_filters, TestReportUploadLog.task_name != "")
        .order_by(TestReportUploadLog.upload_time.asc())
        .limit(1)
    )
    upload_task_name = name_result.scalar_one_or_none()

    fail_result = await db.execute(
        select(
            TestReportDetail.case_name,
            TestReportDetail.round,
            TestReportDetail.case_fail_step,
            TestReportDetail.task_name,
            TestReportDetail.fail_time,
            TestReportDetail.sys_create_datetime,
        )
        .where(
            TestReportDetail.task_project_id == task_id,
            TestReportDetail.is_deleted.is_(False),
        )
        .order_by(TestReportDetail.round, TestReportDetail.sys_create_datetime)
    )
    fail_records = [FailRecord(*row) for row in fail_result.all()]

    return RawStats(
        upload_round_counts=upload_round_counts,
        first_upload_time=first_upload_time,
        last_upload_time=last_upload_time,
        upload_task_name=upload_task_name,
        fail_records=fail_records,
    )


def resolve_task_name(raw: RawStats, existing: Optional[TestReportSummary], task_id: str) -> str:
    """
    任务名称：上传日志或失败记录里第一个非空的名称。

    都没有时沿用已有汇总的名称；再没有就用任务 ID 顶替
    （全部通过、上报又没带 taskName 的执行，在列表里显示任务 ID）。
    """
    for name in (raw.upload_task_name, *(record.task_name for record in raw.fail_records)):
        if name:
            return name
    if existing is not None and existing.task_name:
        return existing.task_name
    return task_id


async def refresh_summary(db: AsyncSession, task_id: str) -> str:
    """
    按最新原始数据重算一个任务的汇总，一个事务内完成并提交。

    返回本次结果：updated / created，或跳过原因 frozen / deleted / empty。
    """
    await acquire_task_lock(db, task_id)

    existing = await get_summary_any(db, task_id)
    if existing is not None and existing.is_deleted:
        await db.rollback()
        logger.info(f"测试报告汇总跳过重算（报告已删除）: task_project_id={task_id}")
        return "deleted"
    if existing is not None and existing.raw_purged_at is not None:
        await db.rollback()
        logger.info(f"测试报告汇总跳过重算（原始记录已清理，汇总冻结）: task_project_id={task_id}")
        return "frozen"

    raw = await load_raw_stats(db, task_id)
    if not raw.has_data:
        await db.rollback()
        logger.info(f"测试报告汇总跳过重算（没有原始数据）: task_project_id={task_id}")
        return "empty"

    stats = compute_summary(raw)
    task_name = resolve_task_name(raw, existing, task_id)
    task_base_name = parse_task_base_name(task_name)
    execute_time = raw.first_upload_time or raw.first_fail_time

    # 同比：同一任务基础名称、执行时间早于本次的最近一条汇总
    previous_result = await db.execute(
        select(TestReportSummary).where(
            TestReportSummary.task_base_name == task_base_name,
            TestReportSummary.task_project_id != task_id,
            TestReportSummary.execute_time < execute_time,
            TestReportSummary.is_deleted.is_(False),
        ).order_by(desc(TestReportSummary.execute_time)).limit(1)
    )
    previous = previous_result.scalar_one_or_none()
    last_fail_total = previous.fail_total if previous is not None else None
    compare_change = stats["fail_total"] - last_fail_total if previous is not None else None

    now = datetime.now()
    if existing is not None:
        for key, value in stats.items():
            setattr(existing, key, value)
        existing.task_name = task_name
        existing.task_base_name = task_base_name
        existing.execute_time = execute_time
        existing.compare_change = compare_change
        existing.last_fail_total = last_fail_total
        existing.last_event_time = raw.last_event_time
        existing.last_report_time = now
        await db.commit()
        return "updated"

    db.add(TestReportSummary(
        task_project_id=task_id,
        task_name=task_name,
        task_base_name=task_base_name,
        execute_time=execute_time,
        compare_change=compare_change,
        last_fail_total=last_fail_total,
        last_event_time=raw.last_event_time,
        last_report_time=now,
        analysis_status="pending",
        **stats,
    ))
    await db.commit()
    return "created"


async def find_missing_task_ids(
    db: AsyncSession,
    task_ids: Optional[List[str]] = None,
) -> List[str]:
    """找出有原始数据但尚无汇总行的任务 ID。

    task_ids 为 None 时扫描所有原始任务；传入列表时只检查指定任务。
    已软删除的汇总行也视为存在，避免读路径复活用户删除的报告。
    """
    if task_ids is not None and not task_ids:
        return []

    upload_first_times = (
        select(
            TestReportUploadLog.task_project_id.label("task_project_id"),
            func.min(TestReportUploadLog.upload_time).label("first_event_time"),
        )
        .where(TestReportUploadLog.is_deleted.is_(False))
        .group_by(TestReportUploadLog.task_project_id)
        .subquery("upload_first_times")
    )
    detail_first_times = (
        select(
            TestReportDetail.task_project_id.label("task_project_id"),
            func.min(
                func.coalesce(
                    TestReportDetail.fail_time,
                    TestReportDetail.sys_create_datetime,
                )
            ).label("first_event_time"),
        )
        .where(TestReportDetail.is_deleted.is_(False))
        .group_by(TestReportDetail.task_project_id)
        .subquery("detail_first_times")
    )
    raw_task_ids = (
        select(TestReportUploadLog.task_project_id.label("task_project_id"))
        .where(TestReportUploadLog.is_deleted.is_(False))
        .union(
            select(TestReportDetail.task_project_id.label("task_project_id"))
            .where(TestReportDetail.is_deleted.is_(False))
        )
        .subquery("raw_task_ids")
    )

    query = (
        select(raw_task_ids.c.task_project_id)
        .outerjoin(
            TestReportSummary,
            TestReportSummary.task_project_id == raw_task_ids.c.task_project_id,
        )
        .outerjoin(
            upload_first_times,
            upload_first_times.c.task_project_id == raw_task_ids.c.task_project_id,
        )
        .outerjoin(
            detail_first_times,
            detail_first_times.c.task_project_id == raw_task_ids.c.task_project_id,
        )
        .where(TestReportSummary.id.is_(None))
        .order_by(
            func.coalesce(
                upload_first_times.c.first_event_time,
                detail_first_times.c.first_event_time,
            ),
            raw_task_ids.c.task_project_id,
        )
    )
    if task_ids is not None:
        query = query.where(raw_task_ids.c.task_project_id.in_(task_ids))

    result = await db.execute(query)
    return [str(task_id) for task_id in result.scalars().all()]


async def ensure_missing_summaries(
    db: AsyncSession,
    task_ids: Optional[List[str]] = None,
) -> List[str]:
    """读时补建有原始数据但没有汇总行的报告，返回成功补齐的任务 ID。"""
    missing_ids = await find_missing_task_ids(db, task_ids)
    created = []
    rolled_back = False

    for task_id in missing_ids:
        try:
            status = await refresh_summary(db, task_id)
        except Exception as e:
            await db.rollback()
            rolled_back = True
            logger.error(
                f"读时补建汇总失败: task_project_id={task_id}, error={e}",
                exc_info=True,
            )
            continue
        if status in ("created", "updated"):
            created.append(task_id)
        else:
            rolled_back = True

    if rolled_back:
        await reload_expired(db)
    return created


async def get_raw_latest_times(db: AsyncSession, task_ids) -> dict:
    """每个任务原始数据（未删除的上传日志 + 失败明细）的最新时间；没有原始数据的不在结果里"""
    task_ids = list(task_ids)
    if not task_ids:
        return {}

    latest_by_model = []
    for model, time_column in (
        (TestReportUploadLog, TestReportUploadLog.upload_time),
        (TestReportDetail, TestReportDetail.sys_create_datetime),
    ):
        latest_by_model.append(
            select(model.task_project_id, func.max(time_column))
            .where(model.task_project_id.in_(task_ids), model.is_deleted.is_(False))
            .group_by(model.task_project_id)
        )
    result = await db.execute(latest_by_model[0].union_all(latest_by_model[1]))

    latest_times = {}
    for task_id, latest_time in result.all():
        if task_id not in latest_times or latest_time > latest_times[task_id]:
            latest_times[task_id] = latest_time
    return latest_times


async def find_stale_task_ids(db: AsyncSession, summaries) -> List[str]:
    """从汇总行里找出落后于原始数据的任务 ID（顺序与传入一致）"""
    summaries = list(summaries)
    latest_times = await get_raw_latest_times(db, [s.task_project_id for s in summaries])
    threshold_seconds = settings.TEST_REPORT_READ_REPAIR_THRESHOLD_SECONDS
    return [
        s.task_project_id for s in summaries
        if s.raw_purged_at is None  # 已冻结的行不会再重算
        and is_stale(s.last_event_time, latest_times.get(s.task_project_id), threshold_seconds)
    ]


async def reload_expired(db: AsyncSession) -> None:
    """
    重新加载会话里已过期的对象。

    事务回滚后，会话里已加载的对象会全部过期（提交不会：会话配了 expire_on_commit=False）；
    异步会话下过期对象不能惰性加载，再读属性会直接报 MissingGreenlet，只能显式刷新。
    """
    for state in list(db.sync_session.identity_map.all_states()):
        obj = state.obj()
        if obj is not None and state.expired:
            await db.refresh(obj)


async def ensure_fresh(db: AsyncSession, summaries) -> List[str]:
    """
    读时校验：把落后于原始数据的汇总行同步重算一遍并原地刷新，返回重算过的任务 ID。

    重算出错只记日志并回滚，接口照常返回现有数据；回滚过的请求会话要把过期的对象重载一遍，
    否则接口层再读这些行会报错。没有落后的行时不产生任何写操作。
    """
    summaries = list(summaries)
    stale_ids = await find_stale_task_ids(db, summaries)
    if not stale_ids:
        return []

    repaired = []
    rolled_back = False
    for task_id in stale_ids:
        try:
            status = await refresh_summary(db, task_id)
        except Exception as e:
            await db.rollback()
            rolled_back = True
            logger.error(f"读时校验重算失败，返回现有数据: task_project_id={task_id}, error={e}", exc_info=True)
            continue
        if status in ("created", "updated"):
            repaired.append(task_id)
        else:
            rolled_back = True  # 没有重算（已删除 / 已冻结 / 无原始数据），refresh_summary 已回滚

    if rolled_back:
        await reload_expired(db)
    for summary in summaries:
        if summary.task_project_id in repaired:
            await db.refresh(summary)
    return repaired
