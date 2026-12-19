#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试报告单测公共夹具：内存 sqlite（标准库驱动）承载报告相关表，不连真实 DB。
"""
from datetime import datetime

from sqlalchemy import select

from core.test_report.model import TestReportDetail, TestReportSummary, TestReportUploadLog
from tests.upgrade_queue_test_support import SqliteSession

# 基准时间（库里的 UTC 裸时间）：12-05 20:00 UTC = 12-06 04:00 北京时间，落在业务日 12-06 的窗口内
T0 = datetime(2026, 12, 5, 20, 0, 0)


class ReportSession(SqliteSession):
    """接口对齐报告逻辑用到的 AsyncSession 子集，并记录回滚与原地刷新"""

    def __init__(self, session):
        super().__init__(session)
        self.rollbacks = 0
        self.refreshed_ids = []

    @property
    def sync_session(self):
        """对齐 AsyncSession.sync_session：回滚后找出过期的对象要遍历它的 identity_map"""
        return self._session

    async def rollback(self):
        self.rollbacks += 1
        self._session.rollback()

    async def refresh(self, obj):
        self.refreshed_ids.append(obj.id)
        self._session.refresh(obj)


def add_upload(db, task_id, round_no, file_name, block_id="blk-1", upload_time=T0, task_name=None, is_deleted=False):
    db.add(TestReportUploadLog(
        task_project_id=task_id,
        round=round_no,
        testcase_block_id=block_id,
        file_name=file_name,
        file_url=f"http://host/{task_id}/{round_no}/{block_id}/{file_name}",
        upload_time=upload_time,
        task_name=task_name,
        is_deleted=is_deleted,
    ))


def add_fail(
    db, task_id, case_name, round_no, step="步骤A", fail_time=T0, create_time=None, task_name="登录回归",
    is_deleted=False,
):
    db.add(TestReportDetail(
        task_project_id=task_id,
        task_name=task_name,
        case_name=case_name,
        case_fail_step=step,
        case_fail_log="log",
        fail_reason="reason",
        round=round_no,
        testcase_block_id="blk-1",
        fail_time=fail_time,
        sys_create_datetime=create_time or fail_time,
        is_deleted=is_deleted,
    ))


def add_summary(db, task_id, task_name="登录回归", **overrides):
    values = dict(
        task_project_id=task_id,
        task_name=task_name,
        task_base_name="登录回归",
        total_cases=0,
        execute_total=0,
        fail_total=0,
        pass_rate="0%",
    )
    db.add(TestReportSummary(**{**values, **overrides}))


async def seed(db):
    """把造好的数据落库：被测代码走回滚路径时，不会把测试数据一起撤销"""
    await db.commit()


def read_summary(db, task_id):
    """读回汇总行；同步会话提交后会过期重载，拿到的是落库结果"""
    rows = db.read(select(TestReportSummary).where(TestReportSummary.task_project_id == task_id))
    return rows[0][0] if rows else None


def read_upload_logs(db, task_id):
    """读回一个任务未删除的上传日志行，按文件名排序"""
    rows = db.read(
        select(TestReportUploadLog)
        .where(TestReportUploadLog.task_project_id == task_id, TestReportUploadLog.is_deleted.is_(False))
        .order_by(TestReportUploadLog.file_name)
    )
    return [row[0] for row in rows]
