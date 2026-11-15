# 原子方法动态化 + 编辑器拖拽交互 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 原子方法清单不写死——AW YAML 导入（唯一写入口，不做新建）+ 管理页；编辑器右侧原子面板拖到卡片改类型；插入 AW 弹窗重做（拖放选定 + params 驱动表单）；导出 md 类型名随库更新。

**Architecture:** 平台新增 `scenario_action_atom` 表（含 params_schema），YAML 由 `atom_yaml.py` 解析校验后 `AtomActionService.import_yaml` 单事务 upsert；前端 `useAtomActions` 组合式缓存 + `AtomPalette` 卡片式拖拽面板（编辑器/弹窗共用）；导出类型名查表回退内置。

**Tech Stack:** FastAPI + SQLAlchemy(async) + Alembic + PyYAML（后端）；Vue3 + Element Plus + 原生 HTML5 DnD（前端）。

**设计文档:** `docs/superpowers/specs/2026-11-15-atom-actions-and-editor-dnd-design.md`（契约与决策）；YAML 样例 `docs/aw-actions.yaml`；原型 `docs/mockups/atom-actions-ui.html`。

## Global Constraints

- 写路径只有 YAML 导入：**不做新建端点/新建按钮**（用户拍板）。
- 导入 upsert 语义：新 code 插入；已有 code 更新 name/category/category_label/group_order/verify/description/params_schema；**保留 sort/enabled**；YAML 缺失项不动；单事务。
- `code` 与 worker action_type 对齐；`screenshot/note/verify(容器)` 平台内置不进表；`drag` 是 swipe 别名不单列。
- PyYAML 6.x 已在 venv（勿新增依赖）。
- 前端类型选择只保留拖拽一套交互：删除 TypeGroupMenu 用法；StepDrawer 类型改只读。
- 迁移链：`down_revision = "20261115_scnseq"`（勿动其它分支）。
- 后端测试命令：`cd backend-fastapi && ./.venv/Scripts/python.exe -m pytest tests/test_action_atom_*.py tests/test_scenario_exporter.py -q`；前端校验：`cd web && pnpm --filter web-ele typecheck`。

---

### Task 1: 模型 + 迁移（表 + 18 类型种子）

**Files:**
- Modify: `backend-fastapi/core/scenario/model.py`
- Create: `backend-fastapi/alembic/versions/20261115_scnatom.py`

**Interfaces:**
- Produces: 表 `scenario_action_atom`（列见下）；模型类 `ScenarioActionAtom`（Task 2/3 使用字段：code/name/category/category_label/group_order/sort/verify/description/params_schema/enabled/source）。

- [ ] **Step 1: 模型追加 ScenarioActionAtom**

在 `core/scenario/model.py` 末尾追加：

```python
class ScenarioActionAtom(BaseModel):
    """原子方法（AW）清单：YAML 导入为唯一批量写入口。

    category 对应导入 YAML 的 groups[].key；category_label/group_order 冗余组定义，
    展示顺序 = group_order → 组内 sort。verify=true 的方法拖到卡片上转 verify 步骤。
    """
    __tablename__ = "scenario_action_atom"

    code = Column(String(50), nullable=False, comment="与 worker action_type 对齐")
    name = Column(String(50), nullable=False, comment="中文名")
    category = Column(String(30), nullable=False, comment="分组 key")
    category_label = Column(String(30), nullable=False, default="", comment="分组显示名(导入冗余)")
    group_order = Column(Integer, nullable=False, default=99, comment="分组展示顺序")
    verify = Column(Boolean, nullable=False, default=False, comment="验证类(拖到卡片转 verify)")
    description = Column(Text, nullable=True, comment="一句话描述")
    params_schema = Column(JSON, nullable=True, comment="参数定义 [{key,label,type,required,options}]")
    enabled = Column(Boolean, nullable=False, default=True, comment="启用(面板/弹窗过滤)")
    source = Column(String(10), nullable=False, default="import", comment="import|manual")

    __table_args__ = (
        Index("ux_action_atom_code", "code", unique=True),
        Index("ix_action_atom_cat", "category", "sort"),
    )
```

- [ ] **Step 2: 迁移文件**

创建 `backend-fastapi/alembic/versions/20261115_scnatom.py`（down_revision="20261115_scnseq"；create_table 列与模型一致 + BaseModel 列 sort/is_deleted/sys_create_datetime/sys_update_datetime/sys_creator_id/sys_modifier_id，照抄 `20261115_scenario_replay.py` 的列写法；唯一索引 `ux_action_atom_code`；再用 `op.bulk_insert` 写入种子行）。

种子（18 行，params 与 `docs/aw-actions.yaml` 同源，此处为紧凑表示，`params` 为 params_schema 的 JSON 值）：

