#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-19
@File: merge_extra_message.py
@Desc: 设备扩展信息（extra_message）历史数据合并脚本：配置相同的标签合并为「逗号分隔的 key」

合并前（每个标签各存一份，内容重复、JSON 很长）：
    {"window_a": {...}, "window_b": {...}, "window_c": {...}, "web_test": {...}}
合并后（配置相同的标签共用一份）：
    {"window_a,window_b,window_c": {...}, "web_test": {...}}

用法（在 backend-fastapi 目录下执行）：
    python scripts/merge_extra_message.py                        # 预览（默认不写库）
    python scripts/merge_extra_message.py --apply                # 执行合并，写库前先备份
    python scripts/merge_extra_message.py --restore <备份文件>    # 按备份恢复合并前的数据
    python scripts/merge_extra_message.py --namespace meeting_gamma --apply   # 只处理指定命名空间

说明：
- 脚本幂等，可以重复执行；只合并配置完全相同的标签，其余内容原样保留
- 同一标签出现在配置不同的多个 key 下时无法判断该用哪份，对应设备跳过并提示，需人工处理
- 备份文件含账号密码，默认写到 scripts/backups/（已 gitignore），请勿外传
- 先部署新版后端，再执行合并：旧版后端只按「单标签 key」取配置，读不懂合并后的多标签 key；
  新版后端两种格式都能读，所以先升级后端是安全的
