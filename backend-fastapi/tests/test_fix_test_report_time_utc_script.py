#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-19
@File: test_fix_test_report_time_utc_script.py
@Desc: 订正脚本单测：时基判别、只动北京时间裸值的行、重复执行不二次偏移、按时间先后重算汇总
"""
import importlib.util
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app import database as app_database
from core.test_report.model import TestReportDetail, TestReportUploadLog
from tests.report_test_support import seed
from tests.upgrade_queue_test_support import SessionContext

BACKEND_DIR = Path(__file__).resolve().parents[1]
SCRIPT = BACKEND_DIR / "scripts" / "fix_test_report_time_utc.py"
UTC_DB = 0.0
SHANGHAI = 8.0


def _forbidden_session():
    raise AssertionError("测试不应连接真实数据库")


@pytest.fixture
def fix_script(monkeypatch):
    """按路径加载脚本模块。先把真会话工厂换成直接报错，脚本 import 到的就是这个替身"""
    monkeypatch.setattr(app_database, "AsyncSessionLocal", _forbidden_session)
    spec = importlib.util.spec_from_file_location("fix_test_report_time_utc", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def run_script(fix_script, monkeypatch):
    """单测里没有咨询锁：汇总重算换成记录调用；会话工厂指向内存库；业务时区固定为北京时间"""
    calls = []

    async def fake_refresh_summary(db, task_id):
        calls.append(task_id)
        return "updated"

    monkeypatch.setattr(fix_script, "refresh_summary", fake_refresh_summary)
    monkeypatch.setattr(fix_script, "business_offset_hours", lambda: SHANGHAI)

    async def run(db, apply, db_offset_hours=UTC_DB):
        monkeypatch.setattr(fix_script, "AsyncSessionLocal", lambda: SessionContext(db))
        await fix_script.run(apply=apply, db_offset_hours=db_offset_hours)

    run.refreshed = calls
    return run


def add_upload_row(db, task_id, upload_time, created):
    db.add(TestReportUploadLog(
        task_project_id=task_id, round=1, testcase_block_id="blk-1", file_name="a.html",
        file_url=f"http://host/{task_id}/a.html", upload_time=upload_time, sys_create_datetime=created,
    ))


def add_fail_row(db, task_id, fail_time, created):
    db.add(TestReportDetail(
        task_project_id=task_id, task_name="登录回归", case_name="用例A", case_fail_step="步骤A",
        case_fail_log="log", fail_reason="reason", round=1, testcase_block_id="blk-1",
        fail_time=fail_time, sys_create_datetime=created,
    ))


def upload_times(db):
    return dict(db.read(select(TestReportUploadLog.task_project_id, TestReportUploadLog.upload_time)))


def fail_times(db):
    return dict(db.read(select(TestReportDetail.task_project_id, TestReportDetail.fail_time)))


class TestClassifyTimeBase:
    def test_utc_database(self, fix_script):
        """数据库会话是 UTC：与写入时刻差 0 是 UTC，差 +8 是北京时间裸值"""
        classify = fix_script.classify_time_base
        assert classify(0, UTC_DB, SHANGHAI) == "utc"
        assert classify(8, UTC_DB, SHANGHAI) == "local"

    def test_shanghai_database(self, fix_script):
        """数据库会话是北京时间：差 0 是北京时间裸值，差 −8 是 UTC"""
        classify = fix_script.classify_time_base
        assert classify(0, SHANGHAI, SHANGHAI) == "local"
        assert classify(-8, SHANGHAI, SHANGHAI) == "utc"

    def test_tolerates_clock_skew_between_servers(self, fix_script):
        """应用机 / 执行机与数据库的时钟差几十分钟都不影响判别"""
        classify = fix_script.classify_time_base
        assert classify(-0.02, UTC_DB, SHANGHAI) == "utc"
        assert classify(7.7, UTC_DB, SHANGHAI) == "local"

    def test_unrecognised_delta_is_not_touched(self, fix_script):
        """差值对不上任何一种时基（造数脚本写的行等）→ None，脚本不动它"""
        classify = fix_script.classify_time_base
        assert classify(3, UTC_DB, SHANGHAI) is None
        assert classify(-8, UTC_DB, SHANGHAI) is None
        assert classify(None, UTC_DB, SHANGHAI) is None

    def test_business_timezone_without_offset(self, fix_script):
        """业务时区本身就是 UTC 时没有可订正的，一律按 UTC"""
        assert fix_script.classify_time_base(0, UTC_DB, 0) == "utc"


class TestRun:
    async def test_preview_writes_nothing(self, report_db, run_script):
        created = datetime(2026, 12, 12, 15, 27, 12)
        local_time = created + timedelta(hours=8)
        add_upload_row(report_db, "task-old", local_time, created)
        await seed(report_db)

        await run_script(report_db, apply=False)

        assert upload_times(report_db) == {"task-old": local_time}
        assert run_script.refreshed == []

    async def test_shifts_only_local_rows_and_is_idempotent(self, report_db, run_script):
        """北京时间裸值的行减 8 小时，UTC 的行不动；再跑一次没有变化也不再重算"""
        created = datetime(2026, 12, 12, 15, 27, 12)
        local_time = created + timedelta(hours=8)  # 旧版本写入：北京时间，比写入时刻（UTC）晚 8 小时
        add_upload_row(report_db, "task-old", local_time, created)
        add_upload_row(report_db, "task-new", created, created)  # 新版本写入：UTC
        add_fail_row(report_db, "task-old", local_time, created)
        add_fail_row(report_db, "task-new", created, created)
        await seed(report_db)

        await run_script(report_db, apply=True)

        assert upload_times(report_db) == {"task-old": created, "task-new": created}
        assert fail_times(report_db) == {"task-old": created, "task-new": created}
        assert run_script.refreshed == ["task-old"]  # 两张表都订正完，同一个任务只重算一次

        await run_script(report_db, apply=True)

        assert upload_times(report_db) == {"task-old": created, "task-new": created}
        assert run_script.refreshed == ["task-old"]  # 第二次没有可订正的行，不重算

    async def test_shanghai_database_session(self, report_db, run_script):
        """数据库会话是北京时间时判别反过来：差 0 的行才是要订正的北京时间裸值"""
        created = datetime(2026, 12, 12, 23, 27, 12)  # 北京时间的写入时刻
        utc_time = created - timedelta(hours=8)  # UTC 的 upload_time 比北京时间的写入时刻早 8 小时
        add_upload_row(report_db, "task-old", created, created)
        add_upload_row(report_db, "task-new", utc_time, created)
        await seed(report_db)

        await run_script(report_db, apply=True, db_offset_hours=SHANGHAI)

        assert upload_times(report_db) == {"task-old": utc_time, "task-new": utc_time}
        assert run_script.refreshed == ["task-old"]

    async def test_refreshes_in_execution_order(self, report_db, run_script):
        """多个任务受影响时按订正后的时间先后重算：后一条的同比要读到前一条订正后的执行时间"""
        add_upload_row(report_db, "task-later", datetime(2026, 12, 13, 20, 0), datetime(2026, 12, 13, 12, 0))
        add_upload_row(report_db, "task-earlier", datetime(2026, 12, 13, 10, 0), datetime(2026, 12, 13, 2, 0))
        await seed(report_db)

        await run_script(report_db, apply=True)

        assert run_script.refreshed == ["task-earlier", "task-later"]

    async def test_unrecognised_rows_are_left_alone(self, report_db, run_script):
        """差值对不上任何时基的行不动、不重算"""
        created = datetime(2026, 12, 12, 15, 27, 12)
        add_upload_row(report_db, "task-odd", created + timedelta(hours=3), created)
        await seed(report_db)

        await run_script(report_db, apply=True)

        assert upload_times(report_db) == {"task-odd": created + timedelta(hours=3)}
        assert run_script.refreshed == []
