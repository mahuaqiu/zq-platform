# tests/test_scenario_steps_batch.py
"""worker 步骤回传端点单测。"""
from unittest.mock import AsyncMock

import pytest

from core.scenario import api as scenario_api
from core.scenario import service as scenario_service


async def test_batch_appends_and_notifies(monkeypatch):
    db = AsyncMock()
    db.commit = AsyncMock()
    scn = MagicMockScenario = type("S", (), {"sys_creator_id": "u1", "id": "sid1"})()
    async def fake_get(db_, sid): return scn
    async def fake_batch(db_, sid, steps): return len(steps)
    notified = {}
    async def fake_broadcast(group, message):
        notified["group"] = group
        notified["message"] = message
    # api.py 以 `service as scenario_service` 方式引用服务，端点调用
    # `scenario_service.ScenarioService...`，故 patch 真实属性路径。
    monkeypatch.setattr(scenario_service.ScenarioService, "get_by_id", fake_get)
    monkeypatch.setattr(scenario_service.ScenarioService, "add_steps_batch", fake_batch)
    monkeypatch.setattr(scenario_api.manager, "broadcast_to_group", fake_broadcast)
    body = {"steps": [{"user": "A", "action_type": "click", "action_params": {"x": 1}}]}
    resp = await scenario_api.add_steps_batch("sid1", body, db=db)
    assert resp["added"] == 1
    assert notified["group"] == "notifications_user_u1"
    assert notified["message"]["type"] == "scenario_step"