"""
import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

# 添加项目根目录到 Python 路径
sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import Text, cast, select, update

from app.config import get_settings
from app.database import AsyncSessionLocal
from core.env_machine.extra_message import merge_tag_configs
from core.env_machine.model import EnvMachine


def plan_merge(machine_id, namespace, ip, device_type, raw, extra_message):
    """计算单台设备的合并计划，返回 (变更计划, 冲突标签)。

    无需合并或存在冲突时变更计划为 None。raw 是 extra_message 在库中的原文，写入时做乐观校验。
    """
    result = merge_tag_configs(extra_message)
    if result.conflicts:
        return None, result.conflicts
    if result.merged is None:
        return None, []
    return {
        "id": machine_id,
        "namespace": namespace,
        "ip": ip,
        "device_type": device_type,
        "raw": raw,
        "before": extra_message,
        "after": result.merged,
        # 只记录真正由多个 key 合并而成的组，用于打印
        "merged_groups": [
            {"source_keys": group.source_keys, "key": group.key}
            for group in result.groups
            if len(group.source_keys) > 1
        ],
        "key_count_before": sum(len(group.source_keys) for group in result.groups),
        "key_count_after": len(result.groups),
    }, []


async def scan(db, namespace=None):
    """扫描未删除且带扩展信息的设备，返回 (变更计划, 冲突设备, 扫描的设备数)。"""
    conditions = [
        EnvMachine.is_deleted.is_(False),
        EnvMachine.extra_message.is_not(None),
    ]
    if namespace:
        conditions.append(EnvMachine.namespace == namespace)
    result = await db.execute(
        select(
            EnvMachine.id,
            EnvMachine.namespace,
            EnvMachine.ip,
            EnvMachine.device_type,
            cast(EnvMachine.extra_message, Text).label("raw"),
            EnvMachine.extra_message.label("extra_message"),
        ).where(*conditions).order_by(EnvMachine.ip, EnvMachine.id)
    )
    rows = result.all()

    plans, conflicts = [], []
    for row in rows:
        plan, conflict_tags = plan_merge(
            row.id, row.namespace, row.ip, row.device_type, row.raw, row.extra_message
        )
        if plan:
            plans.append(plan)
        elif conflict_tags:
            conflicts.append({
                "namespace": row.namespace,
                "ip": row.ip,
                "device_type": row.device_type,
                "tags": conflict_tags,
            })
    return plans, conflicts, len(rows)


def describe(plan) -> str:
    return f"[{plan['namespace']}] {plan['ip'] or '-'} ({plan['device_type']})"


def print_report(plans, conflicts, scanned):
    """打印扫描结果（计划明细 + 冲突设备）。"""
    print(f"扫描带扩展信息的设备 {scanned} 台：可合并 {len(plans)} 台，"
          f"无需合并 {scanned - len(plans) - len(conflicts)} 台，冲突 {len(conflicts)} 台")
    for plan in plans:
        print(f"  {describe(plan)}  配置 {plan['key_count_before']} 份 → {plan['key_count_after']} 份")
        for group in plan["merged_groups"]:
            print(f"      {' + '.join(group['source_keys'])}  →  {group['key']}")
    for item in conflicts:
        print(f"  跳过（同一标签存在不同配置，需人工处理）[{item['namespace']}] {item['ip'] or '-'} "
              f"({item['device_type']}): {', '.join(item['tags'])}")


def write_backup(plans, backup_dir: Path) -> Path:
    """写库前把合并前的扩展信息落盘，返回备份文件路径。"""
    backup_dir.mkdir(parents=True, exist_ok=True)
    path = backup_dir / f"extra_message_{datetime.now():%Y%m%d_%H%M%S}.json"
    payload = {
        "created_at": datetime.now().isoformat(),
        "env": get_settings().ENV,
        "desc": "merge_extra_message.py 合并前的设备扩展信息快照，可用 --restore 恢复",
        "machines": [
            {key: plan[key] for key in ("id", "namespace", "ip", "device_type", "before", "after")}
            for plan in plans
        ],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


async def apply_plans(db, plans):
    """逐台写入合并结果，返回 (成功的设备 ID, 因数据已被改动而跳过的计划)。

    写入条件带上扫描时读到的原文，合并期间被编辑过的设备不覆盖，留待下次执行。
    """
    applied_ids, stale = [], []
    for plan in plans:
        result = await db.execute(
            update(EnvMachine)
            .where(
                EnvMachine.id == plan["id"],
                cast(EnvMachine.extra_message, Text) == plan["raw"],
            )
            .values(extra_message=plan["after"])
        )
        if result.rowcount == 1:
            applied_ids.append(plan["id"])
        else:
            stale.append(plan)
    await db.commit()
    return applied_ids, stale


async def sync_cache(machine_ids):
    """在机器池锁内按数据库最新状态刷新 Redis 缓存，避免与申请流程并发写入旧数据。"""
    if not machine_ids:
        return

    from core.env_machine.lock_manager import EnvLockManager
    from core.env_machine.pool_manager import EnvPoolManager

    async with AsyncSessionLocal() as db:
        namespaces = set(
            (await db.execute(
                select(EnvMachine.namespace).where(EnvMachine.id.in_(machine_ids))
            )).scalars().all()
        )
        namespaces.discard(None)
        async with EnvLockManager.env_locks_or_raise(namespaces):
            machines = (await db.execute(
                select(EnvMachine)
                .where(EnvMachine.id.in_(machine_ids))
                .execution_options(populate_existing=True)
            )).scalars().all()
            for machine in machines:
                await EnvPoolManager.sync_machine_to_cache(machine)


async def sync_cache_safely(machine_ids):
    """数据已提交，缓存刷新失败不应让脚本以失败收场：提示重启后端重建机器池即可。"""
    if not machine_ids:
        return
    try:
        await sync_cache(machine_ids)
    except Exception as e:  # noqa: BLE001
        print(f"警告: Redis 缓存刷新失败（{e}）。重启后端服务会在启动时按数据库重建机器池。")


async def restore_backup(path: Path) -> int:
    """按备份文件把扩展信息恢复为合并前的内容。"""
    machines = json.loads(path.read_text(encoding="utf-8"))["machines"]
    if not machines:
        print("备份文件里没有设备记录，无需恢复")
        return 0

    async with AsyncSessionLocal() as db:
        for machine in machines:
            await db.execute(
                update(EnvMachine)
                .where(EnvMachine.id == machine["id"])
                .values(extra_message=machine["before"])
            )
        await db.commit()
    await sync_cache_safely([machine["id"] for machine in machines])
    print(f"已按备份恢复 {len(machines)} 台设备的扩展信息: {path}")
    return 0


async def run(args) -> int:
    if args.restore:
        return await restore_backup(args.restore)

    settings = get_settings()
    print(f"环境: {settings.ENV}  数据库: {settings.DB_HOST}:{settings.DB_PORT}/{settings.DB_NAME}")

    async with AsyncSessionLocal() as db:
        plans, conflicts, scanned = await scan(db, args.namespace)
    print_report(plans, conflicts, scanned)

    if not args.apply:
        print("预览模式，未修改任何数据；确认无误后加 --apply 执行")
        return 0
    if not plans:
        print("没有可合并的设备")
        return 2 if conflicts else 0

    backup_path = write_backup(plans, args.backup_dir)
    print(f"合并前的数据已备份: {backup_path}")

    async with AsyncSessionLocal() as db:
        applied_ids, stale = await apply_plans(db, plans)
    await sync_cache_safely(applied_ids)
    for plan in stale:
        print(f"  跳过（合并期间数据被修改，未覆盖）{describe(plan)}")
    print(f"合并完成: 成功 {len(applied_ids)} 台，跳过 {len(stale)} 台")
    return 2 if conflicts or stale else 0


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="合并设备扩展信息中配置相同的标签")
    parser.add_argument("--apply", action="store_true", help="执行合并（默认只预览，不写库）")
    parser.add_argument("--restore", type=Path, metavar="BACKUP", help="按备份文件恢复合并前的扩展信息")
    parser.add_argument("--namespace", help="只处理指定命名空间")
    parser.add_argument("--backup-dir", type=Path, default=Path(__file__).parent / "backups",
                        help="备份文件目录（默认 scripts/backups）")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    return asyncio.run(run(args))


if __name__ == '__main__':
    sys.exit(main())
