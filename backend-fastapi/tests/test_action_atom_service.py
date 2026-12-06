# tests/test_action_atom_service.py
"""原子方法服务：导入 upsert 语义 / 列表分组 / 排序交换 / 软删。"""
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.scenario.atom_service import AtomActionService
from core.scenario.model import ScenarioActionAtom

YAML_TEXT = """
groups:
  - {key: click, label: 点击}
  - {key: verify, label: 验证}
  - {key: system, label: 应用 / 系统}
actions:
  - {code: ocr_click, name: 点击OCR文字, category: click}
  - {code: ocr_assert, category: verify, verify: true}
  - {code: wait, name: 等待, category: system}
"""


def _db():
    db = AsyncMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    return db


def _row(code, category="click", category_label="点击", group_order=1, sort=1, enabled=True):
    return ScenarioActionAtom(code=code, name=code, category=category,
                              category_label=category_label, group_order=group_order,
                              sort=sort, enabled=enabled)


async def _max_none_execute(stmt, *a, **kw):
    """execute 桩：_next_sort 的 max 查询返回 None（result.scalar()）。"""
    return type("R", (), {"scalar": staticmethod(lambda: None)})()


async def test_import_inserts_new_rows(monkeypatch):
    db = _db()
    async def fake_all(db_, code): return None
    monkeypatch.setattr(AtomActionService, "_get_by_code", fake_all)
    db.execute = _max_none_execute
    result = await AtomActionService.import_yaml(db, YAML_TEXT)
    assert result == {"groups": 3, "added": 3, "updated": 0}
    assert db.add.call_count == 3
    added = [c[0][0] for c in db.add.call_args_list]
    wait_row = next(r for r in added if r.code == "wait")
    assert wait_row.category == "system" and wait_row.category_label == "应用 / 系统"
    assert wait_row.group_order == 3
    assert wait_row.source == "import" and wait_row.enabled is True
    assert wait_row.sort == 1  # 组内 max(None→0)+1


async def test_import_updates_existing_preserves_sort_enabled(monkeypatch):
    db = _db()
    existing = _row("ocr_click", sort=7, enabled=False)
    async def fake_all(db_, code):
        return existing if code == "ocr_click" else None
    monkeypatch.setattr(AtomActionService, "_get_by_code", fake_all)
    db.execute = _max_none_execute
    result = await AtomActionService.import_yaml(db, YAML_TEXT)
    assert result == {"groups": 3, "added": 2, "updated": 1}
    assert existing.sort == 7 and existing.enabled is False  # 人工值保留
    assert existing.name == "点击OCR文字"  # 导入更新 name
    assert existing.group_order == 1 and existing.category_label == "点击"


async def test_import_invalid_yaml_raises_and_no_commit():
    db = _db()
    with pytest.raises(ValueError):
        await AtomActionService.import_yaml(db, "actions: [bad")
    assert db.commit.await_count == 0


async def test_list_grouped_orders_and_shapes():
    rows = [
        _row("wait", category="system", category_label="应用 / 系统", group_order=5, sort=1),
        _row("ocr_click", sort=2),
        _row("image_click", sort=1),
    ]
    async def fake_execute(stmt, *a, **kw):
        return type("R", (), {"scalars": staticmethod(lambda: iter(rows))})()
    db = _db(); db.execute = fake_execute
    groups = await AtomActionService.list_grouped(db)
    assert [g["key"] for g in groups] == ["click", "system"]  # group_order 升序
    click = groups[0]
    assert click["label"] == "点击"
    assert [a["code"] for a in click["actions"]] == ["image_click", "ocr_click"]  # sort 升序
    assert click["actions"][0]["name"] == "image_click"


async def test_move_swaps_sort_with_neighbor(monkeypatch):
    a = _row("image_click", sort=1); b = _row("ocr_click", sort=2)
    async def fake_get(db_, code): return a if code == "ocr_click" else None
    monkeypatch.setattr(AtomActionService, "_get_by_code", fake_get)
    async def fake_neighbor(db_, row, dir_): return b
    monkeypatch.setattr(AtomActionService, "_neighbor", fake_neighbor)
    db = _db()
    ok = await AtomActionService.move_atom(db, "ocr_click", 1)
    assert ok is True
    assert a.sort == 2 and b.sort == 1  # 交换


async def test_delete_soft(monkeypatch):
    row = _row("paste")
    async def fake_get(db_, code): return row
    monkeypatch.setattr(AtomActionService, "_get_by_code", fake_get)
    async def fake_base_delete(cls, db_, rid): return True
    monkeypatch.setattr(AtomActionService, "delete", classmethod(fake_base_delete))
    db = _db()
    assert await AtomActionService.delete_atom(db, "paste") is True


async def test_load_type_names_includes_disabled():
    rows = [_row("ocr_click"), _row("paste", enabled=False)]
    async def fake_execute(stmt, *a, **kw):
        return type("R", (), {"scalars": staticmethod(lambda: iter(rows))})()
    db = _db(); db.execute = fake_execute
    names = await AtomActionService.load_type_names(db)
    assert names == {"ocr_click": "ocr_click", "paste": "paste"}
