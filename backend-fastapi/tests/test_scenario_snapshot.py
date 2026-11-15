# tests/test_scenario_snapshot.py
"""插入步骤(多设备快照)单测。"""
from unittest.mock import AsyncMock, MagicMock

from core.scenario import service as scenario_service
from core.scenario.model import ScenarioScenario


async def test_insert_snapshot_collects_all_devices(monkeypatch):
    db = AsyncMock()
    db.add = MagicMock()  # service 层 db.add 为同步调用，避免 AsyncMock 产生未 await 协程告警
    db.commit = AsyncMock()
    scn = ScenarioScenario(
        id="sid1", name="s", namespace="Gamma",
        users_config=[{"user": "A", "tag": "web"}, {"user": "B", "tag": "windows"}],
        machines={"A": {"id": "m1"}, "B": {"id": "m2"}},
        status="draft", sys_creator_id="u1",
    )
    async def fake_get(db_, sid): return scn
    monkeypatch.setattr(scenario_service.ScenarioService, "get_by_id", fake_get)
    async def fake_max(db_, sid): return 7
    monkeypatch.setattr(scenario_service.ScenarioService, "_max_seq", fake_max)
    async def fake_shot(db_, sid, b64, user):
        assert b64 == "ZmFrZQ=="
        return type("Shot", (), {"id": f"shot_{user}"})()
    # 说明: brief 原文为 monkeypatch.setattr(scenario_service.shot_store, ...)，
    # 但 service.py 无模块级 shot_store 属性(仅方法内 import)，
    # 故改为按模块路径打补丁 —— 方法内 from-import 在调用时经模块属性解析，补丁生效。
    monkeypatch.setattr("core.scenario.shot_store.save_screenshot", fake_shot)
    shots_by_machine = {"m1": "ZmFrZQ==", "m2": "ZmFrZQ=="}
    # 说明: _capture_machine_shot 是 ScenarioService 的 classmethod(brief Step 3)，
    # 不是模块级函数，须在类上打补丁才能被 cls._capture_machine_shot 命中。
    monkeypatch.setattr(
        scenario_service.ScenarioService, "_capture_machine_shot",
        AsyncMock(side_effect=lambda db_, mid: shots_by_machine[mid]),
    )
    broadcast = AsyncMock()
    monkeypatch.setattr(scenario_service.ws_manager, "broadcast_to_group", broadcast)
    result = await scenario_service.ScenarioService.insert_snapshot(db, "sid1")
    assert result["seq"] == 8
    assert {e["user"] for e in result["extra_shots"]} == {"A", "B"}
    step = db.add.call_args[0][0]
    assert step.action_type == "screenshot"
    assert step.source == "manual"


async def test_insert_snapshot_broadcasts_scenario_step(monkeypatch):
    """插入快照落库后广播 scenario_step：录制工作台操作流随推送自动刷新。"""
    db = AsyncMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    scn = ScenarioScenario(
        id="sid1", name="s", namespace="Gamma",
        users_config=[{"user": "A", "tag": "web"}],
        machines={"A": {"id": "m1"}},
        status="draft", sys_creator_id="u1",
    )
    async def fake_get(db_, sid): return scn
    monkeypatch.setattr(scenario_service.ScenarioService, "get_by_id", fake_get)
    async def fake_max(db_, sid): return 0
    monkeypatch.setattr(scenario_service.ScenarioService, "_max_seq", fake_max)
    async def fake_shot(db_, sid, b64, user):
        return type("Shot", (), {"id": "shot_A"})()
    monkeypatch.setattr("core.scenario.shot_store.save_screenshot", fake_shot)
    monkeypatch.setattr(
        scenario_service.ScenarioService, "_capture_machine_shot",
        AsyncMock(return_value="ZmFrZQ=="),
    )
    broadcast = AsyncMock()
    monkeypatch.setattr(scenario_service.ws_manager, "broadcast_to_group", broadcast)

    await scenario_service.ScenarioService.insert_snapshot(db, "sid1")

    assert broadcast.await_count == 1
    group, message = broadcast.await_args.args
    assert group == "notifications_user_u1"
    assert message["type"] == "scenario_step"
    assert message["data"]["scenario_id"] == "sid1"
    assert message["data"]["added"] == 1