```python
SEED = [
    # code, name, category, cat_label, gorder, sort, verify, desc, params
    ("ocr_click", "点击OCR文字", "click", "点击", 1, 1, False, "OCR 识别并点击命中的文字",
     [{"key":"target","label":"目标文字","type":"string","required":True},{"key":"match_mode","label":"匹配模式","type":"enum","options":["exact","contains","regex"]},{"key":"timeout","label":"超时(ms)","type":"int"}]),
    ("image_click", "点击图片", "click", "点击", 1, 2, False, "图像模板匹配并点击",
     [{"key":"tpl","label":"模板图片","type":"string","required":True},{"key":"threshold","label":"匹配阈值(0-1)","type":"number"}]),
    ("click", "点击坐标", "click", "点击", 1, 3, False, "按坐标点击",
     [{"key":"x","label":"X 坐标","type":"int","required":True},{"key":"y","label":"Y 坐标","type":"int","required":True}]),
    ("ocr_input", "OCR输入", "input", "输入", 2, 1, False, "OCR 定位标签后输入内容",
     [{"key":"target","label":"定位文字标签","type":"string","required":True},{"key":"value","label":"输入内容","type":"string","required":True}]),
    ("input", "坐标输入", "input", "输入", 2, 2, False, "先点击指定坐标再输入文本",
     [{"key":"value","label":"输入内容","type":"string","required":True}]),
    ("paste", "粘贴文本", "input", "输入", 2, 3, False, "剪贴板 Ctrl+V 粘贴",
     [{"key":"value","label":"粘贴内容","type":"string","required":True}]),
    ("swipe", "滑动", "gesture", "手势 / 按键", 3, 1, False, "从起点滑动到终点",
     [{"key":"from_x","label":"起点 X","type":"int","required":True},{"key":"from_y","label":"起点 Y","type":"int","required":True},{"key":"to_x","label":"终点 X","type":"int","required":True},{"key":"to_y","label":"终点 Y","type":"int","required":True}]),
    ("scroll", "滚轮滚动", "gesture", "手势 / 按键", 3, 2, False, "滚轮滚动，正下负上",
     [{"key":"x","label":"滚动位置 X","type":"int","required":True},{"key":"y","label":"滚动位置 Y","type":"int","required":True},{"key":"value","label":"齿格数(正下负上，默认3)","type":"int"}]),
    ("press", "按键", "gesture", "手势 / 按键", 3, 3, False, "按键操作（Enter/Escape…）",
     [{"key":"value","label":"键名","type":"string","required":True}]),
    ("ocr_wait", "等待文字出现", "verify", "验证", 4, 1, True, "等待目标文字出现",
     [{"key":"target","label":"目标文字","type":"string","required":True},{"key":"timeout","label":"超时(ms，默认5000)","type":"int"}]),
    ("ocr_assert", "断言文字", "verify", "验证", 4, 2, True, "断言文字存在/不存在",
     [{"key":"target","label":"目标文字","type":"string","required":True},{"key":"negate","label":"断言不存在","type":"bool"}]),
    ("image_assert", "断言图片", "verify", "验证", 4, 3, True, "断言模板图像存在/不存在",
     [{"key":"tpl","label":"模板图片","type":"string","required":True}]),
    ("ocr_exist", "文字存在检查", "verify", "验证", 4, 4, True, "检查文字是否存在",
     [{"key":"target","label":"目标文字","type":"string","required":True}]),
    ("start_app", "拉起APP", "system", "应用 / 系统", 5, 1, False, "启动应用",
     [{"key":"value","label":"应用标识","type":"string","required":True}]),
    ("stop_app", "停止APP", "system", "应用 / 系统", 5, 2, False, "关闭应用",
     [{"key":"value","label":"应用标识","type":"string","required":True}]),
    ("cmd_exec", "命令行", "system", "应用 / 系统", 5, 3, False, "宿主机执行命令（@tools/ 占位符保留）",
     [{"key":"value","label":"命令","type":"string","required":True},{"key":"background","label":"后台执行","type":"bool"}]),
    ("navigate", "打开网页", "system", "应用 / 系统", 5, 4, False, "导航到 URL（Web 专用）",
     [{"key":"value","label":"URL","type":"string","required":True}]),
    ("wait", "等待", "system", "应用 / 系统", 5, 5, False, "固定等待",
     [{"key":"value","label":"等待时长(ms)","type":"int","required":True}]),
]
```

种子写入用迁移内轻量表定义 + `op.bulk_insert`（`source="import"`，enabled=True）。

- [ ] **Step 3: 验证迁移可加载**

Run: `cd backend-fastapi && ./.venv/Scripts/python.exe -c "from alembic.config import Config; from alembic.script import ScriptDirectory; sd=ScriptDirectory.from_config(Config('alembic.ini')); print([s.revision for s in sd.walk_revisions()][:3])"`
Expected: 列表含 `20261115_scnatom`（链头）。

- [ ] **Step 4: Commit** `feat(scenario): 原子方法表+迁移(表/唯一索引/18类型种子)`

---

### Task 2: YAML 解析校验模块（TDD）

**Files:**
- Create: `backend-fastapi/core/scenario/atom_yaml.py`
- Test: `backend-fastapi/tests/test_action_atom_yaml.py`

**Interfaces:**
- Produces: `parse_aw_yaml(text: str) -> dict`，返回 `{"groups": [{"key": str, "label": str}], "actions": [{"code","name","category","verify","description","params"}]}`；`params` 归一化为 `{"key","label","type","required","options"}`（type ∈ string|int|number|bool|enum，options 仅 enum 有）。校验失败抛 `ValueError`（多条错误以 "；" 连接，消息含 code）。

- [ ] **Step 1: 写失败测试** `tests/test_action_atom_yaml.py`

```python
# tests/test_action_atom_yaml.py
"""AW YAML 解析校验：合法解析 / code 重复 / 分组未定义 / 缺 actions / params 归一化。"""
import pytest

from core.scenario.atom_yaml import parse_aw_yaml

VALID = """
version: 1
groups:
  - {key: click, label: 点击}
  - {key: verify, label: 验证}
actions:
  - code: ocr_click
    name: 点击OCR文字
    category: click
    params:
      - {key: target, label: 目标文字, type: string, required: true}
      - {key: match_mode, label: 匹配模式, type: enum, options: [exact, contains]}
  - code: ocr_assert
    category: verify
    verify: true
"""


def test_parse_valid_defaults():
    d = parse_aw_yaml(VALID)
    assert [g["key"] for g in d["groups"]] == ["click", "verify"]
    a0, a1 = d["actions"]
    assert a0["name"] == "点击OCR文字"
    assert a0["verify"] is False and a0["description"] is None
    assert a0["params"][0] == {"key": "target", "label": "目标文字", "type": "string", "required": True, "options": None}
    assert a0["params"][1]["options"] == ["exact", "contains"]
    # name 缺省用 code；verify 缺省 False
    assert a1["name"] == "ocr_assert" and a1["verify"] is True and a1["params"] == []


def test_parse_duplicate_code_rejected():
    bad = VALID + "  - code: ocr_click\n    category: click\n"
    with pytest.raises(ValueError, match="ocr_click"):
        parse_aw_yaml(bad)


def test_parse_category_not_in_groups_rejected():
    bad = VALID.replace("category: verify", "category: nope")
    with pytest.raises(ValueError, match="nope"):
        parse_aw_yaml(bad)


def test_parse_missing_actions_rejected():
    with pytest.raises(ValueError, match="actions"):
        parse_aw_yaml("version: 1\ngroups:\n  - {key: click, label: 点击}\n")


def test_parse_bad_yaml_rejected():
    with pytest.raises(ValueError, match="YAML"):
        parse_aw_yaml("groups: [unclosed")


def test_parse_bad_param_type_rejected():
    bad = VALID.replace("type: string", "type: text")
    with pytest.raises(ValueError, match="target"):
        parse_aw_yaml(bad)
```

