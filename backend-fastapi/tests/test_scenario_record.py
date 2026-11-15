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
