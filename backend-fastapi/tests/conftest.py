#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""pytest 公共夹具。"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.env_machine.model import EnvMachine
from core.env_machine.upgrade_model import WorkerUpgradeConfig, WorkerUpgradeQueue
from core.scheduler.model import SchedulerJob
from core.test_report import summary_refresh
from core.test_report.model import TestReportDetail, TestReportSummary, TestReportUploadLog
from tests.report_test_support import ReportSession
from tests.upgrade_queue_test_support import SqliteSession


@pytest.fixture
def queue_db():
    """内存 sqlite（标准库驱动）承载升级队列相关表，查询过滤按真实 SQL 生效"""
    engine = create_engine("sqlite://")
    WorkerUpgradeQueue.__table__.create(engine)
    WorkerUpgradeConfig.__table__.create(engine)
    EnvMachine.__table__.create(engine)
    with sessionmaker(bind=engine)() as session:
        yield SqliteSession(session)


@pytest.fixture
def report_db():
    """内存 sqlite（标准库驱动）承载测试报告与调度任务表，查询过滤按真实 SQL 生效"""
    engine = create_engine("sqlite://")
    SchedulerJob.__table__.create(engine)
    TestReportDetail.__table__.create(engine)
    TestReportSummary.__table__.create(engine)
    TestReportUploadLog.__table__.create(engine)
    with sessionmaker(bind=engine)() as session:
        yield ReportSession(session)


@pytest.fixture
def report_lock(monkeypatch):
    """单测里没有 pg_advisory_xact_lock：打桩成记录调用"""
    calls = []

    async def fake_acquire_task_lock(db, task_id):
        calls.append(task_id)

    monkeypatch.setattr(summary_refresh, "acquire_task_lock", fake_acquire_task_lock)
    return calls
