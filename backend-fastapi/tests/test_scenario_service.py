# tests/test_scenario_service.py
"""ScenarioService 状态机与步骤管理单测。"""
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.scenario import service as scenario_service
from core.scenario.model import ScenarioScenario, ScenarioStep
from core.scenario.schema import ScenarioCreateRequest, ScenarioSaveRequest, StepIn


def _db():
    db = AsyncMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    return db


async def test_create_draft_defaults(monkeypatch):
    db = _db()
    data = ScenarioCreateRequest(
        name="会议等候室功能", namespace="Gamma",
        users_config=[{"user": "A", "tag": "web"}, {"user": "B", "tag": "windows"}],
    )
    scn = await scenario_service.ScenarioService.create_draft(db, data, user_id="u1")
    assert scn.status == "draft"
    assert scn.users_config == [u.model_dump() for u in data.users_config]
    db.add.assert_called_once()
    db.commit.assert_awaited()


async def test_save_replaces_steps_and_marks_saved(monkeypatch):
    db = _db()
    scn = ScenarioScenario(name="s", namespace="Gamma", users_config=[{"user": "A", "tag": "web"}], status="draft")
    async def fake_get(db_, sid): return scn
    monkeypatch.setattr(scenario_service.ScenarioService, "get_by_id", fake_get)
    del_steps = AsyncMock()
    monkeypatch.setattr(scenario_service.ScenarioService, "_delete_steps", del_steps)
    saved = await scenario_service.ScenarioService.save(
        db, "sid",
        ScenarioSaveRequest(steps=[
            StepIn(user="A", action_type="ocr_click", action_params={"target": "快速会议"}),
            StepIn(user="B", action_type="cmd_exec", action_params={"value": "x"}, source="manual", enabled=False),
        ]),
    )
    assert saved.status == "saved"
    assert db.add.call_count == 2
    del_steps.assert_awaited_once()


async def test_add_steps_batch_sequential_seq(monkeypatch):
    db = _db()
    async def fake_max_seq(db_, sid): return 3
    monkeypatch.setattr(scenario_service.ScenarioService, "_max_seq", fake_max_seq)
    n = await scenario_service.ScenarioService.add_steps_batch(
        db, "sid", [StepIn(user="A", action_type="click", action_params={"x": 1, "y": 2})]
    )
    assert n == 1
    step = db.add.call_args[0][0]
    assert step.seq == 4
