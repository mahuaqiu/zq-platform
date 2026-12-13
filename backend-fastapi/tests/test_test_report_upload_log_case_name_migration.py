#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-12
@File: test_test_report_upload_log_case_name_migration.py
@Desc: 上传日志新增 case_name 的迁移内容（打桩 alembic.op 记录调用，不连数据库）
"""
import importlib.util
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

# 模型类名以 Test 开头，直接 import 进测试模块会被 pytest 当成测试类收集，统一用模块别名引用
from core.test_report import model as report_model

BACKEND_DIR = Path(__file__).resolve().parents[1]
MIGRATION_FILE = BACKEND_DIR / "alembic" / "versions" / "20261212_upload_log_case_name.py"


class FakeOp:
    """记录 alembic.op 上的调用"""

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.calls.append((name, args, kwargs))

        return record


def load_migration():
    spec = importlib.util.spec_from_file_location("test_report_upload_log_case_name_migration", MIGRATION_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.op = FakeOp()
    return module


def test_upgrade_adds_nullable_case_name_to_upload_log():
    migration = load_migration()

    migration.upgrade()

    [(name, args, kwargs)] = migration.op.calls
    assert name == "add_column"
    assert args[0] == "test_report_upload_log"
    assert (args[1].name, args[1].type.length, args[1].nullable) == ("case_name", 200, True)


def test_downgrade_drops_case_name():
    migration = load_migration()

    migration.downgrade()

    assert migration.op.calls == [("drop_column", ("test_report_upload_log", "case_name"), {})]


def test_migration_follows_previous_head_and_leaves_single_head(monkeypatch):
    """迁移接在 20261206_device_version 之后，且全库仍是单头"""
    monkeypatch.chdir(BACKEND_DIR)
    script = ScriptDirectory.from_config(Config(str(BACKEND_DIR / "alembic.ini")))
    migration = load_migration()

    assert migration.down_revision == "20261206_device_version"
    (head,) = script.get_heads()
    assert migration.revision in {rev.revision for rev in script.walk_revisions(head=head)}


def test_model_matches_the_migrated_structure():
    column = report_model.TestReportUploadLog.__table__.columns["case_name"]

    assert column.nullable is True
    assert column.type.length == 200
