# tests/test_scenario_shot_store.py
"""截图落盘服务单测。"""
import base64
from unittest.mock import AsyncMock

import pytest

from core.scenario import shot_store
from core.scenario.model import ScenarioScreenshot

PNG_B64 = base64.b64encode(b"\xff\xd8\xff\xe0fakejpeg").decode()


async def test_save_screenshot_writes_file_and_record(monkeypatch, tmp_path):
    written = {}
    def fake_write(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        written[str(path)] = data
    monkeypatch.setattr(shot_store, "_write_file", fake_write)
    monkeypatch.setattr(shot_store.settings, "SCENARIO_SCREENSHOT_PATH", str(tmp_path))

    db = AsyncMock()
    db.add = lambda obj: None
    async def fake_flush():
        obj = db.add.call_args  # 未使用；flush 钩子点
    # BaseModel 默认在 flush 时生成 nanoid，这里直接构造后断言
    shot = await shot_store.save_screenshot(db, "scn1", PNG_B64, "A")
    assert shot.scenario_id == "scn1"
    assert shot.file_path.startswith("scn1/")
    assert shot.file_path.endswith(".jpg")
    assert list(written.values())[0] == base64.b64decode(PNG_B64)
