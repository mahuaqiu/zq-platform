# tests/test_scenario_exporter.py
"""导出器：模板渲染 + 禁用过滤 + zip 构建。"""
import io
import zipfile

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
