# core/scenario/service.py
"""场景回放服务：CRUD + 状态机 + 步骤管理 + 录制会话 + 导出调度。"""
import asyncio
import inspect
import json
import shutil
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import httpx
from sqlalchemy import bindparam as sa_bindparam
from sqlalchemy import delete as sa_delete
from sqlalchemy import func as sa_func
from sqlalchemy import cast as sa_cast
from sqlalchemy import or_, select
from sqlalchemy import text as sa_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from app.base_service import BaseService
from app.config import settings
from core.env_machine.pool_manager import EnvPoolManager
from core.env_machine.pool_manager import EnvPoolManager as _PM  # noqa: F401
from core.scenario.model import ScenarioScenario, ScenarioScreenshot, ScenarioStep
from core.scenario.schema import ScenarioCreateRequest, ScenarioSaveRequest, StepIn
from core.websocket.consumers.base import manager as ws_manager

allocate_machines = EnvPoolManager.allocate_machines
release_machine = EnvPoolManager.release_machine

SCENARIO_MAX_OCCUPY_MINUTES = 30
SCENARIO_SESSION = "rs"


async def _notify_user(user_id: str, message: str, data: dict | None = None) -> None:
    await ws_manager.broadcast_to_group(
        f"notifications_user_{user_id}",
        {"type": "notification", "message": message, "data": data or {}},
    )


async def notify_worker_record(url: str, payload: dict) -> bool:
    """平台→worker 录制控制：向单个 worker POST（对齐 debug_service 的 httpx 模式）。"""
    try:
        async with httpx.AsyncClient(timeout=10.0, trust_env=False, verify=False) as client:
            resp = await client.post(url, json=payload)
            return resp.status_code == 200
    except Exception:
        return False


