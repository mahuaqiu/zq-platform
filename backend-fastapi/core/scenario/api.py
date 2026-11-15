# core/scenario/api.py
"""场景回放路由。"""
import base64
import io
import logging
import re
from pathlib import Path
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from core.env_machine.model import EnvMachine
from core.scenario import exporter as scenario_exporter
from core.scenario import ocr_proxy as scenario_ocr_proxy
from core.scenario import service as scenario_service
from core.scenario.atom_service import AtomActionService
from core.scenario.model import ScenarioScreenshot
from core.scenario.schema import (
    AtomImportRequest,
    AtomMoveRequest,
    AtomUpdateRequest,
    KeepaliveResponse,
    RecordStartResponse,
    RecordStopRequest,
    ScenarioCreateRequest,
    ScenarioDetailResponse,
    ScenarioListItem,
    ScenarioSaveRequest,
    StepIn,
)
from core.websocket.consumers.base import manager
from utils.security import get_current_user_id

logger = logging.getLogger(__name__)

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
    keyword: Optional[str] = Query(None, description="场景名称/描述关键字"),
    creator: Optional[str] = Query(None, description="创建人姓名/用户名"),
    tag: Optional[str] = Query(None, description="场景用户标签"),
    db: AsyncSession = Depends(get_db),
):
    items, total = await scenario_service.ScenarioService.list_scenarios(
        db, page, page_size, keyword=keyword, creator=creator, tag=tag,
    )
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


@router.get("/action-atom", summary="原子方法分组列表")
async def get_action_atom(db: AsyncSession = Depends(get_db)):
    return {"groups": await AtomActionService.list_grouped(db)}


