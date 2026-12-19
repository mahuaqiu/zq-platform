#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-19
@File: test_merge_extra_message_script.py
@Desc: 合并脚本单测：用内存 sqlite 跑真实 SQL，不连真实 DB 和 Redis
"""
import importlib.util
import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app import database as app_database
from core.env_machine.model import EnvMachine
from tests.upgrade_queue_test_support import SessionContext, SqliteSession

BACKEND_DIR = Path(__file__).resolve().parents[1]
SCRIPT = BACKEND_DIR / "scripts" / "merge_extra_message.py"

ACCOUNT = {"account": "tester", "password": "secret-pwd", "name": "张三"}
OTHER = {"account": "webrtc", "password": "another-pwd"}


def _forbidden_session():
    raise AssertionError("测试不应连接真实数据库")


@pytest.fixture
def merge_script(monkeypatch):
    """按路径加载脚本模块。先把真会话工厂换成直接报错，脚本 import 到的就是这个替身"""
    monkeypatch.setattr(app_database, "AsyncSessionLocal", _forbidden_session)
    spec = importlib.util.spec_from_file_location("merge_extra_message", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    EnvMachine.__table__.create(engine)
    with sessionmaker(bind=engine)() as session:
        yield SqliteSession(session)


def add_machine(db, machine_id, ip, extra_message):
    db.add(EnvMachine(
        id=machine_id,
        namespace="meeting_gamma",
        device_type="windows",
        ip=ip,
        port="8088",
        status="online",
        available=True,
        is_virtual=False,
        mark=",".join(key for key, value in extra_message.items() if isinstance(value, dict)),
        extra_message=extra_message,
    ))


async def seed(db):
    add_machine(db, "merge-me", "10.0.0.1", {
        "window_a": dict(ACCOUNT), "window_b": dict(ACCOUNT), "window_c": dict(ACCOUNT),
        "web_test": dict(OTHER),
    })
    add_machine(db, "leave-me", "10.0.0.2", {"window_a": dict(ACCOUNT), "web_test": dict(OTHER)})
    add_machine(db, "conflict-me", "10.0.0.3", {"a,b": dict(ACCOUNT), "b": dict(OTHER)})
    await db.commit()


def extra_of(db, machine_id):
    return db.read(select(EnvMachine.extra_message).where(EnvMachine.id == machine_id))[0][0]


class TestScan:
    async def test_plans_only_devices_with_identical_configs(self, db, merge_script) -> None:
        await seed(db)

        plans, conflicts, scanned = await merge_script.scan(db)

        assert scanned == 3
        assert [plan["id"] for plan in plans] == ["merge-me"]
        assert plans[0]["after"] == {
            "window_a,window_b,window_c": ACCOUNT,
            "web_test": OTHER,
        }
        assert plans[0]["key_count_before"] == 4
        assert plans[0]["key_count_after"] == 2
        assert plans[0]["merged_groups"] == [
            {"source_keys": ["window_a", "window_b", "window_c"], "key": "window_a,window_b,window_c"},
        ]
        assert conflicts == [
            {"namespace": "meeting_gamma", "ip": "10.0.0.3", "device_type": "windows", "tags": ["b"]},
        ]

    async def test_namespace_filter(self, db, merge_script) -> None:
        await seed(db)
        db.add(EnvMachine(
            id="other-ns", namespace="meeting_app", device_type="windows", ip="10.0.0.9",
            status="online", available=False, is_virtual=False,
            extra_message={"x": dict(ACCOUNT), "y": dict(ACCOUNT)},
        ))

        plans, _, scanned = await merge_script.scan(db, namespace="meeting_app")

        assert scanned == 1
        assert [plan["id"] for plan in plans] == ["other-ns"]

    async def test_ignores_deleted_and_empty_rows(self, db, merge_script) -> None:
        db.add(EnvMachine(
            id="deleted", namespace="meeting_gamma", device_type="windows", ip="10.0.0.4",
            status="offline", available=False, is_virtual=False, is_deleted=True,
            extra_message={"x": dict(ACCOUNT), "y": dict(ACCOUNT)},
        ))
        db.add(EnvMachine(
            id="empty", namespace="meeting_gamma", device_type="windows", ip="10.0.0.5",
            status="offline", available=False, is_virtual=False,
        ))

        plans, conflicts, scanned = await merge_script.scan(db)

        assert (plans, conflicts, scanned) == ([], [], 0)


class TestApply:
    async def test_writes_merged_data_and_is_idempotent(self, db, merge_script) -> None:
        await seed(db)
        plans, _, _ = await merge_script.scan(db)

        applied_ids, stale = await merge_script.apply_plans(db, plans)

        assert (applied_ids, stale) == (["merge-me"], [])
        assert extra_of(db, "merge-me") == {"window_a,window_b,window_c": ACCOUNT, "web_test": OTHER}
        assert extra_of(db, "leave-me") == {"window_a": ACCOUNT, "web_test": OTHER}
        assert extra_of(db, "conflict-me") == {"a,b": ACCOUNT, "b": OTHER}
        # 再扫一次没有可合并的设备：脚本可以重复执行
        assert (await merge_script.scan(db))[0] == []

    async def test_does_not_overwrite_device_edited_after_scan(self, db, merge_script) -> None:
        await seed(db)
        plans, _, _ = await merge_script.scan(db)
        # 扫描之后设备被编辑过（原文变了），不能把别人刚保存的内容覆盖掉
        await db.execute(
            EnvMachine.__table__.update()
            .where(EnvMachine.id == "merge-me")
            .values(extra_message={"window_a": dict(OTHER), "window_b": dict(ACCOUNT)})
        )

        applied_ids, stale = await merge_script.apply_plans(db, plans)

        assert (applied_ids, stale) == ([], plans)
        assert extra_of(db, "merge-me") == {"window_a": OTHER, "window_b": ACCOUNT}


class TestBackup:
    async def test_backup_keeps_data_before_merge(self, db, merge_script, tmp_path) -> None:
        await seed(db)
        plans, _, _ = await merge_script.scan(db)

        path = merge_script.write_backup(plans, tmp_path)
        payload = json.loads(path.read_text(encoding="utf-8"))

        assert path.parent == tmp_path
        assert [m["id"] for m in payload["machines"]] == ["merge-me"]
        assert payload["machines"][0]["before"] == {
            "window_a": ACCOUNT, "window_b": ACCOUNT, "window_c": ACCOUNT, "web_test": OTHER,
        }
        # 中文原样写入，方便人工核对
        assert "张三" in path.read_text(encoding="utf-8")


class RunHarness:
    """run() 的测试替身环境：内部会话指向内存 sqlite，缓存刷新只记录设备 ID"""

    def __init__(self, module, backup_dir, synced):
        self.module = module
        self.backup_dir = backup_dir
        self.synced = synced

    async def run(self, *flags) -> int:
        args = self.module.parse_args(["--backup-dir", str(self.backup_dir), *flags])
        return await self.module.run(args)


class TestRun:
    @pytest.fixture
    def harness(self, merge_script, db, monkeypatch, tmp_path):
        synced = []

        async def fake_sync_cache(machine_ids):
            synced.extend(machine_ids)

        monkeypatch.setattr(merge_script, "AsyncSessionLocal", lambda: SessionContext(db))
        monkeypatch.setattr(merge_script, "sync_cache", fake_sync_cache)
        return RunHarness(merge_script, tmp_path, synced)

    async def test_preview_does_not_write(self, db, harness) -> None:
        await seed(db)

        code = await harness.run()

        assert code == 0
        assert extra_of(db, "merge-me")["window_a"] == ACCOUNT
        assert harness.synced == []
        assert list(harness.backup_dir.iterdir()) == []

    async def test_apply_merges_backups_up_and_reports_conflict(self, db, harness, capsys) -> None:
        await seed(db)

        code = await harness.run("--apply")

        # 有冲突设备时返回 2，提醒还有设备需要人工处理
        assert code == 2
        assert extra_of(db, "merge-me") == {"window_a,window_b,window_c": ACCOUNT, "web_test": OTHER}
        assert extra_of(db, "conflict-me") == {"a,b": ACCOUNT, "b": OTHER}
        assert harness.synced == ["merge-me"]
        backups = list(harness.backup_dir.iterdir())
        assert len(backups) == 1
        assert json.loads(backups[0].read_text(encoding="utf-8"))["machines"][0]["before"]["window_a"] == ACCOUNT
        output = capsys.readouterr().out
        assert "window_a + window_b + window_c  →  window_a,window_b,window_c" in output
        assert "10.0.0.3 (windows): b" in output
        assert "合并完成: 成功 1 台" in output

    async def test_second_apply_has_nothing_to_do(self, db, harness, capsys) -> None:
        await seed(db)
        await harness.run("--apply")
        capsys.readouterr()

        code = await harness.run("--apply")

        assert code == 2  # 冲突设备仍在
        assert harness.synced == ["merge-me"]
        assert "没有可合并的设备" in capsys.readouterr().out

    async def test_restore_puts_the_original_data_back(self, db, harness) -> None:
        await seed(db)
        await harness.run("--apply")
        backup = next(harness.backup_dir.iterdir())

        code = await harness.run("--restore", str(backup))

        assert code == 0
        assert extra_of(db, "merge-me") == {
            "window_a": ACCOUNT, "window_b": ACCOUNT, "window_c": ACCOUNT, "web_test": OTHER,
        }
