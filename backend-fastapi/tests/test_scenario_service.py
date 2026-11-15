# tests/test_scenario_service.py
"""ScenarioService 状态机与步骤管理单测。"""
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.scenario import service as scenario_service
from core.scenario.model import ScenarioScenario, ScenarioScreenshot, ScenarioStep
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


async def test_get_detail_maps_shot_urls(monkeypatch):
    """get_detail: 截图批量加载 -> screenshot_url / extra_shots.url 映射，缺失 shot 降级为 url=None。"""
    db = _db()
    scn = ScenarioScenario(
        id="sid", name="回放场景", namespace="Gamma",
        users_config=[{"user": "A", "tag": "web"}], status="saved",
    )
    steps = [
        ScenarioStep(
            id="st1", scenario_id="sid", seq=0, user="A", source="recorded",
            action_type="ocr_click", action_params={"target": "快速会议"}, screenshot_id="shot1",
        ),
        ScenarioStep(
            id="st2", scenario_id="sid", seq=1, user="B", source="manual",
            action_type="cmd_exec", action_params={"value": "x"}, screenshot_id=None,
            extra_shots=[{"user": "B", "shot_id": "shot2"}, {"user": "C", "shot_id": "shot_gone"}],
        ),
    ]
    async def fake_get(db_, sid): return scn
    async def fake_steps(db_, sid): return steps
    monkeypatch.setattr(scenario_service.ScenarioService, "get_by_id", fake_get)
    monkeypatch.setattr(scenario_service.ScenarioService, "get_steps", fake_steps)

    shot_rows = [
        ScenarioScreenshot(id="shot1", scenario_id="sid", file_path="sid/a.jpg"),
        ScenarioScreenshot(id="shot2", scenario_id="sid", file_path="sid/b.jpg"),
    ]
    fake_result = MagicMock()
    fake_result.scalars.return_value = shot_rows
    db.execute = AsyncMock(return_value=fake_result)

    detail = await scenario_service.ScenarioService.get_detail(db, "sid")

    assert detail["id"] == "sid"
    assert detail["status"] == "saved"
    assert detail["users_config"] == [{"user": "A", "tag": "web"}]
    assert len(detail["steps"]) == 2

    # 批量加载：一次 IN 查询覆盖主截图 + extra_shots 全部 shot_id
    db.execute.assert_awaited_once()
    executed_stmt = db.execute.call_args[0][0]
    sql = str(executed_stmt.compile(compile_kwargs={"literal_binds": True}))
    for shot_id in ("shot1", "shot2", "shot_gone"):
        assert shot_id in sql

    s1, s2 = detail["steps"]
    assert s1["screenshot_url"] == "/scenario-shots/sid/a.jpg"
    assert s2["screenshot_url"] is None  # 无主截图
    assert s2["extra_shots"][0] == {"user": "B", "url": "/scenario-shots/sid/b.jpg"}
    assert s2["extra_shots"][1] == {"user": "C", "url": None}  # 缺失 shot 降级为 None
    assert s1["action_params"] == {"target": "快速会议"}
