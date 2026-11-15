# tests/test_scenario_exporter.py
"""导出器：模板渲染 + 禁用过滤 + zip 构建。"""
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
     "action_params": {"target": "快速会议"}, "screenshot_url": "/s/1.png", "enabled": True},
    {"seq": 2, "user": "B", "source": "manual", "action_type": "cmd_exec",
     "action_params": {"value": "@tools/x.ps1"}, "screenshot_url": None,
     "enabled": False, "note": "清理环境"},
    {"seq": 3, "user": "A", "source": "recorded", "action_type": "verify",
     "action_params": {"sub": "ocr_wait", "target": "等候室", "timeout": 5},
     "screenshot_url": "/s/3.png", "enabled": True,
     "verify": [{"sub": "ocr_wait", "target": "等候室", "timeout": 5}]},
]


def test_render_markdown_filters_disabled_and_has_fixed_fields():
    md = render_markdown(SCN, STEPS)
    assert "# 场景：会议等候室功能" in md
    assert "userA=web, userB=windows" in md
    assert "已禁用 1 不导出" in md
    assert "## STEP 1 [userA·web] 点击OCR文字" in md
    assert "- 动作: ocr_click" in md
    assert "- 目标文字: 快速会议" in md
    assert "- 截图: screenshots/step1.png" in md
    assert "STEP 2" not in md  # 禁用步骤不导出
    assert "- 验证点: ocr_wait「等候室」5s" in md


def test_build_zip_contains_md_and_shots():
    data = build_zip("# t", {"screenshots/step1.png": b"img"})
    zf = zipfile.ZipFile(io.BytesIO(data))
    names = zf.namelist()
    assert "steps.md" in names
    assert "screenshots/step1.png" in names


async def test_export_endpoint_chinese_name_latin1_safe(monkeypatch, tmp_path):
    """中文场景名导出：Content-Disposition 必须 RFC 5987 双表达且整体可 latin-1 编码。

    Starlette 发送响应时对 header 值做 latin-1 编码，中文名若直接进
    filename="..." 会 500（UnicodeEncodeError）。直接调用端点函数不触发
    该编码，因此此处对 header 值显式 encode("latin-1") 锁定回归。
    """
    from app.config import settings

    shot_dir = tmp_path / "sid1"
    shot_dir.mkdir()
    (shot_dir / "step1.png").write_bytes(b"png-bytes")
    monkeypatch.setattr(settings, "SCENARIO_SCREENSHOT_PATH", str(tmp_path))

    detail = {
        "id": "sid1",
        "name": "会议等候室功能",
        "namespace": "Gamma",
        "users_config": [{"user": "A", "tag": "web"}],
        "steps": [
            {"seq": 1, "user": "A", "source": "recorded", "action_type": "ocr_click",
             "action_params": {"target": "快速会议"}, "enabled": True,
             "screenshot_url": "/scenario-shots/sid1/step1.png"},
        ],
    }

    async def fake_get_detail(db_, scenario_id):
        return detail

    monkeypatch.setattr(scenario_api.scenario_service.ScenarioService, "get_detail", fake_get_detail)
    resp = await scenario_api.export_scenario("sid1", db=AsyncMock())
    assert isinstance(resp, StreamingResponse)

    disp = resp.headers["Content-Disposition"]
    assert "filename*=UTF-8''" in disp
    # 双表达：ASCII 回退名 + percent-encoded UTF-8 名，原始中文不进入 header 值
    assert "会议等候室功能" not in disp
    assert "%E4%BC%9A" in disp  # "会" 的 UTF-8 percent 编码
    # 真正的回归锁定：header 值必须可被 Starlette latin-1 编码而不抛 UnicodeEncodeError
    disp.encode("latin-1")

    # zip 内容：截图真实读回（OSError 兜底不吞掉成功路径）
    body = b"".join([chunk async for chunk in resp.body_iterator])
    zf = zipfile.ZipFile(io.BytesIO(body))
    assert "screenshots/step1.png" in zf.namelist()
    assert zf.read("screenshots/step1.png") == b"png-bytes"

