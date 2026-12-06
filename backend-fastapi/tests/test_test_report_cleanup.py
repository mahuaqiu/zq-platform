#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_cleanup.py
@Desc: 清理任务单测：过期上传日志被删除、原始记录清空的汇总被冻结
"""
import os
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app import database as app_database
from core.test_report import scheduler as report_scheduler
from tests.report_test_support import add_fail, add_summary, read_summary, read_upload_logs, seed
from tests.upgrade_queue_test_support import SessionContext

OLD = datetime.now() - timedelta(days=31)
RECENT = datetime.now() - timedelta(days=1)


def _forbidden_session():
    raise AssertionError("测试不应连接真实数据库")


@pytest.fixture
def cleanup_env(report_db, monkeypatch, tmp_path):
    """清理任务用自己的会话工厂：换成内存库；真会话工厂换成直接报错，测试绝不连真实数据库"""
    monkeypatch.setattr(report_scheduler, "AsyncSessionLocal", lambda: SessionContext(report_db))
    monkeypatch.setattr(app_database, "AsyncSessionLocal", _forbidden_session)
    html_root = tmp_path / "html"
    monkeypatch.setattr(report_scheduler.settings, "TEST_REPORT_HTML_PATH", str(html_root))
    monkeypatch.setattr(report_scheduler.settings, "TEST_REPORT_HTML_CLEANUP_DAYS", 15)
    monkeypatch.setattr(report_scheduler.settings, "TEST_REPORT_DETAIL_CLEANUP_DAYS", 30)
    monkeypatch.setattr(report_scheduler.settings, "TEST_REPORT_UPLOAD_LOG_CLEANUP_DAYS", 30)
    return SimpleNamespace(db=report_db, html_root=html_root)


class TestCleanupOldReports:
    async def test_deletes_expired_upload_logs_by_upload_time(self, cleanup_env):
        from tests.report_test_support import add_upload

        add_upload(cleanup_env.db, "t1", 1, "old.html", upload_time=OLD)
        add_upload(cleanup_env.db, "t1", 1, "recent.html", upload_time=RECENT)
        await seed(cleanup_env.db)

        result = await report_scheduler.cleanup_old_reports()

        assert result["upload_log_deleted"] == 1
        assert [log.file_name for log in read_upload_logs(cleanup_env.db, "t1")] == ["recent.html"]

    async def test_freezes_summaries_whose_raw_rows_are_gone(self, cleanup_env):
        from tests.report_test_support import add_upload

        # 原始记录全部过期：删完后汇总冻结
        add_upload(cleanup_env.db, "purged", 1, "old.html", upload_time=OLD)
        add_fail(cleanup_env.db, "purged", "a", 1, fail_time=OLD, create_time=OLD)
        add_summary(cleanup_env.db, "purged", last_event_time=OLD)
        # 还有近期原始记录：不冻结
        add_upload(cleanup_env.db, "live", 1, "recent.html", upload_time=RECENT)
        add_summary(cleanup_env.db, "live", last_event_time=RECENT)
        # 已删除的报告：保持删除状态，不参与冻结
        add_summary(cleanup_env.db, "deleted", total_cases=5, is_deleted=True)
        await seed(cleanup_env.db)

        result = await report_scheduler.cleanup_old_reports()

        assert result["summary_frozen"] == 1
        assert read_summary(cleanup_env.db, "purged").raw_purged_at is not None
        assert read_summary(cleanup_env.db, "live").raw_purged_at is None
        assert read_summary(cleanup_env.db, "deleted").raw_purged_at is None

    async def test_returns_counts_for_each_kind(self, cleanup_env):
        add_fail(cleanup_env.db, "t1", "a", 1, fail_time=OLD, create_time=OLD)
        add_fail(cleanup_env.db, "t1", "b", 1, fail_time=RECENT, create_time=RECENT)
        await seed(cleanup_env.db)

        result = await report_scheduler.cleanup_old_reports()

        assert result == {"html_deleted": 0, "detail_deleted": 1, "upload_log_deleted": 0, "summary_frozen": 0}

    async def test_deletes_expired_html_files_and_empty_dirs(self, cleanup_env):
        block_dir = cleanup_env.html_root / "t1" / "1" / "blk-1"
        block_dir.mkdir(parents=True)
        old_file = block_dir / "old.html"
        old_file.write_text("report")
        old_timestamp = (datetime.now() - timedelta(days=16)).timestamp()
        os.utime(old_file, (old_timestamp, old_timestamp))

        result = await report_scheduler.cleanup_old_reports()

        assert result["html_deleted"] == 1
        assert not (cleanup_env.html_root / "t1").exists()  # 空目录一并清掉
