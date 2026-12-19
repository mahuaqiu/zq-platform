#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-19
@File: fix_test_report_time_utc.py
@Desc: 测试报告时间列统一到 UTC 的订正脚本（幂等，默认只预览）

背景：报告相关的时间列现在统一存 UTC 裸时间，但更早写入的行存的是北京时间裸值：
- test_report_upload_log.upload_time：存 UTC 之前的版本写的是服务器本地时间
- test_report_detail.fail_time：执行机上报的北京时间原样入库
两种时基混在一起，日报归日会偏一个时差（晚上 15:00~23:00 跑的任务被归到前一天）。

判别：每行的 sys_create_datetime 是数据库写入时刻（随数据库会话时区），时间列只可能是
UTC 或业务时区（北京时间）之一，所以"时间列 − 写入时刻"只有两种取值，知道数据库会话
时区后一一对应，不需要提供发版时间。订正后的行再跑一次会判成 UTC，重复执行不会二次偏移。

前提：旧版本的 upload_time 和执行机上报的 failTime 用的都是业务时区（服务器与执行机的
本地时间即业务时区）。原始记录已被清理、汇总已冻结的任务不改（早已超出日报查看范围）。

用法：
    python scripts/fix_test_report_time_utc.py          # 预览：各表会订正多少行，判不了的单列出来
    python scripts/fix_test_report_time_utc.py --yes    # 执行订正，并重算受影响任务的汇总
