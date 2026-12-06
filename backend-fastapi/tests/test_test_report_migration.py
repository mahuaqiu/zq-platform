#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_migration.py
@Desc: 汇总重做的迁移内容（打桩 alembic.op 记录调用，不连数据库）
"""
import importlib.util
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

# 模型类名以 Test 开头，直接 import 进测试模块会被 pytest 当成测试类收集，统一用模块别名引用
from core.test_report import model as report_model

BACKEND_DIR = Path(__file__).resolve().parents[1]
MIGRATION_FILE = BACKEND_DIR / "alembic" / "versions" / "c3e5a7f9b1d2_test_report_summary_refresh.py"


class FakeOp:
    """记录 alembic.op 上的调用"""

    def __init__(self):
        self.calls = []

    def f(self, name):
        # 迁移用 op.f() 包裹约定命名的索引名，这里原样返回、不计入调用
        return name

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.calls.append((name, args, kwargs))

        return record


def load_migration():
    spec = importlib.util.spec_from_file_location("test_report_summary_refresh_migration", MIGRATION_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.op = FakeOp()
    return module


def summarize(calls):
    """把 op 调用压成可断言的摘要：列对象只看名字、长度、是否可空"""
    summary = []
    for name, args, kwargs in calls:
        args = list(args)
        if name == "add_column":
            column = args[1]
            args[1] = (column.name, getattr(column.type, "length", None), column.nullable)
        summary.append((name, *args, kwargs))
    return summary


def test_upgrade_changes_upload_log_and_summary():
    migration = load_migration()

    migration.upgrade()

    assert summarize(migration.op.calls) == [
        ("drop_index", "idx_task_round_block", {"table_name": "test_report_upload_log"}),
        ("create_index", "idx_task_round_block_file", "test_report_upload_log",
         ["task_project_id", "round", "testcase_block_id", "file_name"], {"unique": True}),
        ("add_column", "test_report_upload_log", ("task_name", 100, True), {}),
        ("create_index", "ix_test_report_upload_log_upload_time", "test_report_upload_log",
         ["upload_time"], {"unique": False}),
        ("add_column", "test_report_summary", ("last_event_time", None, True), {}),
        ("add_column", "test_report_summary", ("raw_purged_at", None, True), {}),
    ]


def test_downgrade_restores_previous_structure():
    migration = load_migration()

    migration.downgrade()

    assert summarize(migration.op.calls) == [
        ("drop_column", "test_report_summary", "raw_purged_at", {}),
        ("drop_column", "test_report_summary", "last_event_time", {}),
        ("drop_index", "ix_test_report_upload_log_upload_time", {"table_name": "test_report_upload_log"}),
        ("drop_column", "test_report_upload_log", "task_name", {}),
        ("drop_index", "idx_task_round_block_file", {"table_name": "test_report_upload_log"}),
        ("create_index", "idx_task_round_block", "test_report_upload_log",
         ["task_project_id", "round", "testcase_block_id"], {"unique": True}),
    ]


def test_migration_follows_previous_head_and_merges_into_single_head(monkeypatch):
    """
    测试报告迁移接在 b2d4e6f8a0c1 之后，与场景回放的迁移链（20261115_scnatom）由合并迁移
    d7a8e9f0b1c2 收成唯一的头：两条链分叉后合并，库可能停在任一条上，单头才能 upgrade head；
    合并点之后接的新迁移不改变这一约束
    """
    monkeypatch.chdir(BACKEND_DIR)
    script = ScriptDirectory.from_config(Config(str(BACKEND_DIR / "alembic.ini")))
    migration = load_migration()

    assert migration.down_revision == "b2d4e6f8a0c1"
    # 合并点之后还会接新的迁移：只要求全库仍是单头，且合并点在唯一头的祖先链上
    heads = script.get_heads()
    assert len(heads) == 1
    assert "d7a8e9f0b1c2" in {rev.revision for rev in script.walk_revisions()}
    assert set(script.get_revision("d7a8e9f0b1c2").down_revision) == {
        migration.revision, "20261115_scnatom",
    }


def test_models_match_the_migrated_structure():
    upload_log = report_model.TestReportUploadLog.__table__

    unique_indexes = [index for index in upload_log.indexes if index.unique]
    assert [index.name for index in unique_indexes] == ["idx_task_round_block_file"]
    assert [column.name for column in unique_indexes[0].columns] == [
        "task_project_id", "round", "testcase_block_id", "file_name",
    ]
    assert "upload_time" in {
        column.name for index in upload_log.indexes for column in index.columns
    }
    assert upload_log.columns["task_name"].nullable is True
    assert upload_log.columns["task_name"].type.length == 100

    summary_columns = report_model.TestReportSummary.__table__.columns
    assert {"last_event_time", "raw_purged_at"} <= set(summary_columns.keys())
