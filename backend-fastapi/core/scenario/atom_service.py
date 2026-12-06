# core/scenario/atom_service.py
"""原子方法服务：分组列表 / YAML 导入(upsert) / 轻量管理 / 导出类型名。"""
from sqlalchemy import func as sa_func
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.base_service import BaseService
from core.scenario.atom_yaml import parse_aw_yaml
from core.scenario.model import ScenarioActionAtom


class AtomActionService(BaseService):
    model = ScenarioActionAtom

    # ---------- 查询 ----------

    @classmethod
    async def _get_by_code(cls, db: AsyncSession, code: str):
        result = await db.execute(
            select(ScenarioActionAtom).where(
                ScenarioActionAtom.code == code,
                ScenarioActionAtom.is_deleted == False,  # noqa: E712
            )
        )
        return result.scalars().first()

    @classmethod
    async def _all_rows(cls, db: AsyncSession) -> list[ScenarioActionAtom]:
        result = await db.execute(
            select(ScenarioActionAtom)
            .where(ScenarioActionAtom.is_deleted == False)  # noqa: E712
            .order_by(ScenarioActionAtom.group_order, ScenarioActionAtom.sort,
                      ScenarioActionAtom.sys_create_datetime)
        )
        return list(result.scalars())

    @classmethod
    async def list_grouped(cls, db: AsyncSession) -> list[dict]:
        """分组列表：组序 group_order，组内 sort；含禁用项（管理页展示，面板自行过滤）。"""
        rows = await cls._all_rows(db)
        ordered: dict[tuple, dict] = {}
        for r in rows:
            key = (r.category, r.category_label or r.category, r.group_order)
            ordered.setdefault(key, {"key": r.category, "label": r.category_label or r.category,
                                     "order": r.group_order, "actions": []})
            ordered[key]["actions"].append({
                "code": r.code, "name": r.name, "verify": r.verify,
                "description": r.description, "params_schema": r.params_schema or [],
                "enabled": r.enabled, "source": r.source, "sort": r.sort,
            })
        groups = sorted(ordered.values(), key=lambda g: g["order"])
        for g in groups:
            g["actions"].sort(key=lambda a: a["sort"])
        return groups

    @classmethod
    async def load_type_names(cls, db: AsyncSession) -> dict[str, str]:
        """code→中文名（含禁用项，导出 md 类型名用）。"""
        rows = await cls._all_rows(db)
        return {r.code: r.name for r in rows}

    # ---------- 导入（唯一批量写入口） ----------

    @classmethod
    async def import_yaml(cls, db: AsyncSession, yaml_text: str) -> dict:
        """YAML → 单事务 upsert：新 code 插入；已有 code 更新元数据、保留 sort/enabled。"""
        parsed = parse_aw_yaml(yaml_text)
        gmeta = {g["key"]: (g["label"], idx + 1) for idx, g in enumerate(parsed["groups"])}
        added = updated = 0
        for a in parsed["actions"]:
            # parse_aw_yaml 已保证 category ∈ groups，取组定义冗余到行上
            label, order = gmeta[a["category"]]
            row = await cls._get_by_code(db, a["code"])
            if row is None:
                start = await cls._next_sort(db, a["category"])
                db.add(ScenarioActionAtom(
                    code=a["code"], name=a["name"], category=a["category"],
                    category_label=label, group_order=order, sort=start,
                    verify=a["verify"], description=a["description"],
                    params_schema=a["params"], enabled=True, source="import",
                ))
                added += 1
            else:
                row.name = a["name"]
                row.category = a["category"]
                row.category_label = label
                row.group_order = order
                row.verify = a["verify"]
                row.description = a["description"]
                row.params_schema = a["params"]
                updated += 1  # sort/enabled 人工值保留
        await db.commit()
        return {"groups": len(parsed["groups"]), "added": added, "updated": updated}

    @classmethod
    async def _next_sort(cls, db: AsyncSession, category: str) -> int:
        result = await db.execute(
            select(sa_func.max(ScenarioActionAtom.sort)).where(
                ScenarioActionAtom.category == category,
                ScenarioActionAtom.is_deleted == False,  # noqa: E712
            )
        )
        return (result.scalar() or 0) + 1

    # ---------- 轻量管理 ----------

    @classmethod
    async def update_atom(cls, db: AsyncSession, code: str, *, name=None, enabled=None,
                          description=None) -> ScenarioActionAtom | None:
        row = await cls._get_by_code(db, code)
        if not row:
            return None
        if name is not None:
            row.name = name
        if enabled is not None:
            row.enabled = enabled
        if description is not None:
            row.description = description
        await db.commit()
        await db.refresh(row)
        return row

    @classmethod
    async def _neighbor(cls, db: AsyncSession, row: ScenarioActionAtom, direction: int):
        if direction > 0:
            cond = ScenarioActionAtom.sort > row.sort
            order = ScenarioActionAtom.sort.asc()
        else:
            cond = ScenarioActionAtom.sort < row.sort
            order = ScenarioActionAtom.sort.desc()
        result = await db.execute(
            select(ScenarioActionAtom).where(
                ScenarioActionAtom.category == row.category,
                ScenarioActionAtom.is_deleted == False,  # noqa: E712
                cond,
            ).order_by(order).limit(1)
        )
        return result.scalars().first()

    @classmethod
    async def move_atom(cls, db: AsyncSession, code: str, direction: int) -> bool:
        row = await cls._get_by_code(db, code)
        if not row:
            return False
        other = await cls._neighbor(db, row, direction)
        if not other:
            return False
        row.sort, other.sort = other.sort, row.sort
        await db.commit()
        return True

    @classmethod
    async def delete_atom(cls, db: AsyncSession, code: str) -> bool:
        row = await cls._get_by_code(db, code)
        if not row:
            return False
        return bool(await cls.delete(db, row.id))
