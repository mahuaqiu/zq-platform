#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
升级队列单测公共夹具：用标准库 sqlite 驱动跑真实 SQL，不连真实 DB。
"""
from datetime import datetime, timedelta

from sqlalchemy import select

from core.env_machine.model import EnvMachine
from core.env_machine.upgrade_model import WorkerUpgradeConfig, WorkerUpgradeQueue

EIGHT_DAYS_AGO = datetime.now() - timedelta(days=8)
YESTERDAY = datetime.now() - timedelta(days=1)


class SqliteSession:
    """接口对齐队列逻辑用到的 AsyncSession 子集"""

    def __init__(self, session):
        self._session = session
        self.commits = 0
        self.queries = 0

    def add(self, obj):
        self._session.add(obj)

    async def execute(self, stmt, params=None):
        self.queries += 1
        if params is None:
            return self._session.execute(stmt)
        return self._session.execute(stmt, params)

    async def commit(self):
        self.commits += 1
        self._session.commit()

    async def refresh(self, obj):
        self._session.refresh(obj)

    async def delete(self, obj):
        self._session.delete(obj)

    def read(self, stmt):
        """测试断言用的只读查询，不计入被测代码的查询次数"""
        return self._session.execute(stmt).all()


class SessionContext:
    """模仿 async with AsyncSessionLocal() as db 的上下文"""

    def __init__(self, db):
        self._db = db

    async def __aenter__(self):
        return self._db

    async def __aexit__(self, *exc):
        return False


def queue_rows(db):
    """读回队列表里所有行的 (machine_id, status)，按机器 ID、状态排序（同一机器的多行顺序才确定）

    不带 is_deleted 过滤：队列记录是物理删除，只有查全部行才能证明记录确实没了，而不是被标记成已删除
    """
    rows = db.read(
        select(WorkerUpgradeQueue.machine_id, WorkerUpgradeQueue.status)
        .order_by(WorkerUpgradeQueue.machine_id, WorkerUpgradeQueue.status)
    )
    return [tuple(row) for row in rows]


def add_queue(
    db, machine_id, status, created_at=None, completed_at=None, device_type="windows", is_deleted=False
):
    db.add(WorkerUpgradeQueue(
        machine_id=machine_id,
        target_version="2.0.0",
        device_type=device_type,
        namespace="ns",
        status=status,
        created_at=created_at or datetime.now(),
        completed_at=completed_at,
        is_deleted=is_deleted,
    ))


def add_config(db, version="2.0.0"):
    db.add(WorkerUpgradeConfig(
        device_type="windows", version=version, download_url="http://worker/upgrade.zip"
    ))


def add_machine(db, machine_id, ip, status="online", version="1.0.0"):
    db.add(EnvMachine(
        id=machine_id, namespace="ns", ip=ip, device_type="windows", status=status, version=version
    ))
