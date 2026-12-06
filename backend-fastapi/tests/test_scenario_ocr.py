# tests/test_scenario_ocr.py
"""截图 OCR 热区端点单测：mock httpx（协议对齐 autotest/common/ocr_client.py）+ 缓存/降级/404。"""
import base64
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi import HTTPException

from app.config import settings
from core.scenario import api as scenario_api
from core.scenario import ocr_proxy
from core.scenario.model import ScenarioScreenshot

JPEG_BYTES = b"\xff\xd8\xff\xe0fakejpeg"
# OCR 服务响应（字段结构以 ocr_client.recognize 解析逻辑为准）
OCR_PAYLOAD = {
    "status": "success",
    "texts": [
        {
            "text": "快速会议",
            "confidence": 0.97,
            "bbox": [[10, 20], [110, 20], [110, 50], [10, 50]],
            "center": {"x": 60, "y": 35},
        },
        {
            "text": "加入会议",
            "confidence": 0.95,
            "bbox": [[10, 80], [110, 80], [110, 110], [10, 110]],
            "center": {"x": 60, "y": 95},
        },
    ],
}


def make_fake_client(payload=None, error=None):
    """构造假 httpx.AsyncClient：记录调用并返回 payload / 抛 error。"""
    calls = []

    class _Resp:
        def __init__(self, p):
            self._p = p

        def json(self):
            return self._p

    class _Client:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return None

        async def post(self, url, json=None, **kw):
            calls.append({"url": url, "json": json})
            if error is not None:
                raise error
            return _Resp(payload)

    return _Client, calls


def _db_with_shot(shot):
    db = AsyncMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = shot
    db.execute = AsyncMock(return_value=result)
    return db


def _shot(ocr_result=None, scenario_id="sid1"):
    return ScenarioScreenshot(
        id="shot1", scenario_id=scenario_id,
        file_path="sid1/step_A_1.jpg", ocr_result=ocr_result,
    )


@pytest.fixture(autouse=True)
def _shot_file(monkeypatch, tmp_path):
    shot_dir = tmp_path / "sid1"
    shot_dir.mkdir()
    (shot_dir / "step_A_1.jpg").write_bytes(JPEG_BYTES)
    monkeypatch.setattr(settings, "SCENARIO_SCREENSHOT_PATH", str(tmp_path))


async def test_ocr_endpoint_success_calls_service_and_persists(monkeypatch):
    """未缓存：调 OCR 服务，规范化 [{text,bbox,center}] 落库 shot.ocr_result 并返回。"""
    fake_cls, calls = make_fake_client(payload=OCR_PAYLOAD)
    monkeypatch.setattr(ocr_proxy.httpx, "AsyncClient", fake_cls)
    monkeypatch.setattr(settings, "OCR_SERVICE_URL", "http://127.0.0.1:8081")
    shot = _shot()
    db = _db_with_shot(shot)

    resp = await scenario_api.get_shot_ocr("sid1", "shot1", db=db)

    # 请求契约（对齐 ocr_client.recognize 的 POST /ocr/get_ocr_infos 请求体）
    assert len(calls) == 1
    assert calls[0]["url"] == "http://127.0.0.1:8081/ocr/get_ocr_infos"
    assert calls[0]["json"] == {
        "image": base64.b64encode(JPEG_BYTES).decode("utf-8"),
        "lang": "ch",
        "filter_text": None,
        "confidence_threshold": 0.0,
    }
    # 响应规范化：[{text, bbox, center}]
    assert resp == {"items": [
        {"text": "快速会议", "bbox": [[10, 20], [110, 20], [110, 50], [10, 50]],
         "center": {"x": 60, "y": 35}},
        {"text": "加入会议", "bbox": [[10, 80], [110, 80], [110, 110], [10, 110]],
         "center": {"x": 60, "y": 95}},
    ]}
    # 结果写回缓存
    assert shot.ocr_result == resp["items"]
    db.commit.assert_awaited_once()


