#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_reset_script.py
@Desc: 重置脚本单测：旧调度任务有则删、无则跳过；清空三张报告表的范围只限这三张表
"""
import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import select

from app import database as app_database
from core.scheduler.model import SchedulerJob
from tests.report_test_support import add_fail, add_summary, add_upload, seed

BACKEND_DIR = Path(__file__).resolve().parents[1]
SCRIPT = BACKEND_DIR / "scripts" / "reset_test_report.py"
EMPTY_COUNTS = {"test_report_summary": 0, "test_report_detail": 0, "test_report_upload_log": 0}


def _forbidden_session():
    raise AssertionError("测试不应连接真实数据库")


@pytest.fixture
def reset_script(monkeypatch):
    """按路径加载脚本模块。先把真会话工厂换成直接报错，脚本 import 到的就是这个替身"""
    monkeypatch.setattr(app_database, "AsyncSessionLocal", _forbidden_session)
    spec = importlib.util.spec_from_file_location("reset_test_report", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def job_codes(db):
    return [row[0] for row in db.read(select(SchedulerJob.code).order_by(SchedulerJob.code))]


def add_job(db, code):
    db.add(SchedulerJob(name=code, code=code, task_func="core.scheduler.tasks.cleanup_task", status=1))


class TestRemoveAnalyzeJob:
    async def test_removes_the_job_when_present(self, report_db, reset_script):
        add_job(report_db, "test_report_analyze")
        add_job(report_db, "test_report_cleanup")
        await seed(report_db)

        removed = await reset_script.remove_analyze_job(report_db)
        await seed(report_db)

        assert removed == 1
        assert job_codes(report_db) == ["test_report_cleanup"]

    async def test_skips_when_there_is_no_such_job(self, report_db, reset_script):
        """各环境任务表里没有这条记录时不做任何事（幂等）"""
        add_job(report_db, "test_report_cleanup")
        await seed(report_db)

        removed = await reset_script.remove_analyze_job(report_db)
        await seed(report_db)

        assert removed == 0
        assert job_codes(report_db) == ["test_report_cleanup"]


class TestWipeReportTables:
    async def test_counts_every_row_including_soft_deleted(self, report_db, reset_script):
        add_upload(report_db, "t1", 1, "a.html")
        add_fail(report_db, "t1", "a", 1)
        add_summary(report_db, "t1")
        add_summary(report_db, "t2", is_deleted=True)
        await seed(report_db)

        counts = await reset_script.count_report_rows(report_db)

        assert counts == {"test_report_summary": 2, "test_report_detail": 1, "test_report_upload_log": 1}

    async def test_wipe_deletes_only_the_three_report_tables(self, report_db, reset_script):
        add_upload(report_db, "t1", 1, "a.html")
        add_fail(report_db, "t1", "a", 1)
        add_summary(report_db, "t1")
        add_job(report_db, "test_report_cleanup")
        await seed(report_db)

        deleted = await reset_script.wipe_report_tables(report_db)
        await seed(report_db)

        assert deleted == {"test_report_summary": 1, "test_report_detail": 1, "test_report_upload_log": 1}
        assert await reset_script.count_report_rows(report_db) == EMPTY_COUNTS
        assert job_codes(report_db) == ["test_report_cleanup"]  # 调度任务等其他表不动


def test_wipe_requires_explicit_yes_flag(reset_script):
    """不带参数只查看，不清空"""
    assert reset_script.parse_args([]).yes is False
    assert reset_script.parse_args(["--yes"]).yes is True