- [ ] **Step 2: 跑测试确认失败** — `pytest tests/test_action_atom_yaml.py -q`，Expected: FAIL（ModuleNotFoundError: atom_yaml）。

- [ ] **Step 3: 实现** `core/scenario/atom_yaml.py`

```python
# core/scenario/atom_yaml.py
"""AW YAML 解析与校验（原子方法导入的唯一入口格式）。"""
import yaml

PARAM_TYPES = {"string", "int", "number", "bool", "enum"}


def parse_aw_yaml(text: str) -> dict:
    """解析并校验 AW YAML；失败抛 ValueError（消息含 code/原因）。"""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"YAML 语法错误: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("YAML 顶层必须是映射")
    actions = data.get("actions")
    if not isinstance(actions, list) or not actions:
        raise ValueError("缺少 actions 列表或为空")

    errors: list[str] = []
    groups = []
    for g in (data.get("groups") or []):
        if isinstance(g, dict) and g.get("key"):
            groups.append({"key": str(g["key"]), "label": str(g.get("label") or g["key"])})
    gkeys = {g["key"] for g in groups}

    parsed = []
    seen: set[str] = set()
    for raw in actions:
        if not isinstance(raw, dict) or not raw.get("code"):
            errors.append("actions 存在缺 code 的项")
            continue
        code = str(raw["code"])
        ctx = f"[{code}]"
        if code in seen:
            errors.append(f"{ctx} code 重复")
            continue
        seen.add(code)
        category = str(raw.get("category") or "")
        if category not in gkeys:
            errors.append(f"{ctx} category '{category}' 未在 groups 中定义")
        params = []
        for p in (raw.get("params") or []):
            if not isinstance(p, dict) or not p.get("key"):
                errors.append(f"{ctx} params 存在缺 key 的项")
                continue
            ptype = str(p.get("type") or "string")
            if ptype not in PARAM_TYPES:
                errors.append(f"{ctx} 参数 {p['key']} type '{ptype}' 不合法(可选: {sorted(PARAM_TYPES)})")
                continue
            params.append({
                "key": str(p["key"]), "label": str(p.get("label") or p["key"]),
                "type": ptype, "required": bool(p.get("required")),
                "options": [str(o) for o in p.get("options")] if ptype == "enum" else None,
            })
        parsed.append({
            "code": code,
            "name": str(raw.get("name") or code),
            "category": category,
            "verify": bool(raw.get("verify")),
            "description": str(raw["description"]) if raw.get("description") else None,
            "params": params,
        })
    if errors:
        raise ValueError("；".join(errors))
    return {"groups": groups, "actions": parsed}
```

- [ ] **Step 4: 跑测试确认通过** — Expected: 6 passed。
- [ ] **Step 5: Commit** `feat(scenario): AW YAML 解析校验模块`

---

### Task 3: 服务层 AtomActionService（TDD）

**Files:**
- Create: `backend-fastapi/core/scenario/atom_service.py`
- Test: `backend-fastapi/tests/test_action_atom_service.py`

**Interfaces:**
- Consumes: Task 1 `ScenarioActionAtom`、Task 2 `parse_aw_yaml`。
- Produces（Task 4 端点与 Task 5 前端消费）:
  - `AtomActionService.list_grouped(db) -> list[dict]`：`[{"key","label","actions":[{code,name,verify,description,params_schema,enabled,source,sort}]}]`（组序 group_order，组内 sort；含禁用项——管理页要展示，前端面板/弹窗自行过滤 enabled）
  - `AtomActionService.import_yaml(db, yaml_text) -> {"groups": int, "added": int, "updated": int}`
  - `AtomActionService.load_type_names(db) -> dict[str, str]`（code→name，含禁用）
  - `AtomActionService.update_atom(db, code, *, name=None, enabled=None, description=None) -> row`
  - `AtomActionService.move_atom(db, code, dir: int) -> bool`（同组相邻 sort 交换）
  - `AtomActionService.delete_atom(db, code) -> bool`（软删）

- [ ] **Step 1: 写失败测试**（mock 风格照 `tests/test_scenario_service.py` 的 `_db()`）

```python
# tests/test_action_atom_service.py
"""原子方法服务：导入 upsert 语义 / 列表分组 / 排序交换 / 软删。"""
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.scenario import atom_service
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


async def test_import_inserts_new_rows(monkeypatch):
    db = _db()
    async def fake_all(db_, code): return None
    monkeypatch.setattr(AtomActionService, "_get_by_code", fake_all)
    # execute 用于 max(sort) 查询：返回桩
    async def fake_execute(stmt, *a, **kw):
        scalars = type("S", (), {"scalar": staticmethod(lambda: None)})()
        return type("R", (), {"scalars": staticmethod(lambda: scalars)})()
    db.execute = fake_execute
    result = await AtomActionService.import_yaml(db, YAML_TEXT)
    assert result == {"groups": 3, "added": 3, "updated": 0}
    assert db.add.call_count == 3
    added = [c[0][0] for c in db.add.call_args_list]
    wait_row = next(r for r in added if r.code == "wait")
    assert wait_row.category == "system" and wait_row.category_label == "应用 / 系统"
    assert wait_row.group_order == 3
    assert wait_row.source == "import" and wait_row.enabled is True


async def test_import_updates_existing_preserves_sort_enabled(monkeypatch):
    db = _db()
    existing = _row("ocr_click", sort=7, enabled=False)
    async def fake_all(db_, code):
        return existing if code == "ocr_click" else None
    monkeypatch.setattr(AtomActionService, "_get_by_code", fake_all)
    async def fake_execute(stmt, *a, **kw):
        scalars = type("S", (), {"scalar": staticmethod(lambda: None)})()
        return type("R", (), {"scalars": staticmethod(lambda: scalars)})()
    db.execute = fake_execute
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


async def test_list_grouped_orders_and_shapes(monkeypatch):
    rows = [
        _row("wait", category="system", category_label="应用 / 系统", group_order=5, sort=1),
        _row("ocr_click", sort=2),
        _row("image_click", sort=1),
    ]
    async def fake_scalars(db_): return rows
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
```