async def test_ocr_endpoint_cache_hit_skips_service(monkeypatch):
    """ocr_result 已缓存：直接返回，不再调 OCR 服务、不再提交。"""
    fake_cls, calls = make_fake_client(payload=OCR_PAYLOAD)
    monkeypatch.setattr(ocr_proxy.httpx, "AsyncClient", fake_cls)
    monkeypatch.setattr(settings, "OCR_SERVICE_URL", "http://127.0.0.1:8081")
    cached = [{"text": "缓存", "bbox": [[1, 1]], "center": {"x": 1, "y": 1}}]
    shot = _shot(ocr_result=cached)
    db = _db_with_shot(shot)

    resp = await scenario_api.get_shot_ocr("sid1", "shot1", db=db)

    assert resp == {"items": cached}
    assert calls == []
    db.commit.assert_not_awaited()


async def test_ocr_endpoint_unconfigured_degrades_to_empty(monkeypatch):
    """OCR_SERVICE_URL 未配置：直接返回 {items: []}，不调服务、不落库。"""
    fake_cls, calls = make_fake_client(payload=OCR_PAYLOAD)
    monkeypatch.setattr(ocr_proxy.httpx, "AsyncClient", fake_cls)
    monkeypatch.setattr(settings, "OCR_SERVICE_URL", "")
    shot = _shot()
    db = _db_with_shot(shot)

    resp = await scenario_api.get_shot_ocr("sid1", "shot1", db=db)

    assert resp == {"items": []}
    assert calls == []
    assert shot.ocr_result is None
    db.commit.assert_not_awaited()


async def test_ocr_endpoint_service_failure_degrades_to_empty(monkeypatch):
    """OCR 服务连接失败：降级 {items: []}，绝不 500、不落库。"""
    fake_cls, calls = make_fake_client(error=httpx.ConnectError("connection refused"))
    monkeypatch.setattr(ocr_proxy.httpx, "AsyncClient", fake_cls)
    monkeypatch.setattr(settings, "OCR_SERVICE_URL", "http://127.0.0.1:8081")
    shot = _shot()
    db = _db_with_shot(shot)

    resp = await scenario_api.get_shot_ocr("sid1", "shot1", db=db)

    assert resp == {"items": []}
    assert len(calls) == 1
    assert shot.ocr_result is None
    db.commit.assert_not_awaited()


async def test_ocr_endpoint_error_status_degrades_to_empty(monkeypatch):
    """OCR 服务返回非 success 状态：同样降级 {items: []}。"""
    fake_cls, calls = make_fake_client(payload={"status": "error", "error": "boom"})
    monkeypatch.setattr(ocr_proxy.httpx, "AsyncClient", fake_cls)
    monkeypatch.setattr(settings, "OCR_SERVICE_URL", "http://127.0.0.1:8081")
    shot = _shot()
    db = _db_with_shot(shot)

    resp = await scenario_api.get_shot_ocr("sid1", "shot1", db=db)

    assert resp == {"items": []}
    assert shot.ocr_result is None


async def test_ocr_endpoint_missing_file_degrades_to_empty(monkeypatch):
    """截图文件缺失（孤儿记录）：降级 {items: []}，不 500。"""
    fake_cls, calls = make_fake_client(payload=OCR_PAYLOAD)
    monkeypatch.setattr(ocr_proxy.httpx, "AsyncClient", fake_cls)
    monkeypatch.setattr(settings, "OCR_SERVICE_URL", "http://127.0.0.1:8081")
    shot = _shot()
    shot.file_path = "sid1/gone.jpg"
    db = _db_with_shot(shot)

    resp = await scenario_api.get_shot_ocr("sid1", "shot1", db=db)

    assert resp == {"items": []}
    assert calls == []


async def test_ocr_endpoint_shot_not_in_scenario_404(monkeypatch):
    """shot 不属于该 scenario（或不存在）：404。"""
    db = _db_with_shot(None)
    with pytest.raises(HTTPException) as exc_info:
        await scenario_api.get_shot_ocr("sid1", "shot1", db=db)
    assert exc_info.value.status_code == 404


async def test_ocr_proxy_success_empty_texts_returns_empty_list(monkeypatch):
    """extract：OCR 成功但无文字 → 返回空列表（与失败 None 区分，允许落库缓存）。"""
    fake_cls, calls = make_fake_client(payload={"status": "success", "texts": []})
    monkeypatch.setattr(ocr_proxy.httpx, "AsyncClient", fake_cls)
    monkeypatch.setattr(settings, "OCR_SERVICE_URL", "http://127.0.0.1:8081")

    items = await ocr_proxy.extract(base64.b64encode(JPEG_BYTES).decode("utf-8"))

    assert items == []
    assert len(calls) == 1
