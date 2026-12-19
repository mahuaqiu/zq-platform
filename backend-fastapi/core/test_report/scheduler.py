#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试报告定时任务 - Test Report Scheduler

注意：本模块的函数由调度器任务表按 task_func 字符串动态导入执行
（种子数据见 db_init.json 与 scripts/init_scheduler_jobs.py），
不在代码中静态注册，因此在本仓库内 grep 不到调用点是正常的。

汇总不再由定时任务生成：上报时入队触发重算（core/test_report/refresh_queue.py），
打开页面时另有读时校验兜底（core/test_report/summary_refresh.py 的 ensure_fresh）。
"""
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, not_, select, update

from app.database import AsyncSessionLocal
from app.config import settings
from core.test_report.model import TestReportDetail, TestReportSummary, TestReportUploadLog
from core.test_report.utils import utc_now
from utils.logging_config import get_logger

# 使用专门的 scheduler logger
logger = get_logger("scheduler.test_report")


async def cleanup_old_reports(job_code: str = None, **kwargs) -> dict:
    """
    清理过期的测试报告

    清理规则：
    1. HTML 文件：删除超过 TEST_REPORT_HTML_CLEANUP_DAYS 天的文件，并清理空目录
    2. 失败明细：删除超过 TEST_REPORT_DETAIL_CLEANUP_DAYS 天的记录
    3. 上传日志：删除超过 TEST_REPORT_UPLOAD_LOG_CLEANUP_DAYS 天的记录
    4. 汇总：不删除；原始记录（上传日志 + 失败明细）已全部清掉的任务写入 raw_purged_at（冻结，不再重算）

    Args:
        job_code: 任务编码（由调度器自动传入）
        **kwargs: 其他参数

    Returns:
        dict: 各类对象的清理数量
    """
    html_cleanup_days = settings.TEST_REPORT_HTML_CLEANUP_DAYS
    detail_cleanup_days = settings.TEST_REPORT_DETAIL_CLEANUP_DAYS
    upload_log_cleanup_days = settings.TEST_REPORT_UPLOAD_LOG_CLEANUP_DAYS
    html_path = Path(settings.TEST_REPORT_HTML_PATH)

    logger.info(
        f"[{job_code}] 开始清理过期测试报告，HTML保留天数: {html_cleanup_days}，"
        f"明细保留天数: {detail_cleanup_days}，上传日志保留天数: {upload_log_cleanup_days}"
    )

    # 1. 清理 HTML 文件
    html_deleted_count = 0
    html_error_count = 0
    cutoff_time = datetime.now() - timedelta(days=html_cleanup_days)

    if html_path.exists():
        try:
            for html_file in html_path.rglob("*.html"):
                try:
                    # 获取文件修改时间
                    file_mtime = datetime.fromtimestamp(html_file.stat().st_mtime)
                    if file_mtime < cutoff_time:
                        html_file.unlink()
                        html_deleted_count += 1
                        logger.debug(f"已删除过期 HTML 文件: {html_file}")
                except Exception as e:
                    html_error_count += 1
                    logger.warning(f"删除 HTML 文件失败 {html_file}: {e}")

            # 2. 清理空目录
            for dir_path in sorted(html_path.rglob("*"), key=lambda x: len(x.parts), reverse=True):
                if dir_path.is_dir():
                    try:
                        if not any(dir_path.iterdir()):  # 目录为空
                            dir_path.rmdir()
                            logger.debug(f"已删除空目录: {dir_path}")
                    except Exception as e:
                        logger.warning(f"删除空目录失败 {dir_path}: {e}")

        except Exception as e:
            logger.error(f"清理 HTML 文件目录失败: {e}")
    else:
        logger.warning(f"HTML 文件存储路径不存在: {html_path}")

    # 3. 清理数据库记录，并冻结原始记录已清空的汇总
    detail_deleted_count = 0
    upload_log_deleted_count = 0
    frozen_count = 0
    async with AsyncSessionLocal() as db:
        try:
            now = datetime.now()
            # upload_time 统一存 UTC（见 api.save_upload_log），保留期要按 UTC 的"现在"算
            now_utc = utc_now()

            # 删除超过保留天数的明细记录（仅删除未软删除的记录）
            result = await db.execute(
                delete(TestReportDetail).where(
                    TestReportDetail.sys_create_datetime < now - timedelta(days=detail_cleanup_days),
                    TestReportDetail.is_deleted.is_(False)
                )
            )
            detail_deleted_count = result.rowcount

            # 删除超过保留天数的上传日志
            result = await db.execute(
                delete(TestReportUploadLog).where(
                    TestReportUploadLog.upload_time < now_utc - timedelta(days=upload_log_cleanup_days),
                    TestReportUploadLog.is_deleted.is_(False)
                )
            )
            upload_log_deleted_count = result.rowcount

            # 冻结：未删除、尚未冻结、且已没有任何上传日志和失败明细的汇总
            live_upload_tasks = select(TestReportUploadLog.task_project_id).where(
                TestReportUploadLog.is_deleted.is_(False)
            )
            live_detail_tasks = select(TestReportDetail.task_project_id).where(
                TestReportDetail.is_deleted.is_(False)
            )
            result = await db.execute(
                update(TestReportSummary)
                .where(
                    TestReportSummary.raw_purged_at.is_(None),
                    TestReportSummary.is_deleted.is_(False),
                    not_(TestReportSummary.task_project_id.in_(live_upload_tasks)),
                    not_(TestReportSummary.task_project_id.in_(live_detail_tasks)),
                )
                .values(raw_purged_at=now)
            )
            frozen_count = result.rowcount

            await db.commit()

            logger.info(
                f"已删除 {detail_deleted_count} 条过期明细记录、"
                f"{upload_log_deleted_count} 条过期上传日志，冻结 {frozen_count} 个汇总"
            )

        except Exception as e:
            await db.rollback()
            logger.error(f"清理数据库记录失败: {e}")

    logger.info(
        f"清理完成 - HTML文件: 删除 {html_deleted_count} 个, 错误 {html_error_count} 个; "
        f"数据库明细: 删除 {detail_deleted_count} 条; 上传日志: 删除 {upload_log_deleted_count} 条; "
        f"冻结汇总: {frozen_count} 个"
    )
    return {
        "html_deleted": html_deleted_count,
        "detail_deleted": detail_deleted_count,
        "upload_log_deleted": upload_log_deleted_count,
        "summary_frozen": frozen_count,
    }
