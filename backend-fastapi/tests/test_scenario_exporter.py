# tests/test_scenario_exporter.py
"""导出器：模板渲染 + 禁用过滤 + zip 构建 + 导出契约冻结(.jpg / - 匹配: 行)。"""
import io
import zipfile
from unittest.mock import AsyncMock

from fastapi.responses import StreamingResponse

from core.scenario import api as scenario_api
from core.scenario.exporter import build_zip, render_markdown

SCN = {
    "id": "sid1", "name": "会议等候室功能", "namespace": "Gamma",
    "users_config": [{"user": "A", "tag": "web"}, {"user": "B", "tag": "windows"}],
}
STEPS = [
    {"seq": 1, "user": "A", "source": "recorded", "action_type": "ocr_click",
     "action_params": {"target": "快速会议", "match_mode": "exact", "timeout": 5000},
     "screenshot_url": "/s/1.png", "enabled": True},
    {"seq": 2, "user": "B", "source": "manual", "action_type": "cmd_exec",
     "action_params": {"value": "@tools/x.ps1"}, "screenshot_url": None,
     "enabled": False, "note": "清理环境"},
    {"seq": 3, "user": "A", "source": "recorded", "action_type": "verify",
     "action_params": {"sub": "ocr_wait", "target": "等候室", "timeout": 5},
     "screenshot_url": "/s/3.png", "enabled": True,
     "verify": [{"sub": "ocr_wait", "target": "等候室", "timeout": 5}]},
    {"seq": 4, "user": "A", "source": "recorded", "action_type": "ocr_wait",
     "action_params": {"target": "等候室", "timeout": 3000}, "screenshot_url": None,
     "enabled": True},
]


def test_render_markdown_filters_disabled_and_has_fixed_fields():
    md = render_markdown(SCN, STEPS)
    assert "# 场景：会议等候室功能" in md
    assert "userA=web, userB=windows" in md
    assert "已禁用 1 不导出" in md
    assert "## STEP 1 [userA·web] 点击OCR文字" in md
    assert "- 动作: ocr_click" in md
    assert "- 目标文字: 快速会议" in md
    # 导出契约冻结：截图引用统一 .jpg（截图为 JPEG 字节）
    assert "- 截图: screenshots/step1.jpg" in md
    assert ".png" not in md
    assert "STEP 2" not in md  # 禁用步骤不导出
    assert "- 验证点: ocr_wait「等候室」5s" in md
    # 导出契约冻结：头部固定字段含导出时间
    assert "- 导出时间: " in md


def test_render_markdown_match_mode_line_contract():
    """导出契约冻结：params 含 match_mode 时渲染 `- 匹配: {mode} · 超时 {t}ms`，
    超时内联到匹配行（不重复渲染独立超时行）；无 match_mode 时保持独立超时行。"""
    md = render_markdown(SCN, STEPS)
    assert "- 匹配: exact · 超时 5000ms" in md
    # 匹配行与独立超时行不重复
    assert "- 超时: 5000ms" not in md
    # 无 match_mode 的步骤仍渲染独立超时行
    assert "- 超时: 3000ms" in md


def test_render_markdown_match_mode_without_timeout():
    """含 match_mode 但无 timeout：仅渲染匹配模式部分。"""
    steps = [
        {"seq": 1, "user": "A", "source": "recorded", "action_type": "ocr_click",
         "action_params": {"target": "登录", "match_mode": "fuzzy"}, "screenshot_url": None,
         "enabled": True},
    ]
    md = render_markdown(SCN, steps)
    assert "- 匹配: fuzzy" in md
    assert "- 超时:" not in md


def test_render_markdown_note_type_step():
    """note 类型步骤：TYPE_NAMES 中文名「备注」+ 内容行 `- 备注: {params.text}`；
    同时携带 note 字段时只渲染 params.text 一行（合并/去重，不出现两条 `- 备注:`）。"""
    steps = [
        {"seq": 1, "user": "A", "source": "manual", "action_type": "note",
         "action_params": {"text": "此处等待审批流刷新"}, "screenshot_url": None,
         "enabled": True},
        {"seq": 2, "user": "B", "source": "manual", "action_type": "note",
         "action_params": {"text": "B 已收到通知"}, "screenshot_url": None,
         "enabled": True, "note": "重复备注字段"},
    ]
    md = render_markdown(SCN, steps)
    assert "## STEP 1 [userA·web] 备注（手动插入）" in md
    assert "- 动作: note" in md
    assert "- 备注: 此处等待审批流刷新" in md
    assert "- 备注: B 已收到通知" in md
    # note 类型 + note 字段并存：只渲染 params.text 一行
    assert "重复备注字段" not in md


