# tests/test_scenario_cleanup.py
"""超时会话清理单测。"""
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.scenario import cleanup as scenario_cleanup
from core.scenario.model import ScenarioScenario


async def test_cleanup_releases_expired(monkeypatch):
    expired = ScenarioScenario(
        id="s1", name="s", namespace="G", users_config=[],
        status="draft", recording_started_at=datetime.now() - timedelta(minutes=31),
        machines={"A": {"id": "m1"}},
    )
    fresh = ScenarioScenario(
        id="s2", name="s", namespace="G", users_config=[],
        status="draft", recording_started_at=datetime.now() - timedelta(minutes=5),
    )
    class FakeResult:
        def __init__(self, items): self._items = items
        def scalars(self): return [i for i in self._items]
    db = AsyncMock()
    db.execute = AsyncMock(return_value=FakeResult([expired, fresh]))
    db.commit = AsyncMock()
    released = []
    async def fake_release(db_, mid):
        released.append(mid); return True, None
    monkeypatch.setattr(scenario_cleanup, "AsyncSessionLocal", lambda: MagicMock(
        __aenter__=AsyncMock(return_value=db), __aexit__=AsyncMock(return_value=None)))
    monkeypatch.setattr("core.env_machine.pool_manager.EnvPoolManager.release_machine", fake_release)
    n = await scenario_cleanup.cleanup_expired_recordings()
    assert n == 1
    assert released == ["m1"]
    assert expired.recording_started_at is None


async def test_cleanup_notifies_worker_stop_and_clears_machines(monkeypatch):
    """兜底清理：被释放设备须通知 worker stop（防幽灵录制），并清空 machines 引用。"""
    expired = ScenarioScenario(
        id="s1", name="s", namespace="G", users_config=[],
        status="draft", recording_session_id="rs_old",
        recording_started_at=datetime.now() - timedelta(minutes=31),
        machines={
            "A": {"id": "m1", "ip": "1.1.1.1", "port": "9000", "device_type": "web", "device_sn": "snA"},
            "B": {"id": "m2", "ip": "1.1.1.2", "port": "9000", "device_type": "windows", "device_sn": "snB"},
        },
    )
    class FakeResult:
        def __init__(self, items): self._items = items
        def scalars(self): return [i for i in self._items]
    db = AsyncMock()
    db.execute = AsyncMock(return_value=FakeResult([expired]))
    db.commit = AsyncMock()
    released = []
    async def fake_release(db_, mid):
        released.append(mid); return True, None
    monkeypatch.setattr(scenario_cleanup, "AsyncSessionLocal", lambda: MagicMock(
        __aenter__=AsyncMock(return_value=db), __aexit__=AsyncMock(return_value=None)))
    monkeypatch.setattr("core.env_machine.pool_manager.EnvPoolManager.release_machine", fake_release)
    # cleanup 内为函数内 lazy import（`from core.scenario.service import _notify_worker_record`），
    # 故 patch 目标须是 service 模块属性。
    stops = []
    async def fake_notify(machines, scenario_id, session_id, start):
        stops.append({"machines": machines, "scenario_id": scenario_id,
                      "session_id": session_id, "start": start})
    monkeypatch.setattr("core.scenario.service._notify_worker_record", fake_notify)
    n = await scenario_cleanup.cleanup_expired_recordings()
    assert n == 1
    assert released == ["m1", "m2"]
    # 每台被释放设备都收到 stop 通知
    assert len(stops) == 1
    assert stops[0]["start"] is False
    assert stops[0]["scenario_id"] == "s1"
    assert stops[0]["session_id"] == "rs_old"
    assert set(stops[0]["machines"].keys()) == {"A", "B"}
    # 会话字段与 machines 引用一并清空
    assert expired.recording_session_id is None
    assert expired.recording_started_at is None
    assert expired.machines is None


async def test_cleanup_worker_stop_failure_does_not_block(monkeypatch):
    """通知 worker stop 失败仅日志，不阻断释放与清理。"""
    expired = ScenarioScenario(
        id="s1", name="s", namespace="G", users_config=[],
        status="draft", recording_session_id="rs_old",
        recording_started_at=datetime.now() - timedelta(minutes=31),
        machines={"A": {"id": "m1", "ip": "1.1.1.1", "port": "9000",
                        "device_type": "web", "device_sn": "snA"}},
    )
    class FakeResult:
        def __init__(self, items): self._items = items
        def scalars(self): return [i for i in self._items]
    db = AsyncMock()
    db.execute = AsyncMock(return_value=FakeResult([expired]))
    db.commit = AsyncMock()
    released = []
    async def fake_release(db_, mid):
        released.append(mid); return True, None
    monkeypatch.setattr(scenario_cleanup, "AsyncSessionLocal", lambda: MagicMock(
        __aenter__=AsyncMock(return_value=db), __aexit__=AsyncMock(return_value=None)))
    monkeypatch.setattr("core.env_machine.pool_manager.EnvPoolManager.release_machine", fake_release)
    async def boom(*a, **kw):
        raise RuntimeError("worker down")
    monkeypatch.setattr("core.scenario.service._notify_worker_record", boom)
    n = await scenario_cleanup.cleanup_expired_recordings()
    assert n == 1
    assert released == ["m1"]
    assert expired.machines is None
