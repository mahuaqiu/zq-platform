# tests/test_scenario_service.py
"""ScenarioService 状态机与步骤管理单测。"""
from unittest.mock import AsyncMock, MagicMock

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


def _old_step(sid: str, step_id: str, seq: int, **kw) -> ScenarioStep:
    return ScenarioStep(
        id=step_id, scenario_id=sid, seq=seq, user=kw.get("user", "A"),
        source=kw.get("source", "recorded"), action_type=kw.get("action_type", "ocr_click"),
        action_params=kw.get("action_params", {}), screenshot_id=kw.get("screenshot_id"),
        extra_shots=kw.get("extra_shots"), enabled=kw.get("enabled", True), note=kw.get("note"),
    )


async def test_save_inserts_steps_without_id(monkeypatch):
    """编辑器保存（无 id 步骤）：全新插入、旧步骤清空、status→saved。"""
    db = _db()
    scn = ScenarioScenario(name="s", namespace="Gamma", users_config=[{"user": "A", "tag": "web"}], status="draft")
    async def fake_get(db_, sid): return scn
    async def fake_steps(db_, sid): return []
    monkeypatch.setattr(scenario_service.ScenarioService, "get_by_id", fake_get)
    monkeypatch.setattr(scenario_service.ScenarioService, "get_steps", fake_steps)
    saved = await scenario_service.ScenarioService.save(
        db, "sid",
        ScenarioSaveRequest(steps=[
            StepIn(user="A", action_type="ocr_click", action_params={"target": "快速会议"}),
            StepIn(user="B", action_type="cmd_exec", action_params={"value": "x"}, source="manual", enabled=False),
        ]),
    )
    assert saved.status == "saved"
    assert db.add.call_count == 2
    db.delete.assert_not_awaited()


async def test_save_keeps_screenshot_by_step_id(monkeypatch):
    """编辑器保存（id 命中）：就地 UPDATE 保留 screenshot_id/extra_shots，seq 按传入顺序重排。"""
    db = _db()
    scn = ScenarioScenario(name="s", namespace="Gamma", users_config=[{"user": "A", "tag": "web"}], status="draft")
    st1 = _old_step("sid", "st1", 0, screenshot_id="shot1", extra_shots=[{"user": "B", "shot_id": "shot2"}])
    st2 = _old_step("sid", "st2", 1, user="B", action_type="cmd_exec", action_params={"value": "x"})
    async def fake_get(db_, sid): return scn
    async def fake_steps(db_, sid): return [st1, st2]
    monkeypatch.setattr(scenario_service.ScenarioService, "get_by_id", fake_get)
    monkeypatch.setattr(scenario_service.ScenarioService, "get_steps", fake_steps)
    saved = await scenario_service.ScenarioService.save(
        db, "sid",
        ScenarioSaveRequest(steps=[
            StepIn(id="st2", user="B", action_type="cmd_exec", action_params={"value": "y"}),
            StepIn(id="st1", user="A", action_type="ocr_click", action_params={"target": "新目标"}, note="改备注"),
        ]),
    )
    assert saved.status == "saved"
    # 就地更新：不新增、不删除
    db.add.assert_not_called()
    db.delete.assert_not_awaited()
    # 顺序重排 + 字段更新
    assert st2.seq == 0 and st2.action_params == {"value": "y"}
    assert st1.seq == 1 and st1.action_params == {"target": "新目标"} and st1.note == "改备注"
    # 截图保留
    assert st1.screenshot_id == "shot1"
    assert st1.extra_shots == [{"user": "B", "shot_id": "shot2"}]
    assert st2.screenshot_id is None


async def test_save_deletes_removed_and_inserts_new(monkeypatch):
    """编辑器保存：id 未出现在传入列表的旧步骤删除；无 id/未命中 id 的新步骤插入且不带截图。"""
    db = _db()
    scn = ScenarioScenario(name="s", namespace="Gamma", users_config=[{"user": "A", "tag": "web"}], status="draft")
    st1 = _old_step("sid", "st1", 0, screenshot_id="shot1")
    st2 = _old_step("sid", "st2", 1, screenshot_id="shot2")
    st3 = _old_step("sid", "st3", 2)
    async def fake_get(db_, sid): return scn
    async def fake_steps(db_, sid): return [st1, st2, st3]
    monkeypatch.setattr(scenario_service.ScenarioService, "get_by_id", fake_get)
    monkeypatch.setattr(scenario_service.ScenarioService, "get_steps", fake_steps)
    saved = await scenario_service.ScenarioService.save(
        db, "sid",
        ScenarioSaveRequest(steps=[
            StepIn(id="st1", user="A", action_type="ocr_click", action_params={"target": "t"}),
            StepIn(user="A", action_type="wait", action_params={"time": 2}),
            StepIn(id="ghost", user="B", action_type="paste", action_params={"value": "v"}),
        ]),
    )
    assert saved.status == "saved"
    # st2/st3 不在传入列表 → 删除
    deleted = [c[0][0].id for c in db.delete.await_args_list]
    assert deleted == ["st2", "st3"]
    # st1 保留截图；2 条新步骤（无 id + 未命中 id）全新插入
    assert st1.screenshot_id == "shot1" and st1.seq == 0
    assert db.add.call_count == 2
    added = [c[0][0] for c in db.add.call_args_list]
    assert all(s.screenshot_id is None and s.extra_shots is None for s in added)
    assert [s.seq for s in added] == [1, 2]