async def _notify_worker_record(machines: dict, scenario_id: str, session_id: str, start: bool) -> None:
    """逐设备通知 worker 开始/结束录制会话；best-effort。"""
    action = "/remote/record/start" if start else "/remote/record/stop"
    for user, m in (machines or {}).items():
        payload = {
            "platform": m.get("device_type"),
            "device_id": m.get("device_sn") or m.get("id"),
            "scenario_id": scenario_id,
            "session_id": session_id,
            "user": user,
        }
        if not start:
            payload = {"platform": m.get("device_type"), "device_id": m.get("device_sn") or m.get("id")}
        url = f"http://{m.get('ip')}:{m.get('port')}{action}"
        await notify_worker_record(url, payload)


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
        # 行锁串行化步骤全量替换，避免与并发 steps/batch / insert-snapshot 取号交错
        await cls._lock_scenario_row(db, scenario_id)
        if data.name is not None:
            scn.name = data.name
        if data.description is not None:
            scn.description = data.description
        if data.steps is not None:
            # 编辑器保存：StepIn.id 命中已有步骤 → 就地 UPDATE（保留 screenshot_id/extra_shots）；
            # 无 id 或 id 未命中 → 新增插入（不带截图）；不在传入列表中的旧步骤删除。
            old_steps = await cls.get_steps(db, scenario_id)
            old_by_id = {s.id: s for s in old_steps}
            incoming_ids = {item.id for item in data.steps if item.id}
            for old in old_steps:
                if old.id not in incoming_ids:
                    await db.delete(old)
            seq = 0
            for item in data.steps:
                existing = old_by_id.get(item.id) if item.id else None
                if existing is not None:
                    existing.seq = seq
                    existing.user = item.user
                    existing.source = item.source
                    existing.action_type = item.action_type
                    existing.action_params = item.action_params
                    existing.enabled = item.enabled
                    existing.note = item.note
                else:
                    db.add(ScenarioStep(
                        scenario_id=scenario_id, seq=seq, user=item.user, source=item.source,
                        action_type=item.action_type, action_params=item.action_params,
                        screenshot_id=None, extra_shots=None, enabled=item.enabled, note=item.note,
                    ))
                seq += 1
        scn.status = "saved"
        scn.recording_session_id = None
        await db.commit()
        await db.refresh(scn)
        return scn

    @classmethod
    async def abandon(cls, db: AsyncSession, scenario_id: str) -> bool:
        """放弃录制/删除场景：软删记录并清空步骤/截图记录，随后删除磁盘截图目录。

        注意：编辑保存（save）绝不删目录——保存会更换截图文件名，但目录必须保留。
        """
        scn = await cls.get_by_id(db, scenario_id)
        if not scn:
            return False
        await cls._delete_steps(db, scenario_id)
        from core.scenario.shot_store import delete_by_scenario
        await delete_by_scenario(db, scenario_id)
        ok = await cls.delete(db, scenario_id)  # BaseService 软删
        # 记录清理后删除磁盘截图目录；ignore_errors 兜底目录缺失/被占用等异常
        await asyncio.to_thread(
            shutil.rmtree,
            Path(settings.SCENARIO_SCREENSHOT_PATH) / scenario_id,
            ignore_errors=True,
        )
        return ok

    # ---------- 步骤 ----------

    @classmethod
    async def _lock_scenario_row(cls, db: AsyncSession, scenario_id: str) -> None:
        """取场景行锁（FOR UPDATE）：串行化同场景的步骤写事务，seq 取号互斥。"""
        await db.execute(
            select(ScenarioScenario)
            .where(ScenarioScenario.id == scenario_id, ScenarioScenario.is_deleted == False)  # noqa: E712
            .with_for_update()
        )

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
        """worker/前端录制回传：追加步骤（seq 顺序递增）。

        行锁内读场景并复核录制状态、再按 max+1 取号：并发批次/快照/保存写同一
        场景时按事务排队，避免 READ COMMITTED 下"先读 max 再插入"产生重复 seq；
        同时关闭 api 守卫检查与落库之间状态翻转的窗口。
        """
        result = await db.execute(
            select(ScenarioScenario)
            .where(ScenarioScenario.id == scenario_id, ScenarioScenario.is_deleted == False)  # noqa: E712
            .with_for_update()
        )
        scn = result.scalars().first()
        if not scn:
            raise ValueError("场景不存在")
        if scn.status != "draft" or not scn.recording_session_id:
            raise ValueError("场景不在录制中")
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
    async def list_scenarios(
        cls, db: AsyncSession, page: int, page_size: int,
        keyword: Optional[str] = None, creator: Optional[str] = None, tag: Optional[str] = None,
    ) -> tuple[list, int]:
        # 筛选对齐设计稿：名称/描述关键字 + 创建人姓名/用户名 + 场景用户标签
        filters = [ScenarioScenario.is_deleted == False]  # noqa: E712
        if keyword:
            kw = f"%{keyword}%"
            filters.append(or_(ScenarioScenario.name.ilike(kw), ScenarioScenario.description.ilike(kw)))
        if tag:
            # users_config 列为通用 JSON，用 JSONB 包含算子匹配 [{"tag": tag}]
            filters.append(
                sa_cast(ScenarioScenario.users_config, JSONB).op("@>")(
                    sa_cast(json.dumps([{"tag": tag}], ensure_ascii=False), JSONB)
                )
            )
        if creator:
            # 创建人姓名/用户名 → core_user.id 集合。用原生 SQL 取用户 ID，
            # 避免 ORM 方式 import User 触发 user/dept 关联 mapper 注册（测试环境缺 Dept）
            ures = await db.execute(
                sa_text(
                    "SELECT id FROM core_user WHERE is_deleted = false "
                    "AND (name ILIKE :kw OR username ILIKE :kw)"
                ),
                {"kw": f"%{creator}%"},
            )
            filters.append(ScenarioScenario.sys_creator_id.in_(list(ures.scalars())))
        total_result = await db.execute(
            select(sa_func.count()).select_from(ScenarioScenario).where(*filters)
        )
        total = total_result.scalar() or 0
        result = await db.execute(
            select(ScenarioScenario)
            .where(*filters)
            # 列表展示「最近更新」，按更新时间倒序
            .order_by(ScenarioScenario.sys_update_datetime.desc(), ScenarioScenario.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = list(result.scalars())
        # 批量解析创建人姓名（name 优先，缺省回退 username）
        creator_ids = {r.sys_creator_id for r in rows if r.sys_creator_id}
        name_by_id = {}
        if creator_ids:
            ures = await db.execute(
                sa_text(
                    "SELECT id, COALESCE(NULLIF(name, ''), username) AS display_name "
                    "FROM core_user WHERE id IN :ids"
                ).bindparams(sa_bindparam("ids", expanding=True)),
                {"ids": list(creator_ids)},
            )
            name_by_id = {u.id: u.display_name for u in ures}
        items = [
            {
                "id": r.id, "name": r.name, "description": r.description,
                "namespace": r.namespace, "users_config": r.users_config,
                "status": r.status,
                "sys_create_datetime": r.sys_create_datetime,
                "sys_update_datetime": r.sys_update_datetime,
                "creator_name": name_by_id.get(r.sys_creator_id),
            }
            for r in rows
        ]
        return items, total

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

    # ---------- 录制会话 ----------

    @classmethod
    async def start_record(cls, db: AsyncSession, scenario_id: str, user_id: str,
                           users_config: list[dict] | None = None) -> dict:
        scn = await cls.get_by_id(db, scenario_id)
        if inspect.iscoroutine(scn):
            # 兼容测试桩：AsyncMock 的 execute 返回值会把 sync 方法(scalar_one_or_none)也 mock 成 async，
            # 导致 get_by_id 返回未决协程；生产环境不会出现该分支。
            scn = await scn
        if not scn:
            raise ValueError("场景不存在")
        # 重入守卫：上次会话残留（如录制页意外关闭后、30 分钟兜底清理运行前再次进入）→
        # 旧设备会失去引用被长期占用。先 best-effort 通知旧 worker stop，再逐台释放旧设备。
        stale = scn.machines or {}
        if stale:
            try:
                await _notify_worker_record(stale, scenario_id, scn.recording_session_id or "", start=False)
            except Exception:
                pass
            for _user, m in stale.items():
                try:
                    await release_machine(db, m["id"])
                except Exception:
                    pass
        users = users_config or scn.users_config
        requests = {u["user"]: u["tag"] for u in users}
        ok, result = await allocate_machines(db, scn.namespace, requests, testcase_id=scenario_id)
        if not ok:
            raise ValueError(str(result))
        session_id = f"{SCENARIO_SESSION}_{uuid.uuid4().hex[:12]}"
        scn.machines = result
        scn.recording_session_id = session_id
        scn.recording_started_at = datetime.now()
        await db.commit()
        await _notify_worker_record(result, scenario_id, session_id, start=True)
        return {"recording_session_id": session_id, "machines": result}

    @classmethod
    async def stop_record(cls, db: AsyncSession, scenario_id: str, release: bool, user_id: str) -> dict:
        scn = await cls.get_by_id(db, scenario_id)
        if not scn:
            raise ValueError("场景不存在")
        machines = scn.machines or {}
        await _notify_worker_record(machines, scenario_id, scn.recording_session_id or "", start=False)
        released = []
        if release:
            for user, m in machines.items():
                ok, _ = await release_machine(db, m["id"])
                released.append({"user": user, "machine_id": m["id"], "released": bool(ok)})
        scn.recording_session_id = None
        scn.recording_started_at = None
        await db.commit()
        return {"released": released}

    @classmethod
    async def keepalive(cls, db: AsyncSession, scenario_id: str) -> dict:
        """录制页心跳：超 30 分钟强制终止并释放；未超时则续期 last_keepusing_time。"""
        from core.env_machine.model import EnvMachine
        scn = await cls.get_by_id(db, scenario_id)
        if not scn or not scn.recording_started_at:
            return {"expired": False, "remaining_seconds": 0}
        deadline = scn.recording_started_at + timedelta(minutes=SCENARIO_MAX_OCCUPY_MINUTES)
        remaining = int((deadline - datetime.now()).total_seconds())
        if remaining <= 0:
            machines = scn.machines or {}
            user_id = scn.sys_creator_id
            for user, m in machines.items():
                await release_machine(db, m["id"])
            await cls.stop_record(db, scenario_id, release=False, user_id=user_id)
            scn.recording_session_id = None
            await db.commit()
            await _notify_user(user_id, "设备占用已达 30 分钟上限，设备已自动释放",
                               {"scenario_id": scenario_id})
            return {"expired": True, "remaining_seconds": 0}
        # 续期：刷新 env_machine.last_keepusing_time
        machines = scn.machines or {}
        for user, m in machines.items():
            result = await db.execute(
                select(EnvMachine).where(EnvMachine.id == m["id"])
            )
            machine = result.scalars().first()
            if machine:
                machine.last_keepusing_time = datetime.now()
        await db.commit()
        return {"expired": False, "remaining_seconds": max(0, remaining)}

    # ---------- 插入步骤（多设备快照） ----------

    @classmethod
    async def _capture_machine_shot(cls, db: AsyncSession, machine_id: str) -> str:
        """对单台设备执行截图 action，返回 base64。"""
        from core.env_machine.debug_service import DebugActionService
        from core.env_machine.schema import DebugActionRequest
        resp = await DebugActionService.execute(
            db, machine_id,
            DebugActionRequest(action_type="screenshot", params={}),
        )
        if not resp.success:
            raise ValueError(f"截图失败: {resp.result}")
        b64 = (resp.result or {}).get("screenshot_base64")
        if not b64:
            raise ValueError("截图失败: 无截图数据")
        return b64

    @classmethod
    async def insert_snapshot(cls, db: AsyncSession, scenario_id: str) -> dict:
        """一次截取场景全部占用设备画面，聚合为一个 source=manual 的 screenshot 步骤。"""
        from core.scenario.shot_store import save_screenshot
        scn = await cls.get_by_id(db, scenario_id)
        if not scn:
            raise ValueError("场景不存在")
        # 行锁串行化取号（与 add_steps_batch/save 一致），防止与并发批次产生重复 seq
        await cls._lock_scenario_row(db, scenario_id)
        machines = scn.machines or {}
        if not machines:
            raise ValueError("场景未占用设备")
        # 逐台串行截取设备画面；单台失败不阻断其余设备。
        # 不可并行：捕获内部共用请求级 AsyncSession，并发 db.execute 不安全。
        results = {}
        errors = {}
        for user, m in machines.items():
            try:
                results[user] = await cls._capture_machine_shot(db, m["id"])
            except Exception as e:
                errors[user] = str(e)
        if not results:
            raise ValueError(f"全部设备截图失败: {errors}")
        seq = await cls._max_seq(db, scenario_id) + 1
        main_user = sorted(results.keys())[0]
        main_shot = await save_screenshot(db, scenario_id, results[main_user], main_user)
        extra = []
        for user, b64 in results.items():
            if user == main_user:
                continue
            shot = await save_screenshot(db, scenario_id, b64, user)
            extra.append({"user": user, "shot_id": shot.id})
        step = ScenarioStep(
            scenario_id=scenario_id, seq=seq, user=main_user,
            source="manual", action_type="screenshot", action_params={},
            screenshot_id=main_shot.id, extra_shots=extra,
            note="插入快照 · 已捕获全部设备画面",
        )
        db.add(step)
        await db.commit()
        # 广播 scenario_step（与 add_steps_batch 一致）：录制工作台操作流随推送自动刷新
        await ws_manager.broadcast_to_group(
            f"notifications_user_{scn.sys_creator_id}",
            {
                "type": "scenario_step",
                "message": "插入步骤更新",
                "data": {"scenario_id": scenario_id, "added": 1},
            },
        )
        # 返回值 extra_shots 含全部用户(主截图用户在前)，供前端展示各设备画面
        all_shots = [{"user": main_user, "shot_id": main_shot.id}] + extra
        return {"seq": seq, "extra_shots": all_shots, "errors": errors}