- [ ] **Step 2: 跑测试确认失败** — Expected: FAIL（模块不存在）。

- [ ] **Step 3: 实现** `core/scenario/atom_service.py`

```python
# core/scenario/atom_service.py
"""原子方法服务：分组列表 / YAML 导入(upsert) / 轻量管理 / 导出类型名。"""
from sqlalchemy import func as sa_func
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.base_service import BaseService
from core.scenario.atom_yaml import parse_aw_yaml
from core.scenario.model import ScenarioActionAtom



class AtomActionService(BaseService):
    model = ScenarioActionAtom

    # ---------- 查询 ----------

    @classmethod
    async def _get_by_code(cls, db: AsyncSession, code: str):
        result = await db.execute(
            select(ScenarioActionAtom).where(
                ScenarioActionAtom.code == code,
                ScenarioActionAtom.is_deleted == False,  # noqa: E712
            )
        )
        return result.scalars().first()

    @classmethod
    async def _all_rows(cls, db: AsyncSession) -> list[ScenarioActionAtom]:
        result = await db.execute(
            select(ScenarioActionAtom)
            .where(ScenarioActionAtom.is_deleted == False)  # noqa: E712
            .order_by(ScenarioActionAtom.group_order, ScenarioActionAtom.sort,
                      ScenarioActionAtom.sys_create_datetime)
        )
        return list(result.scalars())

    @classmethod
    async def list_grouped(cls, db: AsyncSession) -> list[dict]:
        rows = await cls._all_rows(db)
        ordered: dict[tuple, dict] = {}
        for r in rows:
            key = (r.category, r.category_label or r.category, r.group_order)
            ordered.setdefault(key, {"key": r.category, "label": r.category_label or r.category,
                                     "order": r.group_order, "actions": []})
            ordered[key]["actions"].append({
                "code": r.code, "name": r.name, "verify": r.verify,
                "description": r.description, "params_schema": r.params_schema or [],
                "enabled": r.enabled, "source": r.source, "sort": r.sort,
            })
        groups = sorted(ordered.values(), key=lambda g: g["order"])
        for g in groups:
            g["actions"].sort(key=lambda a: a["sort"])
        return groups

    @classmethod
    async def load_type_names(cls, db: AsyncSession) -> dict[str, str]:
        rows = await cls._all_rows(db)
        return {r.code: r.name for r in rows}

    # ---------- 导入（唯一批量写入口） ----------

    @classmethod
    async def import_yaml(cls, db: AsyncSession, yaml_text: str) -> dict:
        parsed = parse_aw_yaml(yaml_text)
        gmeta = {g["key"]: (g["label"], idx + 1) for idx, g in enumerate(parsed["groups"])}
        added = updated = 0
        for a in parsed["actions"]:
            if a["category"] in gmeta:
                label, order = gmeta[a["category"]]
            else:
                label, order = "未分组", 99
            row = await cls._get_by_code(db, a["code"])
            if row is None:
                start = await cls._next_sort(db, a["category"])
                db.add(ScenarioActionAtom(
                    code=a["code"], name=a["name"], category=a["category"],
                    category_label=label, group_order=order, sort=start,
                    verify=a["verify"], description=a["description"],
                    params_schema=a["params"], enabled=True, source="import",
                ))
                added += 1
            else:
                row.name = a["name"]
                row.category = a["category"]
                row.category_label = label
                row.group_order = order
                row.verify = a["verify"]
                row.description = a["description"]
                row.params_schema = a["params"]
                updated += 1  # sort/enabled 人工值保留
        await db.commit()
        return {"groups": len(parsed["groups"]), "added": added, "updated": updated}

    @classmethod
    async def _next_sort(cls, db: AsyncSession, category: str) -> int:
        result = await db.execute(
            select(sa_func.max(ScenarioActionAtom.sort)).where(
                ScenarioActionAtom.category == category,
                ScenarioActionAtom.is_deleted == False,  # noqa: E712
            )
        )
        return (result.scalar() or 0) + 1

    # ---------- 轻量管理 ----------

    @classmethod
    async def update_atom(cls, db: AsyncSession, code: str, *, name=None, enabled=None,
                          description=None) -> ScenarioActionAtom | None:
        row = await cls._get_by_code(db, code)
        if not row:
            return None
        if name is not None:
            row.name = name
        if enabled is not None:
            row.enabled = enabled
        if description is not None:
            row.description = description
        await db.commit()
        await db.refresh(row)
        return row

    @classmethod
    async def _neighbor(cls, db: AsyncSession, row: ScenarioActionAtom, direction: int):
        result = await db.execute(
            select(ScenarioActionAtom).where(
                ScenarioActionAtom.category == row.category,
                ScenarioActionAtom.is_deleted == False,  # noqa: E712
                ScenarioActionAtom.sort > row.sort if direction > 0
                else ScenarioActionAtom.sort < row.sort,
            ).order_by(ScenarioActionAtom.sort.asc() if direction > 0
                       else ScenarioActionAtom.sort.desc()).limit(1)
        )
        return result.scalars().first()

    @classmethod
    async def move_atom(cls, db: AsyncSession, code: str, direction: int) -> bool:
        row = await cls._get_by_code(db, code)
        if not row:
            return False
        other = await cls._neighbor(db, row, direction)
        if not other:
            return False
        row.sort, other.sort = other.sort, row.sort
        await db.commit()
        return True

    @classmethod
    async def delete_atom(cls, db: AsyncSession, code: str) -> bool:
        row = await cls._get_by_code(db, code)
        if not row:
            return False
        return bool(await cls.delete(db, row.id))
```

注意实现细节：`_NO_GROUP` 分支的 label/order 取 `("未分组", 99)`（写清成显式 `label, order = ("未分组", 99) if a["category"] not in gmeta else gmeta[a["category"]]`，避免上面示意代码的三元陷阱）。

- [ ] **Step 4: 跑测试确认通过** — Expected: 6 passed。
- [ ] **Step 5: Commit** `feat(scenario): 原子方法服务(分组列表/YAML导入upsert/管理)`

---

### Task 4: API 端点 + exporter 联动（TDD）