async def test_add_steps_batch_sequential_seq(monkeypatch):
    db = _db()
    # add_steps_batch 行锁内读场景并复核录制状态，execute 需返回场景桩
    scn = ScenarioScenario(id="sid", name="s", namespace="Gamma", status="draft",
                           recording_session_id="rs1")
    async def fake_execute(stmt, *a, **kw):
        scalars = type("S", (), {"first": staticmethod(lambda: scn)})()
        return type("R", (), {"scalars": staticmethod(lambda: scalars)})()
    db.execute = fake_execute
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


async def test_abandon_removes_screenshot_dir(monkeypatch, tmp_path):
    """abandon：软删记录后删除磁盘截图目录 SCENARIO_SCREENSHOT_PATH/{scenario_id}/。"""
    db = _db()
    scn = ScenarioScenario(id="sid", name="s", namespace="G", users_config=[], status="draft")
    async def fake_get(db_, sid): return scn
    async def fake_del_steps(db_, sid): pass
    async def fake_del_shots(db_, sid): pass
    async def fake_delete(db_, rid, **kw): return True
    monkeypatch.setattr(scenario_service.ScenarioService, "get_by_id", fake_get)
    monkeypatch.setattr(scenario_service.ScenarioService, "_delete_steps", fake_del_steps)
    monkeypatch.setattr("core.scenario.shot_store.delete_by_scenario", fake_del_shots)
    monkeypatch.setattr(scenario_service.ScenarioService, "delete", fake_delete)
    shot_dir = tmp_path / "sid"
    shot_dir.mkdir()
    (shot_dir / "step_A_1.jpg").write_bytes(b"\xff\xd8\xff\xe0jpeg")
    monkeypatch.setattr(scenario_service.settings, "SCENARIO_SCREENSHOT_PATH", str(tmp_path))

    ok = await scenario_service.ScenarioService.abandon(db, "sid")

    assert ok is True
    assert not shot_dir.exists()
    # 目录不存在时同样安全（rmtree ignore_errors）
    ok2 = await scenario_service.ScenarioService.abandon(db, "sid")
    assert ok2 is True


async def test_save_never_removes_screenshot_dir(monkeypatch, tmp_path):
    """PUT 保存绝不删截图目录：编辑保存会换截图文件名，但目录必须保留。"""
    db = _db()
    scn = ScenarioScenario(id="sid", name="s", namespace="G", users_config=[], status="draft")
    async def fake_get(db_, sid): return scn
    async def fake_steps(db_, sid): return []
    monkeypatch.setattr(scenario_service.ScenarioService, "get_by_id", fake_get)
    monkeypatch.setattr(scenario_service.ScenarioService, "get_steps", fake_steps)
    shot_dir = tmp_path / "sid"
    shot_dir.mkdir()
    (shot_dir / "step_A_1.jpg").write_bytes(b"\xff\xd8\xff\xe0jpeg")
    monkeypatch.setattr(scenario_service.settings, "SCENARIO_SCREENSHOT_PATH", str(tmp_path))

    await scenario_service.ScenarioService.save(
        db, "sid",
        ScenarioSaveRequest(steps=[StepIn(user="A", action_type="ocr_click", action_params={})]),
    )

    assert shot_dir.exists()
    assert (shot_dir / "step_A_1.jpg").exists()


# ---- 列表筛选与创建人解析（对齐设计稿：名称/描述+创建人+标签筛选、最近更新排序、creator_name） ----

class _FakeRow:
    """模拟 ScenarioScenario ORM 行（只含 list_scenarios 用到的字段）。"""

    def __init__(self, rid: str, creator_id: str | None = "u1"):
        self.id = rid
        self.name = f"场景{rid}"
        self.description = None
        self.namespace = "Gamma"
        self.users_config = [{"user": "A", "tag": "web"}]
        self.status = "saved"
        self.sys_create_datetime = "2026-11-15 10:00:00"
        self.sys_update_datetime = "2026-11-15 11:00:00"
        self.sys_creator_id = creator_id
        self.is_deleted = False


async def test_list_scenarios_attaches_creator_name():
    db = _db()
    count_result = MagicMock()
    count_result.scalar.return_value = 2
    rows_result = MagicMock()
    rows_result.scalars.return_value = [_FakeRow("s1"), _FakeRow("s2", creator_id="u2")]
    from types import SimpleNamespace
    users_result = [SimpleNamespace(id="u1", display_name="张三"),
                    SimpleNamespace(id="u2", display_name="lisi")]
    db.execute = AsyncMock(side_effect=[count_result, rows_result, users_result])
    items, total = await scenario_service.ScenarioService.list_scenarios(db, 1, 20)
    assert total == 2
    assert items[0]["creator_name"] == "张三"
    assert items[1]["creator_name"] == "lisi"
    assert items[0]["sys_update_datetime"] == "2026-11-15 11:00:00"


async def test_list_scenarios_creator_filter_no_match(monkeypatch):
    """creator 筛选无匹配用户时应附加空 in_ 过滤（返回 0 条，不报错）。"""
    db = _db()
    user_ids_result = MagicMock()
    user_ids_result.scalars.return_value = []  # 无匹配用户
    count_result = MagicMock()
    count_result.scalar.return_value = 0
    rows_result = MagicMock()
    rows_result.scalars.return_value = []  # 场景行也必然为空
    db.execute = AsyncMock(side_effect=[user_ids_result, count_result, rows_result])
    items, total = await scenario_service.ScenarioService.list_scenarios(db, 1, 20, creator="不存在")
    assert total == 0
    assert items == []
