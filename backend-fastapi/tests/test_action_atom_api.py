# tests/test_action_atom_api.py
"""原子方法端点：列表/导入/移动/删除（更新走 update_atom 同模式）。"""
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from core.scenario import api as scenario_api
from core.scenario.atom_service import AtomActionService
from core.scenario.schema import AtomImportRequest, AtomMoveRequest


async def test_get_action_atom(monkeypatch):
    groups = [{"key": "click", "label": "点击", "actions": []}]
    async def fake_list(db_): return groups
    monkeypatch.setattr(AtomActionService, "list_grouped", fake_list)
    resp = await scenario_api.get_action_atom(db=AsyncMock())
    assert resp == {"groups": groups}


async def test_import_endpoint(monkeypatch):
    async def fake_import(db_, text_): return {"groups": 7, "added": 3, "updated": 39}
    monkeypatch.setattr(AtomActionService, "import_yaml", fake_import)
    resp = await scenario_api.import_action_atom(
        body=AtomImportRequest(yaml_text="groups: []\nactions: []"), db=AsyncMock())
    assert resp == {"groups": 7, "added": 3, "updated": 39}


async def test_import_invalid_returns_400(monkeypatch):
    async def fake_import(db_, text_): raise ValueError("[ocr_click] code 重复")
    monkeypatch.setattr(AtomActionService, "import_yaml", fake_import)
    with pytest.raises(HTTPException) as ei:
        await scenario_api.import_action_atom(body=AtomImportRequest(yaml_text="x"), db=AsyncMock())
    assert ei.value.status_code == 400


async def test_move_endpoint(monkeypatch):
    async def fake_move(db_, code, direction): return True
    monkeypatch.setattr(AtomActionService, "move_atom", fake_move)
    resp = await scenario_api.move_action_atom(
        "ocr_click", body=AtomMoveRequest(dir=1), db=AsyncMock())
    assert resp == {"moved": True}


async def test_move_endpoint_rejects_bad_dir():
    with pytest.raises(HTTPException) as ei:
        await scenario_api.move_action_atom("ocr_click", body=AtomMoveRequest(dir=2), db=AsyncMock())
    assert ei.value.status_code == 400


async def test_delete_endpoint(monkeypatch):
    async def fake_del(db_, code): return True
    monkeypatch.setattr(AtomActionService, "delete_atom", fake_del)
    resp = await scenario_api.delete_action_atom("paste", db=AsyncMock())
    assert resp == {"deleted": True}
