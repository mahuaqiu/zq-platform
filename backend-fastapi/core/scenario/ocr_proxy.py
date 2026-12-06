# core/scenario/ocr_proxy.py
"""OCR 服务直调代理：编辑期设备可能已释放，不经 worker，由平台直接调 OCR 服务。

请求/响应协议对齐 autotest/common/ocr_client.py（OCRClient.recognize）：
- POST {OCR_SERVICE_URL}/ocr/get_ocr_infos
- 请求体: {"image": <base64>, "lang": "ch", "filter_text": None, "confidence_threshold": 0.0}
- 响应体: {"status": "success", "texts": [
      {"text", "confidence", "bbox": 四角坐标列表, "center": {"x", "y"}}]}
"""
import logging

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

# 对齐 ocr_client 默认 timeout=30000ms
OCR_TIMEOUT_SECONDS = 30.0


async def extract(image_b64: str) -> list[dict] | None:
    """调用 OCR 服务识别截图文字，规范化为 [{text, bbox, center}]。

    返回值约定：
    - 成功（含识别到 0 个文字块）→ list[dict]，调用方可落库 shot.ocr_result 缓存
    - OCR_SERVICE_URL 未配置 / 请求异常 / 响应非 success → None
      （调用方降级为 {items: []} 且不落库，便于服务恢复后重试）
    任何情况下不抛异常：OCR 属编辑器增强能力，失败由前端降级为手输。
    """
    base = (settings.OCR_SERVICE_URL or "").strip().rstrip("/")
    if not base:
        return None
    payload = {
        "image": image_b64,
        "lang": "ch",
        "filter_text": None,
        "confidence_threshold": 0.0,
    }
    try:
        # trust_env=False/verify=False 对齐 service.notify_worker_record 的内网直调模式
        async with httpx.AsyncClient(timeout=OCR_TIMEOUT_SECONDS, trust_env=False, verify=False) as client:
            resp = await client.post(f"{base}/ocr/get_ocr_infos", json=payload)
            data = resp.json()
    except Exception as exc:
        logger.warning(f"OCR 服务调用失败 url={base}/ocr/get_ocr_infos: {exc}")
        return None
    if not isinstance(data, dict) or data.get("status") != "success":
        logger.warning(f"OCR 服务响应异常: {str(data)[:200]}")
        return None
    items = []
    for t in data.get("texts") or []:
        items.append({
            "text": t.get("text", ""),
            "bbox": t.get("bbox") or [],
            "center": t.get("center") or {},
        })
    return items
