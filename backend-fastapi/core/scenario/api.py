# core/scenario/api.py
"""场景回放路由。"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from core.env_machine.model import EnvMachine
from core.scenario import service as scenario_service
from core.scenario.schema import (
    ScenarioCreateRequest,
    ScenarioDetailResponse,
    ScenarioListItem,
    ScenarioSaveRequest,
    StepIn,
)
from core.websocket.consumers.base import manager
from utils.security import get_current_user_id

router = APIRouter(prefix="/scenario", tags=["场景回放"])


@router.post("", summary="新建录制场景(draft)")
async def create_scenario(
    data: ScenarioCreateRequest,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
):
    return await scenario_service.ScenarioService.create_draft(db, data, user_id)


@router.get("", summary="场景列表")
async def list_scenarios(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    keyword: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    items, total = await scenario_service.ScenarioService.list_scenarios(db, page, page_size, keyword)
    return {"items": items, "total": total}


@router.get("/tag-options", summary="设备池下标签去重集合")
async def tag_options(namespace: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(EnvMachine.mark).where(
            EnvMachine.namespace == namespace,
            EnvMachine.is_deleted == False,  # noqa: E712
            EnvMachine.mark.isnot(None),
        )
    )
    tags: set[str] = set()
    for (mark,) in result:
        tags.update(t.strip() for t in mark.split(",") if t.strip())
    return sorted(tags)


@router.get("/{scenario_id}", summary="场景详情(含步骤)")
async def get_scenario(scenario_id: str, db: AsyncSession = Depends(get_db)):
    detail = await scenario_service.ScenarioService.get_detail(db, scenario_id)
    if not detail:
        raise HTTPException(status_code=404, detail="场景不存在")
    return detail


@router.put("/{scenario_id}", summary="保存场景(steps 全量替换, 状态转 saved)")
async def save_scenario(scenario_id: str, data: ScenarioSaveRequest, db: AsyncSession = Depends(get_db)):
    try:
        return await scenario_service.ScenarioService.save(db, scenario_id, data)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.delete("/{scenario_id}", summary="删除场景(软删)")
async def delete_scenario(scenario_id: str, db: AsyncSession = Depends(get_db)):
    ok = await scenario_service.ScenarioService.abandon(db, scenario_id)
    return {"deleted": bool(ok)}


@router.post("/{scenario_id}/steps/batch", summary="worker/前端 录制步骤回传(免鉴权白名单)")
async def add_steps_batch(
    scenario_id: str,
    body: dict,
    db: AsyncSession = Depends(get_db),
):
    raw_steps = body.get("steps") or []
    steps = [StepIn.model_validate(s) for s in raw_steps]
    scn = await scenario_service.ScenarioService.get_by_id(db, scenario_id)
    if not scn:
        raise HTTPException(status_code=404, detail="场景不存在")
    added = await scenario_service.ScenarioService.add_steps_batch(db, scenario_id, steps)
    await manager.broadcast_to_group(
        f"notifications_user_{scn.sys_creator_id}",
        {
            "type": "scenario_step",
            "message": "录制步骤更新",
            "data": {"scenario_id": scenario_id, "added": added},
        },
    )
    return {"added": added}
