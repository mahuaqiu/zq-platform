# core/scenario/service.py
"""场景回放服务：CRUD + 状态机 + 步骤管理 + 录制会话 + 导出调度。"""
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy import delete as sa_delete
from sqlalchemy import func as sa_func
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.base_service import BaseService
from core.scenario.model import ScenarioScenario, ScenarioScreenshot, ScenarioStep
from core.scenario.schema import ScenarioCreateRequest, ScenarioSaveRequest, StepIn

SCENARIO_MAX_OCCUPY_MINUTES = 30


class ScenarioService(BaseService):
    model = ScenarioScenario

    # ---------- CRUD / 状态机 ----------

    @classmethod
    async def create_draft(cls, db: AsyncSession, data: ScenarioCreateRequest, user_id: Optional[str]) -> ScenarioScenario:
        scn = ScenarioScenario(
            name=data.name,
            description=data.description,
            namespace=data.namespace,
            users_config=[u.model_dump() for u in data.users_config],
            status="draft",
            sys_creator_id=user_id,
        )
        db.add(scn)
        await db.commit()
        await db.refresh(scn)
        return scn

    @classmethod
    async def save(cls, db: AsyncSession, scenario_id: str, data: ScenarioSaveRequest) -> ScenarioScenario:
        scn = await cls.get_by_id(db, scenario_id)
        if not scn:
            raise ValueError("场景不存在")
        if data.name is not None:
            scn.name = data.name
        if data.description is not None:
            scn.description = data.description
        if data.steps is not None:
            await cls._delete_steps(db, scenario_id)
            await cls._insert_steps(db, scenario_id, data.steps, start_seq=0)
        scn.status = "saved"
        scn.recording_session_id = None
        await db.commit()
        await db.refresh(scn)
        return scn

    @classmethod
    async def abandon(cls, db: AsyncSession, scenario_id: str) -> bool:
        """放弃录制：软删场景并清空步骤/截图记录。"""
        scn = await cls.get_by_id(db, scenario_id)
        if not scn:
            return False
        await cls._delete_steps(db, scenario_id)
        from core.scenario.shot_store import delete_by_scenario
        await delete_by_scenario(db, scenario_id)
        return await cls.delete(db, scenario_id)  # BaseService 软删

    # ---------- 步骤 ----------

    @classmethod
    async def _delete_steps(cls, db: AsyncSession, scenario_id: str) -> None:
        await db.execute(sa_delete(ScenarioStep).where(ScenarioStep.scenario_id == scenario_id))

    @classmethod
    async def _max_seq(cls, db: AsyncSession, scenario_id: str) -> int:
        result = await db.execute(
            select(sa_func.max(ScenarioStep.seq)).where(ScenarioStep.scenario_id == scenario_id)
        )
        return result.scalar() or 0

    @classmethod
    async def _insert_steps(cls, db: AsyncSession, scenario_id: str, steps: list[StepIn], start_seq: int) -> int:
        from core.scenario.shot_store import save_screenshot
        seq = start_seq
        for item in steps:
            shot = None
            if item.screenshot_b64:
                shot = await save_screenshot(db, scenario_id, item.screenshot_b64, item.user)
            extra = None
            if item.extra_shots_b64:
                extra = []
                for ex in item.extra_shots_b64:
                    ex_shot = await save_screenshot(db, scenario_id, ex["b64"], ex["user"])
                    extra.append({"user": ex["user"], "shot_id": ex_shot.id})
            step = ScenarioStep(
                scenario_id=scenario_id,
                seq=seq,
                user=item.user,
                source=item.source,
                action_type=item.action_type,
                action_params=item.action_params,
                screenshot_id=shot.id if shot else None,
                extra_shots=extra,
                enabled=item.enabled,
                note=item.note,
            )
            db.add(step)
            seq += 1
        await db.commit()
        return len(steps)

    @classmethod
    async def add_steps_batch(cls, db: AsyncSession, scenario_id: str, steps: list[StepIn]) -> int:
        """worker/前端录制回传：追加步骤（seq 顺序递增）。"""
        start = (await cls._max_seq(db, scenario_id)) + 1
        return await cls._insert_steps(db, scenario_id, steps, start_seq=start)

    @classmethod
    async def get_steps(cls, db: AsyncSession, scenario_id: str) -> list[ScenarioStep]:
        result = await db.execute(
            select(ScenarioStep)
            .where(ScenarioStep.scenario_id == scenario_id, ScenarioStep.is_deleted == False)  # noqa: E712
            .order_by(ScenarioStep.seq)
        )
        return list(result.scalars())

    # ---------- 查询 ----------

    @classmethod
    async def list_scenarios(cls, db: AsyncSession, page: int, page_size: int, keyword: Optional[str]) -> tuple[list, int]:
        filters = [ScenarioScenario.is_deleted == False]  # noqa: E712
        if keyword:
            filters.append(ScenarioScenario.name.ilike(f"%{keyword}%"))
        total_result = await db.execute(
            select(sa_func.count()).select_from(ScenarioScenario).where(*filters)
        )
        total = total_result.scalar() or 0
        result = await db.execute(
            select(ScenarioScenario)
            .where(*filters)
            .order_by(ScenarioScenario.sys_create_datetime.desc(), ScenarioScenario.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result.scalars()), total

    @classmethod
    async def get_detail(cls, db: AsyncSession, scenario_id: str) -> Optional[dict]:
        from core.scenario.shot_store import shot_url
        scn = await cls.get_by_id(db, scenario_id)
        if not scn:
            return None
        steps = await cls.get_steps(db, scenario_id)
        shots = {}
        if steps:
            shot_ids = {s.screenshot_id for s in steps if s.screenshot_id}
            for ex in (s.extra_shots or [] for s in steps):
                for item in ex:
                    shot_ids.add(item["shot_id"])
            if shot_ids:
                result = await db.execute(
                    select(ScenarioScreenshot).where(ScenarioScreenshot.id.in_(shot_ids))
                )
                shots = {s.id: shot_url(s) for s in result.scalars()}
        step_out = []
        for s in steps:
            step_out.append({
                "id": s.id, "seq": s.seq, "user": s.user, "source": s.source,
                "action_type": s.action_type, "action_params": s.action_params or {},
                "screenshot_url": shots.get(s.screenshot_id) if s.screenshot_id else None,
                "extra_shots": [
                    {"user": e["user"], "url": shots.get(e["shot_id"])}
                    for e in (s.extra_shots or [])
                ],
                "enabled": s.enabled, "note": s.note,
            })
        return {
            "id": scn.id, "name": scn.name, "description": scn.description,
            "namespace": scn.namespace, "users_config": scn.users_config,
            "status": scn.status, "machines": scn.machines, "steps": step_out,
        }