**Files:**
- Modify: `backend-fastapi/core/scenario/api.py`（追加端点 + export 场景改传 type_names）
- Modify: `backend-fastapi/core/scenario/exporter.py`（render_markdown 接受 type_names）
- Modify: `backend-fastapi/core/scenario/schema.py`（AtomUpdateRequest / AtomMoveRequest / AtomImportRequest）
- Test: `backend-fastapi/tests/test_action_atom_api.py`、`tests/test_scenario_exporter.py`（追加 1 个用例）

**Interfaces:**
- Consumes: Task 3 服务方法。
- Produces（前端 Task 5/6 消费）:
  - `GET /api/core/scenario/action-atom` → `{"groups": [...]}`
  - `POST /api/core/scenario/action-atom/import` body `{"yaml_text": str}` → `{"groups","added","updated"}`
  - `PUT /api/core/scenario/action-atom/{code}` body `{"name"?,"enabled"?,"description"?}` → 行 dict
  - `POST /api/core/scenario/action-atom/{code}/move` body `{"dir": -1|1}` → `{"moved": bool}`
  - `DELETE /api/core/scenario/action-atom/{code}` → `{"deleted": bool}`

- [ ] **Step 1: schema 追加**（core/scenario/schema.py 末尾）

```python
class AtomImportRequest(BaseModel):
    yaml_text: str = Field(..., min_length=1, description="AW YAML 文本")


class AtomUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, max_length=50)
    enabled: Optional[bool] = None
    description: Optional[str] = None


class AtomMoveRequest(BaseModel):
    dir: int = Field(..., description="-1 上移 / 1 下移")
```

- [ ] **Step 2: 写失败测试** `tests/test_action_atom_api.py`

```python
# tests/test_action_atom_api.py
"""原子方法端点：列表/导入/更新/移动/删除 + 导出类型名联动。"""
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


async def test_delete_endpoint(monkeypatch):
    async def fake_del(db_, code): return True
    monkeypatch.setattr(AtomActionService, "delete_atom", fake_del)
    resp = await scenario_api.delete_action_atom("paste", db=AsyncMock())
    assert resp == {"deleted": True}
```

另在 `tests/test_scenario_exporter.py` 追加：

```python
def test_render_markdown_uses_imported_type_names():
    """导出类型名随原子方法库更新：自定义 type_names 覆盖内置映射，缺失回退 code。"""
    steps = [{"seq": 1, "user": "A", "source": "recorded", "action_type": "ocr_click",
              "action_params": {"target": "快速会议"}, "enabled": True, "screenshot_url": None}]
    md = render_markdown(SCN, steps, type_names={"ocr_click": "点击OCR文字(新)"})
    assert "## STEP 1 [userA·web] 点击OCR文字(新)" in md
    md2 = render_markdown(SCN, [{**steps[0], "action_type": "brand_new_aw"}],
                          type_names={"ocr_click": "点击OCR文字(新)"})
    assert "brand_new_aw" in md2  # 查不到回退 code 原文
```

- [ ] **Step 3: 跑测试确认失败**。
- [ ] **Step 4: 实现端点**（api.py 追加；exporter.render_markdown 签名 `def render_markdown(scn, steps, type_names: dict | None = None)`，函数首行 `names = {**TYPE_NAMES, **(type_names or {})}`，后续 `TYPE_NAMES.get` 改 `names.get`；`export_scenario` 端点在 render 前加 `type_names = await AtomActionService.load_type_names(db)` 并传参；api.py 顶部 `from core.scenario.atom_service import AtomActionService` + schema 导入。端点实现：

```python
@router.get("/action-atom", summary="原子方法分组列表")
async def get_action_atom(db: AsyncSession = Depends(get_db)):
    return {"groups": await AtomActionService.list_grouped(db)}


@router.post("/action-atom/import", summary="导入 AW YAML(唯一批量写入口)")
async def import_action_atom(body: AtomImportRequest, db: AsyncSession = Depends(get_db)):
    try:
        return await AtomActionService.import_yaml(db, body.yaml_text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/action-atom/{code}", summary="轻量管理(改名/启停/描述)")
async def update_action_atom(code: str, body: AtomUpdateRequest, db: AsyncSession = Depends(get_db)):
    row = await AtomActionService.update_atom(
        db, code, name=body.name, enabled=body.enabled, description=body.description)
    if not row:
        raise HTTPException(status_code=404, detail="原子方法不存在")
    return {"code": row.code, "name": row.name, "enabled": row.enabled,
            "description": row.description, "source": row.source}


@router.post("/action-atom/{code}/move", summary="上移/下移")
async def move_action_atom(code: str, body: AtomMoveRequest, db: AsyncSession = Depends(get_db)):
    if body.dir not in (-1, 1):
        raise HTTPException(status_code=400, detail="dir 只能为 -1 或 1")
    return {"moved": await AtomActionService.move_atom(db, code, body.dir)}


@router.delete("/action-atom/{code}", summary="删除原子方法(软删)")
async def delete_action_atom(code: str, db: AsyncSession = Depends(get_db)):
    return {"deleted": bool(await AtomActionService.delete_atom(db, code))}
```

- [ ] **Step 5: 跑测试确认通过** — `pytest tests/test_action_atom_api.py tests/test_scenario_exporter.py -q` Expected: 全过。
- [ ] **Step 6: Commit** `feat(scenario): 原子方法端点+导出类型名联动`

---

### Task 5: 前端 API client + useAtomActions + scenarioTypes 动态化

**Files:**
- Create: `web/apps/web-ele/src/api/core/actionAtom.ts`
- Create: `web/apps/web-ele/src/views/scenario/composables/useAtomActions.ts`
- Modify: `web/apps/web-ele/src/views/scenario/components/scenarioTypes.ts`

**Interfaces:**
- Consumes: Task 4 端点。
- Produces:
  - `useAtomActions()` → `{ state, load(force?), nameOf(code), isVerify(code), byCode(code), groups }`（groups: `Ref<AtomGroup[]>`，仅 enabled 项，供面板/弹窗；管理页用 `loadAll` 拿全量）
  - `scenarioTypes.typeLabel(code)` 改为 store 优先、内置兜底；`isVerifyType(code)` 同理；`TYPE_GROUPS` 保留导出（兜底），新增 `groupsForPanel()` 读取 store。

- [ ] **Step 1: api client** `api/core/actionAtom.ts`

