# tests/test_scenario_record.py
"""录制会话：分配/通知 worker/keepalive 超时强制释放。"""
from datetime import datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from core.scenario import service as scenario_service
from core.scenario.model import ScenarioScenario


def _scn(started_at=None, machines=None):
    return ScenarioScenario(
        id="sid1", name="s", namespace="Gamma",
        users_config=[{"user": "A", "tag": "web"}, {"user": "B", "tag": "windows"}],
        status="draft", recording_session_id="rs1",
        recording_started_at=started_at, machines=machines,
        sys_creator_id="u1",
    )


async def test_start_record_allocates_and_notifies_workers(monkeypatch):
    db = AsyncMock(); db.commit = AsyncMock(); db.refresh = AsyncMock()
    allocations = {
        "A": {"id": "m1", "ip": "1.1.1.1", "port": "9000", "device_type": "web", "device_sn": None},
        "B": {"id": "m2", "ip": "1.1.1.2", "port": "9000", "device_type": "windows", "device_sn": "snB"},
    }
    # 新会话：无残留设备（machines=None），不触发重入守卫
    scn_fresh = _scn()
    async def fake_get(db_, sid): return scn_fresh
    monkeypatch.setattr(scenario_service.ScenarioService, "get_by_id", fake_get)
    async def fake_alloc(db_, ns, requests, testcase_id=None):
        assert requests == {"A": "web", "B": "windows"}
        return True, allocations
    monkeypatch.setattr(scenario_service, "allocate_machines", fake_alloc)
    posts = []
    async def fake_post(url, payload):
        posts.append(url)
        return True
    monkeypatch.setattr(scenario_service, "notify_worker_record", fake_post)
    scn = await scenario_service.ScenarioService.start_record(db, "sid1", user_id="u1",
        users_config=[{"user": "A", "tag": "web"}, {"user": "B", "tag": "windows"}])
    assert scn["recording_session_id"]
    assert len(posts) == 2
    assert all("/remote/record/start" in u for u in posts)


async def test_keepalive_expires_and_releases(monkeypatch):
    db = AsyncMock(); db.commit = AsyncMock()
    machines = {"A": {"id": "m1"}, "B": {"id": "m2"}}
    scn = _scn(started_at=datetime.now() - timedelta(minutes=31), machines=machines)
    async def fake_get(db_, sid): return scn
    monkeypatch.setattr(scenario_service.ScenarioService, "get_by_id", fake_get)
    released = []
    async def fake_release(db_, mid):
        released.append(mid); return True, None
    monkeypatch.setattr(scenario_service, "release_machine", fake_release)
    stopped = AsyncMock()
    monkeypatch.setattr(scenario_service.ScenarioService, "stop_record", stopped)
    notified = AsyncMock()
    monkeypatch.setattr(scenario_service, "_notify_user", notified)
    resp = await scenario_service.ScenarioService.keepalive(db, "sid1")
    assert resp["expired"] is True
    assert released == ["m1", "m2"]
    stopped.assert_awaited_once()
    notified.assert_awaited_once()


async def test_start_record_releases_stale_machines_before_reallocate(monkeypatch):
    """重入守卫：machines 非空时先通知旧 worker stop + 释放旧设备，再分配新设备。"""
    db = AsyncMock(); db.commit = AsyncMock(); db.refresh = AsyncMock()
    old_machines = {"A": {"id": "m0", "ip": "1.1.1.9", "port": "9000",
                          "device_type": "web", "device_sn": "sn0"}}
    new_allocations = {"A": {"id": "m1", "ip": "1.1.1.1", "port": "9000",
                             "device_type": "web", "device_sn": None}}
    scn = _scn(started_at=datetime.now(), machines=old_machines)
    async def fake_get(db_, sid): return scn
    monkeypatch.setattr(scenario_service.ScenarioService, "get_by_id", fake_get)
    released = []
    async def fake_release(db_, mid):
        released.append(mid); return True, None
    monkeypatch.setattr(scenario_service, "release_machine", fake_release)
    posts = []
    async def fake_post(url, payload):
        posts.append(url); return True
    monkeypatch.setattr(scenario_service, "notify_worker_record", fake_post)
    async def fake_alloc(db_, ns, requests, testcase_id=None):
        return True, new_allocations
    monkeypatch.setattr(scenario_service, "allocate_machines", fake_alloc)
    resp = await scenario_service.ScenarioService.start_record(db, "sid1", user_id="u1")
    # 旧设备先被释放
    assert released == ["m0"]
    # 旧 worker 先收到 stop 通知（新分配通知 start 之前）
    assert any("/remote/record/stop" in u for u in posts)
    assert posts.index(next(u for u in posts if "/remote/record/stop" in u)) == 0
    # 最终 machines 为新分配
    assert resp["machines"] == new_allocations
    assert scn.machines == new_allocations
    assert resp["recording_session_id"]