def test_render_markdown_plain_step_note_field_unchanged():
    """非 note 类型步骤携带 note 字段：保持既有 `- 备注: {note}` 行为（回归）。"""
    steps = [
        {"seq": 1, "user": "A", "source": "recorded", "action_type": "click",
         "action_params": {"x": 100, "y": 200}, "screenshot_url": None,
         "enabled": True, "note": "这里网络卡顿，重试了一次"},
    ]
    md = render_markdown(SCN, steps)
    assert "- 备注: 这里网络卡顿，重试了一次" in md


def test_build_zip_contains_md_and_shots():
    """导出契约 §6：zip 内 md 成员名为 {场景名}.md（SKILL 解析约定），不再用 steps.md。"""
    data = build_zip("# t", {"screenshots/step1.jpg": b"img"}, md_name="会议等候室.md")
    zf = zipfile.ZipFile(io.BytesIO(data))
    names = zf.namelist()
    assert "会议等候室.md" in names
    assert "steps.md" not in names
    assert "screenshots/step1.jpg" in names


async def test_export_endpoint_chinese_name_latin1_safe(monkeypatch, tmp_path):
    """中文场景名导出：Content-Disposition 必须 RFC 5987 双表达且整体可 latin-1 编码。

    Starlette 发送响应时对 header 值做 latin-1 编码，中文名若直接进
    filename="..." 会 500（UnicodeEncodeError）。直接调用端点函数不触发
    该编码，因此此处对 header 值显式 encode("latin-1") 锁定回归。
    """
    from app.config import settings

    shot_dir = tmp_path / "sid1"
    shot_dir.mkdir()
    (shot_dir / "step1.jpg").write_bytes(b"\xff\xd8\xff\xe0jpeg-bytes")
    monkeypatch.setattr(settings, "SCENARIO_SCREENSHOT_PATH", str(tmp_path))

    detail = {
        "id": "sid1",
        "name": "会议等候室功能",
        "namespace": "Gamma",
        "users_config": [{"user": "A", "tag": "web"}],
        "steps": [
            {"seq": 1, "user": "A", "source": "recorded", "action_type": "ocr_click",
             "action_params": {"target": "快速会议"}, "enabled": True,
             "screenshot_url": "/scenario-shots/sid1/step1.jpg"},
        ],
    }

    async def fake_get_detail(db_, scenario_id):
        return detail

    monkeypatch.setattr(scenario_api.scenario_service.ScenarioService, "get_detail", fake_get_detail)
    # 导出联动原子方法库：db 桩给确定的空结果（load_type_names → {} 回退内置映射）
    async def fake_execute(stmt, *a, **kw):
        return type("R", (), {"scalars": staticmethod(lambda: iter(()))})()
    db_stub = AsyncMock()
    db_stub.execute = fake_execute
    resp = await scenario_api.export_scenario("sid1", db=db_stub)
    assert isinstance(resp, StreamingResponse)

    disp = resp.headers["Content-Disposition"]
    assert "filename*=UTF-8''" in disp
    # 双表达：ASCII 回退名 + percent-encoded UTF-8 名，原始中文不进入 header 值
    assert "会议等候室功能" not in disp
    assert "%E4%BC%9A" in disp  # "会" 的 UTF-8 percent 编码
    # 真正的回归锁定：header 值必须可被 Starlette latin-1 编码而不抛 UnicodeEncodeError
    disp.encode("latin-1")

    # zip 内容：截图真实读回，zip 成员统一 screenshots/step{seq}.jpg；md 成员为 {场景名}.md
    body = b"".join([chunk async for chunk in resp.body_iterator])
    zf = zipfile.ZipFile(io.BytesIO(body))
    assert "screenshots/step1.jpg" in zf.namelist()
    assert "screenshots/step1.png" not in zf.namelist()
    assert zf.read("screenshots/step1.jpg") == b"\xff\xd8\xff\xe0jpeg-bytes"
    # md 成员与 Content-Disposition 的场景名一致（spec §6：{场景名}.md）
    assert "会议等候室功能.md" in zf.namelist()
    assert "steps.md" not in zf.namelist()
    md = zf.read("会议等候室功能.md").decode("utf-8")
    assert "- 截图: screenshots/step1.jpg" in md


def test_render_markdown_uses_imported_type_names():
    """导出类型名随原子方法库更新：自定义 type_names 覆盖内置映射，缺失回退 code。"""
    steps = [{"seq": 1, "user": "A", "source": "recorded", "action_type": "ocr_click",
              "action_params": {"target": "快速会议"}, "enabled": True, "screenshot_url": None}]
    md = render_markdown(SCN, steps, type_names={"ocr_click": "点击OCR文字(新)"})
    assert "## STEP 1 [userA·web] 点击OCR文字(新)" in md
    md2 = render_markdown(SCN, [{**steps[0], "action_type": "brand_new_aw"}],
                          type_names={"ocr_click": "点击OCR文字(新)"})
    assert "brand_new_aw" in md2  # 查不到回退 code 原文
