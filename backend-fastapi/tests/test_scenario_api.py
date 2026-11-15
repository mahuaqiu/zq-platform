# tests/test_scenario_api.py
"""场景 API 端点单测（直调端点函数 + monkeypatch，风格同 test_keepusing_limit.py）。"""
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from core.scenario import api as scenario_api
from core.scenario.schema import ScenarioCreateRequest, ScenarioSaveRequest


async def test_create_endpoint_returns_id(monkeypatch):
    db = AsyncMock()
    called = {}
    async def fake_create(db_, data, user_id):
        called["data"] = data
        return {"id": "sid1", "status": "draft"}
    monkeypatch.setattr(scenario_api.scenario_service.ScenarioService, "create_draft", fake_create)
    monkeypatch.setattr(scenario_api.get_current_user_id, "__wrapped__", scenario_api.get_current_user_id, raising=False)
    resp = await scenario_api.create_scenario(
        ScenarioCreateRequest(name="s", namespace="Gamma", users_config=[{"user": "A", "tag": "web"}]),
        db=db, user_id="u1",
    )
    assert resp["id"] == "sid1"
    assert resp["status"] == "draft"


async def test_save_endpoint_calls_service(monkeypatch):
    db = AsyncMock()
    async def fake_save(db_, sid, data):
        assert data.steps is not None
        return {"id": sid, "status": "saved"}
    monkeypatch.setattr(scenario_api.scenario_service.ScenarioService, "save", fake_save)
    resp = await scenario_api.save_scenario(
        "sid", ScenarioSaveRequest(steps=[{"user": "A", "action_type": "click"}]),
        db=db,
    )
    assert resp["status"] == "saved"


async def test_save_endpoint_maps_missing_scenario_to_404(monkeypatch):
    """save 抛 ValueError("场景不存在") 时端点应转 HTTPException 404。"""
    db = AsyncMock()
    async def fake_save(db_, sid, data):
        raise ValueError("场景不存在")
    monkeypatch.setattr(scenario_api.scenario_service.ScenarioService, "save", fake_save)
    with pytest.raises(HTTPException) as exc_info:
        await scenario_api.save_scenario(
            "sid", ScenarioSaveRequest(steps=[{"user": "A", "action_type": "click"}]),
            db=db,
        )
    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "场景不存在"