@router.post("/action-atom/import", summary="导入 AW YAML(唯一批量写入口)")
async def import_action_atom(body: AtomImportRequest, db: AsyncSession = Depends(get_db)):
    try:
        return await AtomActionService.import_yaml(db, body.yaml_text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/action-atom/{code}", summary="原子方法轻量管理(改名/启停/描述)")
async def update_action_atom(
    code: str, body: AtomUpdateRequest, db: AsyncSession = Depends(get_db)
):
    row = await AtomActionService.update_atom(
        db, code, name=body.name, enabled=body.enabled, description=body.description)
    if not row:
        raise HTTPException(status_code=404, detail="原子方法不存在")
    return {"code": row.code, "name": row.name, "enabled": row.enabled,
            "description": row.description, "source": row.source}


@router.post("/action-atom/{code}/move", summary="原子方法上移/下移")
async def move_action_atom(
    code: str, body: AtomMoveRequest, db: AsyncSession = Depends(get_db)
):
    if body.dir not in (-1, 1):
        raise HTTPException(status_code=400, detail="dir 只能为 -1 或 1")
    return {"moved": bool(await AtomActionService.move_atom(db, code, body.dir))}


@router.delete("/action-atom/{code}", summary="删除原子方法(软删)")
async def delete_action_atom(code: str, db: AsyncSession = Depends(get_db)):
    return {"deleted": bool(await AtomActionService.delete_atom(db, code))}


@router.get("/{scenario_id}", summary="场景详情(含步骤)")
async def get_scenario(scenario_id: str, db: AsyncSession = Depends(get_db)):
    detail = await scenario_service.ScenarioService.get_detail(db, scenario_id)
    if not detail:
        raise HTTPException(status_code=404, detail="场景不存在")
    return detail


@router.get("/{scenario_id}/ocr/{shot_id}", summary="截图 OCR 热区(懒加载缓存)")
async def get_shot_ocr(scenario_id: str, shot_id: str, db: AsyncSession = Depends(get_db)):
    """返回截图 OCR 识别结果 [{text,bbox,center}]。

    结果懒加载缓存进 shot.ocr_result；OCR 服务未配置/调用失败时降级返回
    {items: []}（前端转手输），绝不 500。
    """
    result = await db.execute(
        select(ScenarioScreenshot).where(
            ScenarioScreenshot.id == shot_id,
            ScenarioScreenshot.scenario_id == scenario_id,
            ScenarioScreenshot.is_deleted == False,  # noqa: E712
        )
    )
    shot = result.scalar_one_or_none()
    if not shot:
        raise HTTPException(status_code=404, detail="截图不存在")
    if shot.ocr_result is not None:
        return {"items": shot.ocr_result}
    path = Path(settings.SCENARIO_SCREENSHOT_PATH) / shot.file_path
    try:
        raw = path.read_bytes()
    except OSError as exc:
        # 孤儿截图记录（磁盘文件已缺失）：降级空列表，不阻断编辑
        logger.warning(f"OCR 截图读取失败 scenario={scenario_id} shot={shot_id}: {exc}")
        return {"items": []}
    image_b64 = base64.b64encode(raw).decode("utf-8")
    items = await scenario_ocr_proxy.extract(image_b64)
    if items is None:
        # 未配置或调用失败：降级空列表且不落库，便于服务恢复后重试
        return {"items": []}
    shot.ocr_result = items
    await db.commit()
    return {"items": items}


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
    # 状态守卫：仅录制中的 draft 场景可追加步骤，防止 saved 场景被 worker 残留会话写入幽灵步骤。
    if scn.status != "draft" or not scn.recording_session_id:
        raise HTTPException(status_code=409, detail="场景不在录制中")
    try:
        added = await scenario_service.ScenarioService.add_steps_batch(db, scenario_id, steps)
    except ValueError as exc:
        # 行锁内复核失败（守卫检查后场景被保存/放弃/删除）
        msg = str(exc)
        raise HTTPException(status_code=404 if "不存在" in msg else 409, detail=msg) from exc
    await manager.broadcast_to_group(
        f"notifications_user_{scn.sys_creator_id}",
        {
            "type": "scenario_step",
            "message": "录制步骤更新",
            "data": {"scenario_id": scenario_id, "added": added},
        },
    )
    return {"added": added}


@router.post("/{scenario_id}/record/start", response_model=RecordStartResponse, summary="开始录制(分配设备+通知worker)")
async def start_record(
    scenario_id: str,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
):
    try:
        return await scenario_service.ScenarioService.start_record(db, scenario_id, user_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{scenario_id}/record/stop", summary="结束录制(通知worker+可选释放)")
async def stop_record(
    scenario_id: str,
    data: RecordStopRequest,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
):
    return await scenario_service.ScenarioService.stop_record(db, scenario_id, data.release, user_id)


@router.post("/{scenario_id}/keepalive", response_model=KeepaliveResponse, summary="录制心跳(30分钟上限)")
async def record_keepalive(scenario_id: str, db: AsyncSession = Depends(get_db)):
    return await scenario_service.ScenarioService.keepalive(db, scenario_id)


@router.post("/{scenario_id}/insert-snapshot", summary="插入步骤(一次截取全部设备画面)")
async def insert_snapshot(scenario_id: str, db: AsyncSession = Depends(get_db)):
    try:
        return await scenario_service.ScenarioService.insert_snapshot(db, scenario_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/{scenario_id}/export", summary="导出 zip(md + screenshots/)")
async def export_scenario(scenario_id: str, db: AsyncSession = Depends(get_db)):
    detail = await scenario_service.ScenarioService.get_detail(db, scenario_id)
    if not detail:
        raise HTTPException(status_code=404, detail="场景不存在")
    steps = detail["steps"]
    tag_by_user = {u["user"]: u["tag"] for u in detail["users_config"]}
    detail["_tag_by_user"] = tag_by_user
    # 类型名随原子方法库更新（导入联动），缺失回退内置映射
    type_names = await AtomActionService.load_type_names(db)
    md = scenario_exporter.render_markdown(detail, steps, type_names=type_names)
    files: dict[str, bytes] = {}
    for s in steps:
        if s.get("enabled") and s.get("screenshot_url"):
            # 从公开静态路径读回本地文件
            rel = s["screenshot_url"].split("/scenario-shots/", 1)[-1]
            path = (settings.SCENARIO_SCREENSHOT_PATH + "/" + rel)
            try:
                # 导出契约冻结：截图为 JPEG 字节，zip 成员统一 screenshots/step{seq}.jpg
                files[f"screenshots/step{s['seq']}.jpg"] = Path(path).read_bytes()
            except OSError:
                # 文件缺失/无权限等：跳过该截图，不阻断导出
                pass
    # Content-Disposition 头值会被 Starlette 以 latin-1 编码，中文场景名必须走 RFC 5987 双表达
    safe_name = re.sub(r'[\\/"\x00-\x1f]', "_", detail["name"] or "scenario")
    # 导出契约 §6：zip 内 md 成员名为 {场景名}.md（与下载文件名同源，SKILL 解析约定）
    data = scenario_exporter.build_zip(md, files, md_name=f"{safe_name}.md")
    ascii_fallback = safe_name.encode("ascii", "ignore").decode() or "scenario"
    encoded = quote(safe_name)
    return StreamingResponse(
        io.BytesIO(data),
        media_type="application/zip",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{ascii_fallback}.zip"; '
                f"filename*=UTF-8''{encoded}.zip"
            )
        },
    )
