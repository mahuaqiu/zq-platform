# core/scenario/shot_store.py
"""场景截图落盘：base64(JPEG) -> settings.SCENARIO_SCREENSHOT_PATH/{scenario_id}/。"""
import asyncio
import base64
import time
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from core.scenario.model import ScenarioScreenshot


def _write_file(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def shot_url(shot: ScenarioScreenshot) -> str:
    return f"/scenario-shots/{shot.file_path}"


async def save_screenshot(db: AsyncSession, scenario_id: str, b64: str, user: str) -> ScenarioScreenshot:
    raw = base64.b64decode(b64)
    rel = Path(scenario_id) / f"step_{user}_{int(time.time() * 1000)}.jpg"
    abs_path = Path(settings.SCENARIO_SCREENSHOT_PATH) / rel
    await asyncio.to_thread(_write_file, abs_path, raw)
    shot = ScenarioScreenshot(scenario_id=scenario_id, file_path=str(rel).replace("\\", "/"))
    db.add(shot)
    await db.commit()
    await db.refresh(shot)
    return shot


async def delete_by_scenario(db: AsyncSession, scenario_id: str) -> None:
    from sqlalchemy import delete as sa_delete
    await db.execute(sa_delete(ScenarioScreenshot).where(ScenarioScreenshot.scenario_id == scenario_id))
