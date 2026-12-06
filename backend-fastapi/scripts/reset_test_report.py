#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: reset_test_report.py
@Desc: 测试报告汇总重做后的一次性重置脚本（幂等，部署后手动执行）

1. 移除旧的「测试报告分析」调度任务：有记录才删，没有就跳过
2. 清空旧报告数据：物理删除汇总、失败明细、上传日志三张表的全部记录（需显式传 --yes）

用法：
    python scripts/reset_test_report.py          # 移除旧任务，并打印三张表的行数（不清空）
    python scripts/reset_test_report.py --yes    # 移除旧任务，并清空三张表

旧数据的统计口径有问题，不迁移、不回填，直接清空。
磁盘上的 HTML 文件不在这里处理，由清理任务按 15 天保留期自然过期。
"""
import argparse
import asyncio
import sys
from pathlib import Path

# 添加项目根目录到 Python 路径
sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import delete, func, select

from app.database import AsyncSessionLocal
from core.scheduler.model import SchedulerJob
from core.test_report.model import TestReportDetail, TestReportSummary, TestReportUploadLog

ANALYZE_JOB_CODE = "test_report_analyze"
REPORT_MODELS = (TestReportSummary, TestReportDetail, TestReportUploadLog)


async def remove_analyze_job(db) -> int:
    """删除旧的「测试报告分析」调度任务记录，返回删除的行数（0 表示本来就没有）"""
    result = await db.execute(delete(SchedulerJob).where(SchedulerJob.code == ANALYZE_JOB_CODE))
    return result.rowcount


async def count_report_rows(db) -> dict:
    """三张报告表各自的行数（含软删除的）"""
    counts = {}
    for model in REPORT_MODELS:
        result = await db.execute(select(func.count()).select_from(model))
        counts[model.__tablename__] = result.scalar() or 0
    return counts


async def wipe_report_tables(db) -> dict:
    """物理删除三张报告表的全部记录，返回各表删除的行数"""
    counts = {}
    for model in REPORT_MODELS:
        result = await db.execute(delete(model))
        counts[model.__tablename__] = result.rowcount
    return counts


async def run(wipe: bool) -> None:
    async with AsyncSessionLocal() as db:
        removed = await remove_analyze_job(db)
        await db.commit()
        if removed:
            print(f"旧调度任务 {ANALYZE_JOB_CODE}: 已删除 {removed} 条")
        else:
            print(f"旧调度任务 {ANALYZE_JOB_CODE}: 未找到，跳过")

        if not wipe:
            print("三张报告表当前行数（未清空，清空需加 --yes）:")
            for table_name, count in (await count_report_rows(db)).items():
                print(f"  {table_name}: {count}")
            return

        print("清空旧报告数据:")
        for table_name, count in (await wipe_report_tables(db)).items():
            print(f"  {table_name}: 删除 {count} 条")
        await db.commit()


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="移除旧的测试报告分析任务，并清空旧报告数据")
    parser.add_argument("--yes", action="store_true", help="确认清空汇总、失败明细、上传日志三张表")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    asyncio.run(run(wipe=args.yes))
    return 0


if __name__ == '__main__':
    sys.exit(main())