```ts
// apps/web-ele/src/api/core/actionAtom.ts
export interface AtomParam {
  key: string; label: string;
  type: 'bool' | 'enum' | 'int' | 'number' | 'string';
  options?: null | string[]; required?: boolean;
}
export interface AtomAction {
  code: string; name: string; verify: boolean; description?: null | string;
  params_schema: AtomParam[]; enabled: boolean; source: string; sort: number;
}
export interface AtomGroup { key: string; label: string; actions: AtomAction[]; }

import { requestClient } from '#/api/request';

export function getActionAtomApi() {
  return requestClient.get<{ groups: AtomGroup[] }>('/api/core/scenario/action-atom');
}
export function importActionAtomApi(yamlText: string) {
  return requestClient.post<{ added: number; groups: number; updated: number }>(
    '/api/core/scenario/action-atom/import', { yaml_text: yamlText });
}
export function updateActionAtomApi(code: string, data: { description?: string; enabled?: boolean; name?: string }) {
  return requestClient.put(`/api/core/scenario/action-atom/${code}`, data);
}
export function moveActionAtomApi(code: string, dir: -1 | 1) {
  return requestClient.post(`/api/core/scenario/action-atom/${code}/move`, { dir });
}
export function deleteActionAtomApi(code: string) {
  return requestClient.delete(`/api/core/scenario/action-atom/${code}`);
}
```

- [ ] **Step 2: composable** `views/scenario/composables/useAtomActions.ts`

```ts
// views/scenario/composables/useAtomActions.ts
// 原子方法清单的组合式缓存：编辑页/插入弹窗/管理页共用一次加载。
import { computed, reactive, ref } from 'vue';

import type { AtomAction, AtomGroup } from '#/api/core/actionAtom';

import {
  deleteActionAtomApi, getActionAtomApi, importActionAtomApi,
  moveActionAtomApi, updateActionAtomApi,
} from '#/api/core/actionAtom';

/** 内置兜底（种子/导入前的显示名，与 scenarioTypes 历史映射一致） */
export const BUILTIN_TYPE_NAMES: Record<string, string> = {
  ocr_click: '点击OCR文字', image_click: '点击图片', click: '点击坐标',
  ocr_input: 'OCR输入', input: '直接输入', paste: '粘贴',
  swipe: '滑动', scroll: '滚动', press: '按键',
  ocr_wait: '等待文字出现', ocr_assert: '断言文字', image_assert: '断言图片',
  ocr_exist: '文字存在检查', start_app: '拉起APP', stop_app: '停止APP',
  cmd_exec: '命令行', navigate: '打开网页', wait: '等待',
};

const state = reactive({
  loaded: false, loading: false,
  allGroups: [] as AtomGroup[],   // 全量（含禁用）——管理页
});

async function load(force = false) {
  if (state.loading || (state.loaded && !force)) return;
  state.loading = true;
  try {
    const res = await getActionAtomApi();
    state.allGroups = res.groups;
    state.loaded = true;
  } finally {
    state.loading = false;
  }
}

const enabledGroups = computed<AtomGroup[]>(() =>
  state.allGroups.map((g) => ({
    ...g, actions: g.actions.filter((a) => a.enabled),
  })).filter((g) => g.actions.length > 0),
);

function byCode(code: string): undefined | AtomAction {
  for (const g of state.allGroups) {
    const hit = g.actions.find((a) => a.code === code);
    if (hit) return hit;
  }
  return undefined;
}
function nameOf(code: string): string {
  return byCode(code)?.name ?? BUILTIN_TYPE_NAMES[code] ?? code;
}
function isVerify(code: string): boolean {
  return byCode(code)?.verify ?? false;
}

export function useAtomActions() {
  return {
    state, load, enabledGroups, byCode, nameOf, isVerify,
    importYaml: importActionAtomApi,
    updateAtom: updateActionAtomApi,
    moveAtom: moveActionAtomApi,
    deleteAtom: deleteActionAtomApi,
  };
}
```

- [ ] **Step 3: scenarioTypes 动态化** —— `typeLabel`/`isVerifyType` 改为 store 优先（`BUILTIN_TYPE_NAMES` 迁入 useAtomActions 后，scenarioTypes 从 composable 引入；TYPE_GROUPS/VERIFY_SUBS 保留为兜底常量）：

```ts
import { useAtomActions } from '../composables/useAtomActions';

export function typeLabel(type: string): string {
  return useAtomActions().nameOf(type);
}
export function isVerifyType(type: string): boolean {
  return useAtomActions().isVerify(type);
}
```

- [ ] **Step 4: typecheck** — `cd web && pnpm --filter web-ele typecheck`，Expected: 无新增错误。
- [ ] **Step 5: Commit** `feat(scenario): 原子方法前端数据层(api/组合式缓存/动态类型名)`

---

### Task 6: AtomPalette 组件 + 管理页 + 路由/菜单种子

**Files:**
- Create: `web/apps/web-ele/src/views/scenario/components/AtomPalette.vue`
- Create: `web/apps/web-ele/src/views/scenario/atoms.vue`
- Modify: `web/apps/web-ele/src/router/routes/modules/scenario.ts`
- Modify: `backend-fastapi/scripts/init_all_menus.py`（ALL_MENUS 追加 scenario-atom）

**Interfaces:**
- Consumes: Task 5 composable。
- Produces: `<AtomPalette />`（自含搜索/分组折叠/卡片项拖拽，draggable 原生 dragstart 写 `text/plain` = code）；管理页 `/scenario/atoms`。

- [ ] **Step 1: AtomPalette.vue**（卡片项外观对齐原型：双行卡、验证类橙左边条+徽标、hover 浮起）

