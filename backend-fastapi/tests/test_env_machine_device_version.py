#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_env_machine_device_version.py
@Desc: 设备系统版本号（device_version）的迁移内容与注册落库
"""
import importlib.util
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory

from core.env_machine.model import EnvMachine
from core.env_machine.schema import EnvRegisterRequest
from core.env_machine.service import (
    _get_reported_device_version,
    _register_env_machine,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
MIGRATION_FILE = BACKEND_DIR / "alembic" / "versions" / "20261206_device_version.py"


class FakeOp:
    """记录 alembic.op 上的调用"""

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.calls.append((name, args, kwargs))

        return record


def load_migration():
    spec = importlib.util.spec_from_file_location("env_machine_device_version_migration", MIGRATION_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.op = FakeOp()
    return module


def test_upgrade_adds_nullable_device_version_and_downgrade_removes_it():
    migration = load_migration()

    migration.upgrade()
    upgrade_calls = migration.op.calls
    migration.op = FakeOp()
    migration.downgrade()

    ((name, args, kwargs),) = upgrade_calls
    assert (name, args[0], kwargs) == ("add_column", "env_machine", {})
    column = args[1]
    assert (column.name, column.type.length, column.nullable) == ("device_version", 64, True)
    assert migration.op.calls == [("drop_column", ("env_machine", "device_version"), {})]


def test_migration_follows_test_report_head_and_stays_single_head(monkeypatch):
    """迁移接在测试报告迁移 c3e5a7f9b1d2 之后，全库仍只有一个头。"""
    monkeypatch.chdir(BACKEND_DIR)
    script = ScriptDirectory.from_config(Config(str(BACKEND_DIR / "alembic.ini")))
    migration = load_migration()

    assert migration.down_revision == "c3e5a7f9b1d2"
    # 本迁移之后还会接新的迁移：只要求全库仍是单头，且本迁移在唯一头的祖先链上
    (head,) = script.get_heads()
    assert migration.revision in {rev.revision for rev in script.walk_revisions(head=head)}


def test_model_matches_the_migrated_structure():
    column = EnvMachine.__table__.columns["device_version"]
    assert column.type.length == 64
    assert column.nullable is True


def test_reported_device_version_reads_host_and_device_values():
    """宿主机平台取字符串，带 SN 设备取 {SN: 版本号}。"""
    device_versions = {
        "windows": "10.0.26100.9711",
        "harmony_pc": {"pc-001": "HAD-W24 7.0.0.111"},
    }

    assert _get_reported_device_version(device_versions, "windows") == "10.0.26100.9711"
    assert _get_reported_device_version(device_versions, "harmony_pc", "pc-001") == "HAD-W24 7.0.0.111"


def test_reported_device_version_missing_or_malformed_is_none():
    """旧 Worker 不上报、设备未上报或类型不符时不覆盖已存版本。"""
    assert _get_reported_device_version(None, "windows") is None
    assert _get_reported_device_version({}, "windows") is None
    assert _get_reported_device_version({"windows": ""}, "windows") is None
    assert _get_reported_device_version({"windows": {"x": "1"}}, "windows") is None
    assert _get_reported_device_version({"harmony_pc": {}}, "harmony_pc", "pc-001") is None
    assert _get_reported_device_version({"harmony_pc": "HAD-W24"}, "harmony_pc", "pc-001") is None


def _db():
    db = MagicMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    return db


def _existing_machine(machine_id: str, device_type: str, device_sn=None):
    machine = MagicMock()
    machine.id = machine_id
    machine.namespace = "meeting_public"
    machine.ip = "10.0.0.1"
    machine.port = "8088"
    machine.device_type = device_type
    machine.device_sn = device_sn
    machine.extra_message = None
    machine.mark = ""
    machine.note = ""
    machine.asset_number = ""
    machine.available = True
    machine.status = "online"
    machine.version = "1.0.0"
    machine.config_version = None
    machine.scripts = None
    return machine


@contextmanager
def _patched_registration(machine_lookup, machines=([], 0)):
    """注册链路依赖的查询与缓存操作全部打桩，单测不依赖数据库和 Redis。"""
    with (
        patch(
            "core.env_machine.service._get_registration_machine",
            new=AsyncMock(side_effect=machine_lookup),
        ),
        patch(
            "core.env_machine.service.EnvMachineService.get_by_namespace",
            new=AsyncMock(return_value=machines),
        ),
        patch("core.env_machine.service.EnvPoolManager.remove_machine_from_cache", new=AsyncMock()),
        patch("core.env_machine.service.EnvPoolManager.sync_machine_to_cache", new=AsyncMock()),
    ):
        yield


@pytest.mark.asyncio
async def test_new_machines_store_reported_device_versions() -> None:
    """新注册的宿主机和带 SN 设备各自落自己的设备系统版本，未上报的保持为空。"""
    db = _db()
    request = EnvRegisterRequest(
        ip="10.0.0.1",
        port="8088",
        namespace="meeting_public",
        devices={"windows": [], "harmony_pc": ["pc-001", "pc-002"]},
        device_versions={
            "windows": "10.0.26100.9711",
            "web": "10.0.26100.9711",
            "harmony_pc": {"pc-001": "HAD-W24 7.0.0.111"},
        },
    )

    with _patched_registration(lambda *args, **kwargs: None):
        response = await _register_env_machine(request, db)

    assert response.status == "success"
    added = [call.args[0] for call in db.add.call_args_list]
    assert [(machine.device_type, machine.device_sn, machine.device_version) for machine in added] == [
        ("windows", None, "10.0.26100.9711"),
        ("harmony_pc", "pc-001", "HAD-W24 7.0.0.111"),
        ("harmony_pc", "pc-002", None),
    ]


@pytest.mark.asyncio
async def test_existing_machine_device_version_is_refreshed_on_registration() -> None:
    """已注册设备随注册更新设备系统版本，Worker 软件版本不受影响。"""
    db = _db()
    machine = _existing_machine("machine-1", "harmony_pc", "pc-001")
    machine.device_version = "HAD-W24 7.0.0.100"
    request = EnvRegisterRequest(
        ip="10.0.0.1",
        port="8088",
        namespace="meeting_public",
        devices={"harmony_pc": ["pc-001"]},
        device_versions={"harmony_pc": {"pc-001": "HAD-W24 7.0.0.111"}},
    )

    with _patched_registration(lambda *args, **kwargs: machine, machines=([machine], 1)):
        await _register_env_machine(request, db)

    assert machine.device_version == "HAD-W24 7.0.0.111"
    assert machine.version == "1.0.0"
    db.add.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("device_sns", [["pc-001", "pc-002"], ["pc-002", "pc-001"]])
async def test_mixed_registration_only_inserts_unknown_devices(device_sns) -> None:
    """同一次注册里已存在和新建的设备各一台（两种顺序）：只插入新建的那台，已存在的只更新版本。"""
    db = _db()
    existing = _existing_machine("machine-1", "harmony_pc", "pc-001")
    existing.device_version = "HAD-W24 7.0.0.100"
    request = EnvRegisterRequest(
        ip="10.0.0.1",
        port="8088",
        namespace="meeting_public",
        devices={"harmony_pc": device_sns},
        device_versions={
            "harmony_pc": {"pc-001": "HAD-W24 7.0.0.111", "pc-002": "HAD-W24 7.0.0.111"}
        },
    )

    with _patched_registration(
        lambda *args, **kwargs: existing if kwargs.get("device_sn") == "pc-001" else None
    ):
        await _register_env_machine(request, db)

    added = [call.args[0] for call in db.add.call_args_list]
    assert [(machine.device_sn, machine.device_version) for machine in added] == [
        ("pc-002", "HAD-W24 7.0.0.111")
    ]
    assert existing.device_version == "HAD-W24 7.0.0.111"


@pytest.mark.asyncio
async def test_registration_without_device_versions_keeps_stored_value() -> None:
    """旧版 Worker 的注册请求不带 device_versions，已存的设备版本保持不变。"""
    db = _db()
    machine = _existing_machine("machine-1", "windows")
    machine.device_version = "10.0.26100.9711"
    request = EnvRegisterRequest(
        ip="10.0.0.1",
        port="8088",
        namespace="meeting_public",
        devices={"windows": []},
    )

    with _patched_registration(lambda *args, **kwargs: machine, machines=([machine], 1)):
        await _register_env_machine(request, db)

    assert request.device_versions is None
    assert machine.device_version == "10.0.26100.9711"


@pytest.mark.asyncio
async def test_unknown_version_marker_overwrites_stored_value() -> None:
    """Worker 查询或解析失败时上报 "-"：覆盖已存的旧版本号，而不是保留过期值。"""
    db = _db()
    machine = _existing_machine("machine-1", "windows")
    machine.device_version = "10.0.26100.9711"
    request = EnvRegisterRequest(
        ip="10.0.0.1",
        port="8088",
        namespace="meeting_public",
        devices={"windows": []},
        device_versions={"windows": "-"},
    )

    with _patched_registration(lambda *args, **kwargs: machine, machines=([machine], 1)):
        await _register_env_machine(request, db)

    assert machine.device_version == "-"
