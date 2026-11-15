# tests/test_scenario_steps_batch.py
"""worker 步骤回传端点单测。"""
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from core.scenario import api as scenario_api
from core.scenario import service as scenario_service


def _scn_stub(status="draft", recording_session_id="rs1"):
    return type("S", (), {
        "sys_creator_id": "u1", "id": "sid1",
        "status": status, "recording_session_id": recording_session_id,
    })()


async def test_batch_appends_and_notifies(monkeypatch):
    db = AsyncMock()
    db.commit = AsyncMock()
    scn = _scn_stub(status="draft", recording_session_id="rs1")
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


@pytest.mark.parametrize("status,session_id", [
    ("saved", "rs1"),       # 已保存场景不可被追加
    ("draft", None),        # 无录制会话不可被追加（幽灵写入链路）
    ("saved", None),
])
async def test_batch_rejects_not_recording(monkeypatch, status, session_id):
    """非 draft 或无 recording_session_id 的场景 POST batch → 409，不落库。"""
    db = AsyncMock()
    scn = _scn_stub(status=status, recording_session_id=session_id)
    async def fake_get(db_, sid): return scn
    called = []
    async def fake_batch(db_, sid, steps):
        called.append(sid); return len(steps)
    monkeypatch.setattr(scenario_service.ScenarioService, "get_by_id", fake_get)
    monkeypatch.setattr(scenario_service.ScenarioService, "add_steps_batch", fake_batch)
    body = {"steps": [{"user": "A", "action_type": "click", "action_params": {"x": 1}}]}
    with pytest.raises(HTTPException) as exc_info:
        await scenario_api.add_steps_batch("sid1", body, db=db)
    assert exc_info.value.status_code == 409
    assert exc_info.value.detail == "场景不在录制中"
    assert called == []