```vue
<!-- apps/web-ele/src/views/scenario/components/AtomPalette.vue -->
<!-- 原子AW面板：分组折叠 + 搜索 + 卡片项（原生拖拽，drop 方读 dataTransfer text/plain=code） -->
<script setup lang="ts">
import { ref } from 'vue';

import { useAtomActions } from '../composables/useAtomActions';

const { state, load, enabledGroups } = useAtomActions();
const keyword = ref('');
const collapsed = ref<Set<string>>(new Set());

function toggle(key: string) {
  const next = new Set(collapsed.value);
  next.has(key) ? next.delete(key) : next.add(key);
  collapsed.value = next;
}
function match(name: string, code: string) {
  const k = keyword.value.trim().toLowerCase();
  return !k || name.toLowerCase().includes(k) || code.toLowerCase().includes(k);
}
load();
</script>

<template>
  <div class="flex h-full min-h-0 flex-col">
    <div class="border-b border-gray-100 px-3 pb-2 pt-3">
      <div class="mb-2 flex items-center gap-2 text-[13.5px] font-semibold">
        🧩 原子AW
        <span class="rounded bg-gray-100 px-1.5 py-0.5 text-[10.5px] text-gray-400">
          {{ enabledGroups.reduce((n, g) => n + g.actions.length, 0) }}
        </span>
      </div>
      <input v-model="keyword" placeholder="搜索方法 / code…"
             class="h-7 w-full rounded-md border border-gray-200 px-2 text-[12.5px] outline-none focus:border-blue-400" />
    </div>
    <div class="min-h-0 flex-1 overflow-y-auto px-2 py-2">
      <div v-for="g in enabledGroups" :key="g.key" class="mb-1">
        <div class="flex cursor-pointer select-none items-center gap-1.5 px-1.5 py-1.5 text-[12.5px] font-semibold text-gray-600"
             @click="toggle(g.key)">
          <span class="text-[10px] text-gray-400 transition-transform"
                :class="collapsed.has(g.key) ? '-rotate-90' : ''">▼</span>
          {{ g.label }}
          <span class="text-[11px] font-normal text-gray-400">{{ g.actions.length }}</span>
        </div>
        <div v-show="!collapsed.has(g.key)">
          <div v-for="a in g.actions.filter((x) => match(x.name, x.code))" :key="a.code"
               draggable="true" :data-code="a.code" :title="a.description ?? ''"
               class="ap-item mb-1.5 cursor-grab rounded-lg border bg-white px-2.5 py-1.5 shadow-sm transition-all select-none active:cursor-grabbing"
               :class="a.verify ? 'border-l-[3px] border-l-orange-400 !bg-orange-50/60' : 'border-gray-100 hover:-translate-y-px hover:border-blue-200 hover:shadow-md'">
            <div class="flex items-center gap-1.5">
              <span class="text-[11px] text-gray-300">⠿</span>
              <span class="flex-1 truncate text-[13px] font-semibold"
                    :class="a.verify ? 'text-orange-500' : ''">{{ a.name }}</span>
              <span v-if="a.verify"
                    class="rounded-full border border-orange-200 bg-orange-50 px-1.5 py-px text-[10px] text-orange-500">验证类</span>
            </div>
            <div class="pl-[17px] font-mono text-[10.5px] text-gray-400">{{ a.code }}</div>
          </div>
        </div>
      </div>
      <div v-if="!enabledGroups.length" class="py-6 text-center text-[12.5px] text-gray-400">
        {{ state.loading ? '加载中…' : '暂无原子方法，请到「原子方法」页导入 AW YAML' }}
      </div>
    </div>
  </div>
</template>
```

- [ ] **Step 2: 管理页 atoms.vue**（工具行搜索+导入；分组折叠块；行 = code/名称/验证标/描述/来源/启用开关/↑↓/删除；导入弹窗 = 上传文件（FileReader.text）| 粘贴文本 tab → 预览文案 → 确认导入；**无新建**）。完整 SFC 按原型 `docs/mockups/atom-actions-ui.html` 视图 A 用 Element Plus 组件实现（ElCard/ElInput/ElSwitch/ElDialog/ElUpload(原生替换：input[type=file])——文件读取用 `input type=file` + `file.text()`，不走上传接口）。关键逻辑：

```ts
const { state, load, importYaml, updateAtom, moveAtom, deleteAtom } = useAtomActions();
const yamlText = ref('');
const parsePreview = ref<null | { added: number; groups: number; updated: number }>(null);
async function onFile(e: Event) {
  const f = (e.target as HTMLInputElement).files?.[0];
  if (f) yamlText.value = await f.text();
}
async function doImport() {
  try {
    parsePreview.value = await importYaml(yamlText.value);
  } finally {
    await load(true); // 全量刷新
  }
}
```

导入确认后 ElMessage.success(`导入完成：新增 ${added} · 更新 ${updated}`)；行内开关 change → `updateAtom(code, {enabled})`；↑↓ → `moveAtom(code, ±1)` 后 `load(true)`；删除 confirm → `deleteAtom` 后 `load(true)`。

- [ ] **Step 3: 路由 + 菜单种子** —— `scenario.ts` 追加：

```ts
{
  path: '/scenario/atoms',
  name: 'ScenarioAtoms',
  component: () => import('#/views/scenario/atoms.vue'),
  meta: { title: '原子方法', hideInMenu: true },
},
```

`init_all_menus.py` 的 `ALL_MENUS` 在 scenario-list 后追加（order=3）：

```python
{
    "id": "scenario-atoms",
    "name": "ScenarioAtoms",
    "title": "原子方法",
    "path": "/scenario/atoms",
    "type": "menu",
    "component": "/views/scenario/atoms",
    "parent_id": "scenario-root",
    "order": 3,
},
```

- [ ] **Step 4: typecheck** — Expected: 无新增错误。
- [ ] **Step 5: Commit** `feat(scenario): 原子方法管理页(仅YAML导入)+AtomPalette组件+菜单种子`

---

### Task 7: 编辑器接入（右侧面板 + 拖拽改类型 + 移除菜单）

**Files:**
- Modify: `web/apps/web-ele/src/views/scenario/edit.vue`
- Modify: `web/apps/web-ele/src/views/scenario/components/StepDrawer.vue`
- Delete: `web/apps/web-ele/src/views/scenario/components/TypeGroupMenu.vue`（引用移除后删文件）

**Interfaces:**
- Consumes: AtomPalette（拖拽 dragstart 写 dataTransfer）、`buildTypeChange`（既有纯函数，拖放落卡复用）。
- Produces: 卡片 droppable —— `@dragover.prevent="dragOverId = s.id"`、`@dragleave="dragOverId === s.id && (dragOverId = '')"`、`@drop="onCardDrop($event, s)"`；`onCardDrop(e: DragEvent, step)` 内 `e.dataTransfer?.getData('text/plain')` 取 code → `pushHist()` → `Object.assign(step, buildTypeChange(step, code))`。

