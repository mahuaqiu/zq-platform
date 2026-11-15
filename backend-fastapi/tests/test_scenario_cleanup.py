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
