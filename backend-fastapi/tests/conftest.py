#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""pytest 公共夹具。"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.env_machine.model import EnvMachine
from core.env_machine.upgrade_model import WorkerUpgradeConfig, WorkerUpgradeQueue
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