- [ ] **Step 1: edit.vue 改造**
  1. 移除 `import TypeGroupMenu ...` 与模板中 `<TypeGroupMenu>` 块（卡片标签改只读 `<ElTag>`，class 保留 verify 橙色逻辑）。
  2. 主区改三栏 flex：时间线容器 + 右侧 `<div class="atom-panel">`（宽 280px，可折叠 ref）。面板头带「收起/展开」。
  3. 每张步骤卡绑定 dragover/dragleave/drop（`dragOverId` ref 控制高亮 class + 「松开完成归类」浮层，样式对齐原型 `.drag-over`）。
  4. `onCardDrop`：取 code → `classifiableForDrop(code)`（store `byCode(code)` 存在即合法；内置 screenshot/note 不在库中自然排除）→ pushHist → `buildTypeChange`。
- [ ] **Step 2: StepDrawer 类型只读** —— 模板 130-144 行的 `<ElSelect v-model="actionType" @change="onTypeChange">` 替换为只读展示：

```vue
<div class="mb-4">
  <div class="mb-1 text-sm text-gray-500">类型</div>
  <div class="flex items-center gap-2">
    <ElTag :type="step.action_type === 'verify' ? 'warning' : 'info'">
      {{ typeLabel(effectiveType(step)) }}
    </ElTag>
    <span class="text-xs text-gray-400">改类型请从右侧原子面板拖到卡片上</span>
  </div>
</div>
```

（脚本中 `onTypeChange`/`actionType` 相关死代码一并清理。）

- [ ] **Step 3: 删除 TypeGroupMenu.vue 文件**；grep 确认无残留引用。
- [ ] **Step 4: typecheck** — Expected: 无新增错误。
- [ ] **Step 5: Commit** `feat(scenario): 编辑器原子面板拖拽改类型(移除归类菜单)`

---

### Task 8: InsertAwModal 重做（拖放选定 + params 驱动表单）

**Files:**
- Modify: `web/apps/web-ele/src/views/scenario/components/InsertAwModal.vue`（整体重写）

**Interfaces:**
- Consumes: AtomPalette、composable `byCode`（取 params_schema）、既有 `AwInsertPayload` 形状（edit.vue `onAwInsert` 不变）。
- Produces: payload 仍为 `{user, action_type, action_params}`；验证类方法选定后插入 verify 容器步骤（action_type='verify'，params=`{sub: code, target: params.target ?? '', timeout: 5}`）。

- [ ] **Step 1: 重写 SFC** —— 布局对齐原型视图弹窗：ElDialog 宽 880px；body 左 `<AtomPalette />`（宽 300px 容器）+ 右列（落点槽 div `@dragover.prevent/@drop` + 动态表单 + 归属用户 + 备注）。核心脚本：

```ts
import { useAtomActions } from '../composables/useAtomActions';
import type { AtomAction } from '#/api/core/actionAtom';

const { byCode } = useAtomActions();
const user = ref(props.users[0]?.user ?? '');
const picked = ref<null | AtomAction>(null);
const dynParams = ref<Record<string, any>>({});
function pickFromDrop(e: DragEvent) {
  const code = e.dataTransfer?.getData('text/plain');
  const hit = code ? byCode(code) : undefined;
  if (!hit) return;
  picked.value = hit;
  dynParams.value = {};
}
const paramFields = computed(() => picked.value?.params_schema ?? []);
function buildActionParams(): Record<string, any> | null {
  const ps = paramFields.value;
  const out: Record<string, any> = {};
  for (const f of ps) {
    const v = dynParams.value[f.key];
    if (f.required && (v === undefined || v === '' || v === null)) {
      ElMessage.warning(`请填写 ${f.label}`);
      return null;
    }
    if (v !== undefined && v !== '') out[f.key] = f.type === 'int' || f.type === 'number' ? Number(v) : v;
  }
  return out;
}
function confirm() {
  if (!picked.value) { ElMessage.warning('请先拖入或单击选定一个方法'); return; }
  const params = buildActionParams();
  if (params === null) return;
  const code = picked.value.code;
  const payload = picked.value.verify
    ? { action_type: 'verify', action_params: { sub: code, target: params.target ?? '', timeout: 5 } }
    : { action_type: code, action_params: params };
  emit('insert', { user: user.value, ...payload });
}
```

表单渲染 `v-for="f in paramFields"`：string→ElInput；int/number→ElInputNumber；bool→ElSwitch（写回 dynParams[f.key]）；enum→ElSelect(options)；required 星号。无 params_schema 的 AW 显示「该 AW 无参数，直接插入」。
- [ ] **Step 2: typecheck + 构建** — `cd web && pnpm --filter web-ele typecheck && pnpm --filter web-ele build`，Expected: 通过。
- [ ] **Step 3: Commit** `feat(scenario): 插入AW弹窗重做(拖放选定+params驱动表单)`

---

### Task 9: 全量验证 + 收尾

- [ ] **Step 1: 后端全量** — `cd backend-fastapi && ./.venv/Scripts/python.exe -m pytest tests/test_action_atom_yaml.py tests/test_action_atom_service.py tests/test_action_atom_api.py tests/test_scenario_exporter.py tests/test_scenario_api.py tests/test_scenario_service.py tests/test_scenario_steps_batch.py tests/test_scenario_snapshot.py -q`，Expected: 全过。
- [ ] **Step 2: 前端校验** — `cd web && pnpm --filter web-ele typecheck`，Expected: 通过。
- [ ] **Step 3: 手动验收清单**（输出给用户）：
  1. 执行迁移后打开「场景回放 → 原子方法」：应见 5 组 18 方法（种子），卡片行带启停/↑↓/删除；
  2. 导入 `docs/aw-actions.yaml`：toast「新增 24 · 更新 18」→ 列表 7 组 42 方法，人工启停/排序未变；
  3. 编辑器右侧面板可搜索、拖 `ocr_assert` 到卡片 → 卡片转橙色验证步骤、Ctrl+Z 可撤；
  4. 插入AW 弹窗拖 `cmd_exec` 到落点槽 → 表单出「命令/后台执行」，插入末尾；
  5. 导出 zip：md 的类型名随库显示（如改中文名后导出生效）。
- [ ] **Step 4: Commit** `chore(scenario): 原子方法与编辑器拖拽收尾`