"""
import argparse
import asyncio
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional

# 添加项目根目录到 Python 路径
sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import bindparam, func, select, text, update

from app.database import AsyncSessionLocal
from core.test_report.model import TestReportDetail, TestReportUploadLog
from core.test_report.summary_refresh import refresh_summary
from core.test_report.utils import get_business_tz

# 时间列与写入时刻的差值和候选时基相差多少小时以内算匹配（正常只差几秒，两种时基相差 8 小时）
MATCH_TOLERANCE_HOURS = 1.0
BATCH_SIZE = 2000
# 预览时每张表最多列出多少条判不了的行
MAX_UNKNOWN_SHOWN = 20

# (模型, 时间列, 表与列名)
TARGETS = (
    (TestReportUploadLog, TestReportUploadLog.upload_time, "test_report_upload_log.upload_time"),
    (TestReportDetail, TestReportDetail.fail_time, "test_report_detail.fail_time"),
)


def classify_time_base(
    delta_hours: Optional[float],
    db_offset_hours: float,
    business_offset_hours: float,
) -> Optional[str]:
    """
    时间列 − sys_create_datetime 的小时差 → 时间列的时基："utc" / "local"（业务时区）；判不了返回 None。

    写入时刻随数据库会话时区（偏移 db_offset_hours），时间列只可能是 UTC 或业务时区，
    所以差值 = 时间列的偏移 − 数据库的偏移。
    """
    if delta_hours is None:
        return None
    if business_offset_hours == 0:
        return "utc"
    matches = [
        name
        for name, offset in (("utc", 0.0), ("local", business_offset_hours))
        if abs(delta_hours - (offset - db_offset_hours)) <= MATCH_TOLERANCE_HOURS
    ]
    return matches[0] if len(matches) == 1 else None


def business_offset_hours() -> float:
    """业务时区相对 UTC 的小时偏移（Asia/Shanghai → 8.0）"""
    return datetime.now(get_business_tz()).utcoffset().total_seconds() / 3600


async def get_db_offset_hours(db) -> float:
    """数据库会话时区相对 UTC 的小时偏移：now()::timestamp 是会话时区的裸时间"""
    session_now, utc_now = (await db.execute(
        text("SELECT now()::timestamp, now() at time zone 'utc'")
    )).one()
    return (session_now - utc_now).total_seconds() / 3600


async def scan_table(db, model, time_column, db_offset_hours: float, business_offset_hours: float) -> dict:
    """
    扫一张表，按时基给每行归类。

    返回 {"utc": 行数, "local": [(id, task_project_id, 订正后的时间), ...], "unknown": [(id, task_project_id, 时间列, 差值小时), ...]}
    """
    created_column = model.sys_create_datetime
    shift = timedelta(hours=business_offset_hours)
    result = {"utc": 0, "local": [], "unknown": []}
    last_id = ""
    while True:
        rows = (await db.execute(
            select(model.id, time_column, created_column, model.task_project_id)
            .where(model.id > last_id)
            .order_by(model.id)
            .limit(BATCH_SIZE)
        )).all()
        if not rows:
            break
        last_id = rows[-1][0]
        for row_id, value, created, task_id in rows:
            delta = (value - created).total_seconds() / 3600 if created is not None else None
            base = classify_time_base(delta, db_offset_hours, business_offset_hours)
            if base == "utc":
                result["utc"] += 1
            elif base == "local":
                result["local"].append((row_id, task_id, value - shift))
            else:
                result["unknown"].append((row_id, task_id, value, delta))
    return result


async def shift_rows(db, model, time_column, rows) -> int:
    """把订正后的时间写回；返回写入行数"""
    if not rows:
        return 0
    # 按表写（Core 语句）：按主键逐行带参更新，ORM 的批量更新模式要求参数字典用主键名作键
    table = model.__table__
    statement = update(table).where(table.c.id == bindparam("row_id")).values({
        time_column.key: bindparam("new_time"),
    }).execution_options(synchronize_session=False)
    await db.execute(statement, [{"row_id": row_id, "new_time": new_time} for row_id, _task_id, new_time in rows])
    return len(rows)


async def refresh_affected(db, task_ids) -> List[str]:
    """
    重算受影响任务的汇总，按订正后的执行时间先后进行（后一条的同比要读到前一条订正后的时间）。

    返回重算过的任务 ID；已冻结（原始记录已清理）、已删除或没有原始数据的任务由 refresh_summary 自行跳过。
    """
    if not task_ids:
        return []
    earliest = {}
    for model, time_column, _label in TARGETS:
        for task_id, first_time in (await db.execute(
            select(model.task_project_id, func.min(time_column))
            .where(model.task_project_id.in_(task_ids))
            .group_by(model.task_project_id)
        )).all():
            if first_time is not None:
                earliest[task_id] = min(first_time, earliest.get(task_id, first_time))
    refreshed = []
    for task_id in sorted(task_ids, key=lambda item: (earliest.get(item, datetime.min), item)):
        try:
            status = await refresh_summary(db, task_id)
        except Exception as e:  # 单个任务重算失败不影响其他任务
            await db.rollback()
            print(f"  汇总重算失败: task_project_id={task_id}, error={e}")
            continue
        if status in ("created", "updated"):
            refreshed.append(task_id)
    return refreshed


def describe(result: dict, label: str, business_offset_hours: float) -> None:
    print(f"{label}: UTC {result['utc']} 行，北京时间裸值 {len(result['local'])} 行，无法判别 {len(result['unknown'])} 行")
    for row_id, task_id, _new_time in result["local"][:5]:
        print(f"  将订正 −{business_offset_hours:g} 小时: id={row_id} task={task_id}")
    if len(result["local"]) > 5:
        print(f"  …… 其余 {len(result['local']) - 5} 行略")
    for row_id, task_id, value, delta in result["unknown"][:MAX_UNKNOWN_SHOWN]:
        shown_delta = "写入时刻为空" if delta is None else f"{delta:+.2f}"
        print(f"  无法判别（未改动）: id={row_id} task={task_id} 时间列={value} 与写入时刻差={shown_delta} 小时")


async def run(apply: bool, db_offset_hours: Optional[float] = None) -> int:
    """
    db_offset_hours 供单测注入（内存 sqlite 没有 now()::timestamp）；不传时从数据库读。
    """
    business_offset = business_offset_hours()
    async with AsyncSessionLocal() as db:
        if db_offset_hours is None:
            db_offset_hours = await get_db_offset_hours(db)
        print(
            f"数据库会话时区偏移 {db_offset_hours:+g} 小时，"
            f"业务时区 {get_business_tz().key} 偏移 {business_offset:+g} 小时，"
            f"{'执行订正' if apply else '仅预览（加 --yes 执行）'}"
        )
        affected_task_ids = []
        for model, time_column, label in TARGETS:
            result = await scan_table(db, model, time_column, db_offset_hours, business_offset)
            describe(result, label, business_offset)
            if not apply or not result["local"]:
                continue
            await shift_rows(db, model, time_column, result["local"])
            await db.commit()
            print(f"  已订正 {len(result['local'])} 行")
            affected_task_ids.extend(task_id for _row_id, task_id, _new_time in result["local"])
        # 两张表都订正完再统一重算，同一个任务只重算一次
        task_ids = list(dict.fromkeys(affected_task_ids))
        if apply and task_ids:
            refreshed = await refresh_affected(db, task_ids)
            print(f"重算汇总 {len(refreshed)}/{len(task_ids)} 个任务")
    return 0


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="把测试报告时间列里的北京时间裸值订正为 UTC")
    parser.add_argument("--yes", action="store_true", help="确认执行订正（不带则只预览）")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    asyncio.run(run(apply=args.yes))
    return 0


if __name__ == '__main__':
    sys.exit(main())
