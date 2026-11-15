# tests/test_scenario_steps_batch.py
"""worker 步骤回传端点单测。"""
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from core.scenario import api as scenario_api
from core.scenario import service as scenario_service
from core.scenario.schema import StepIn


def _scn_stub(status="draft", recording_session_id="rs1"):
    return type("S", (), {
        "sys_creator_id": "u1", "id": "sid1", "is_deleted": False,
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


# ---------- 服务层：行锁取号 + 锁内复核 ----------

def _db_with_locked_read(scn):
    """db.execute 桩：记录语句并返回锁定读结果（scalars().first() -> scn）。"""
    executed = []

    async def fake_execute(stmt, *a, **kw):
        executed.append(str(stmt))
        scalars = type("S", (), {"first": staticmethod(lambda: scn)})()
        return type("R", (), {"scalars": staticmethod(lambda: scalars)})()

    db = AsyncMock()
    db.add = AsyncMock()
    db.commit = AsyncMock()
    db.execute = fake_execute
    return db, executed


async def test_batch_locks_scenario_row_before_seq_allocation(monkeypatch):
    """行锁取号：先 FOR UPDATE 锁场景行，锁内按 max+1 落库（并发批次互斥，杜绝重复 seq）。"""
    inserted = {}
    async def fake_insert(db_, sid, steps, start_seq):
        inserted["start_seq"] = start_seq
        return len(steps)
    monkeypatch.setattr(scenario_service.ScenarioService, "_insert_steps", fake_insert)
    async def fake_max(db_, sid): return 5
    monkeypatch.setattr(scenario_service.ScenarioService, "_max_seq", fake_max)

    db, executed = _db_with_locked_read(_scn_stub())
    n = await scenario_service.ScenarioService.add_steps_batch(
        db, "sid1", [StepIn(user="A", action_type="click", action_params={})]
    )
    assert n == 1
    assert "FOR UPDATE" in executed[0].upper().replace("_", " ") or "for update" in executed[0].lower()
    assert inserted["start_seq"] == 6


async def test_batch_revalidates_recording_state_under_lock(monkeypatch):
    """锁内复核：api 守卫之后、落库之前场景被保存/放弃 → 拒绝写入（不再依赖过期的守卫读）。"""
    db, _ = _db_with_locked_read(_scn_stub(status="saved", recording_session_id=None))
    called = []
    async def fake_insert(db_, sid, steps, start_seq):
        called.append(sid); return len(steps)
    monkeypatch.setattr(scenario_service.ScenarioService, "_insert_steps", fake_insert)
    with pytest.raises(ValueError, match="场景不在录制中"):
        await scenario_service.ScenarioService.add_steps_batch(
            db, "sid1", [StepIn(user="A", action_type="click", action_params={})]
        )
    assert called == []


async def test_batch_revalidates_missing_scenario_under_lock():
    """锁内复核：场景已被删除 → 场景不存在。"""
    db, _ = _db_with_locked_read(None)
    with pytest.raises(ValueError, match="场景不存在"):
        await scenario_service.ScenarioService.add_steps_batch(
            db, "sid1", [StepIn(user="A", action_type="click", action_params={})]
        )


async def test_api_maps_service_value_error_to_status_code(monkeypatch):
    """锁内复核抛 ValueError → api 映射 409（录制中）/404（不存在）。"""
    db = AsyncMock()
    scn = _scn_stub()
    async def fake_get(db_, sid): return scn
    monkeypatch.setattr(scenario_service.ScenarioService, "get_by_id", fake_get)
    async def fake_batch(db_, sid, steps):
        raise ValueError("场景不在录制中")
    monkeypatch.setattr(scenario_service.ScenarioService, "add_steps_batch", fake_batch)
    body = {"steps": [{"user": "A", "action_type": "click", "action_params": {}}]}
    with pytest.raises(HTTPException) as exc_info:
        await scenario_api.add_steps_batch("sid1", body, db=db)
    assert exc_info.value.status_code == 409

    async def fake_batch_missing(db_, sid, steps):
        raise ValueError("场景不存在")
    monkeypatch.setattr(scenario_service.ScenarioService, "add_steps_batch", fake_batch_missing)
    with pytest.raises(HTTPException) as exc_info:
        await scenario_api.add_steps_batch("sid1", body, db=db)
    assert exc_info.value.status_code == 404
