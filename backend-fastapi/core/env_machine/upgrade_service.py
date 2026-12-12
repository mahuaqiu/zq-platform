#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-04-10
@File: upgrade_service.py
@Desc: Worker 升级管理服务层
"""
import logging
from datetime import datetime, timedelta
from typing import List, Optional, Tuple

import httpx
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from core.env_machine.model import EnvMachine
from core.env_machine.upgrade_model import WorkerUpgradeConfig, WorkerUpgradeQueue
from core.env_machine.upgrade_schema import (
    UpgradeDetail,
    BatchUpgradeResponse,
)
from utils.version import compare_versions

logger = logging.getLogger(__name__)

# Worker 升级接口超时时间（秒）
WORKER_UPGRADE_TIMEOUT = 10

# 最大并发升级数量（全局限制）
MAX_CONCURRENT_UPGRADES = 10

# 鸿蒙设备是 HDC 外接 target，不是运行 Worker 的宿主机，当前没有独立的
# 鸿蒙 Worker 安装包，因此不能进入 Worker 升级链路。
SUPPORTED_WORKER_UPGRADE_TYPES = {"windows", "mac"}


class WorkerUpgradeConfigService:
    """升级配置服务"""

    @staticmethod
    async def get_all(db: AsyncSession) -> List[WorkerUpgradeConfig]:
        """获取所有配置"""
        result = await db.execute(
            select(WorkerUpgradeConfig).where(WorkerUpgradeConfig.is_deleted.is_(False))
        )
        return result.scalars().all()

    @staticmethod
    async def get_by_device_type(db: AsyncSession, device_type: str) -> Optional[WorkerUpgradeConfig]:
        """根据设备类型获取配置"""
        result = await db.execute(
            select(WorkerUpgradeConfig).where(
                and_(
                    WorkerUpgradeConfig.device_type == device_type,
                    WorkerUpgradeConfig.is_deleted.is_(False)
                )
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def update(db: AsyncSession, config_id: str, version: str, download_url: str, note: Optional[str] = None) -> WorkerUpgradeConfig:
        """更新配置"""
        result = await db.execute(
            select(WorkerUpgradeConfig).where(WorkerUpgradeConfig.id == config_id)
        )
        config = result.scalar_one_or_none()
        if config:
            config.version = version
            config.download_url = download_url
            config.note = note
            await db.commit()
            await db.refresh(config)
        return config


class WorkerUpgradeQueueService:
    """升级队列服务

    队列记录的删除一律物理删除（移除队列、定时清理、被取代的 failed 记录）。
    查询里保留 is_deleted 过滤，是为了挡住改成物理删除之前留下的软删数据：
    那些行不再参与任何业务，但不能让它们重新出现在队列里——尤其是曾被手动移除的
    waiting 记录，否则机器会被再次下发升级。
    """

    @staticmethod
    async def get_waiting_by_machine_id(db: AsyncSession, machine_id: str) -> Optional[WorkerUpgradeQueue]:
        """获取机器的等待队列项（取最早入队的一条；旧数据可能同一机器有多条 waiting）"""
        result = await db.execute(
            select(WorkerUpgradeQueue).where(
                and_(
                    WorkerUpgradeQueue.machine_id == machine_id,
                    WorkerUpgradeQueue.status == "waiting",
                    WorkerUpgradeQueue.is_deleted.is_(False)
                )
            ).order_by(WorkerUpgradeQueue.created_at.asc()).limit(1)
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def get_waiting_machine_ids(db: AsyncSession, machine_ids: List[str]) -> set:
        """返回已在队列中等待的机器 ID 集合"""
        machine_ids = list(dict.fromkeys(machine_id for machine_id in machine_ids if machine_id))
        if not machine_ids:
            return set()
        result = await db.execute(
            select(WorkerUpgradeQueue.machine_id).where(
                and_(
                    WorkerUpgradeQueue.machine_id.in_(machine_ids),
                    WorkerUpgradeQueue.status == "waiting",
                    WorkerUpgradeQueue.is_deleted.is_(False)
                )
            )
        )
        return {row[0] for row in result.all()}

    @staticmethod
    async def add_to_queue(db: AsyncSession, machine_id: str, target_version: str, device_type: str, namespace: str) -> WorkerUpgradeQueue:
        """添加到队列"""
        queue_item = WorkerUpgradeQueue(
            machine_id=machine_id,
            target_version=target_version,
            device_type=device_type,
            namespace=namespace,
            status="waiting",
            created_at=datetime.now(),
        )
        db.add(queue_item)
        await db.commit()
        await db.refresh(queue_item)
        return queue_item

    @staticmethod
    async def mark_completed(db: AsyncSession, queue_id: str) -> None:
        """标记为完成"""
        result = await db.execute(
            select(WorkerUpgradeQueue).where(WorkerUpgradeQueue.id == queue_id)
        )
        item = result.scalar_one_or_none()
        if item:
            item.status = "completed"
            item.completed_at = datetime.now()
            await db.commit()

    @staticmethod
    async def get_list(db: AsyncSession, namespace: Optional[str] = None, status: Optional[str] = None) -> Tuple[List[WorkerUpgradeQueue], int]:
        """获取队列列表"""
        conditions = [WorkerUpgradeQueue.is_deleted.is_(False)]
        if namespace:
            conditions.append(WorkerUpgradeQueue.namespace == namespace)
        if status:
            conditions.append(WorkerUpgradeQueue.status == status)

        result = await db.execute(
            select(WorkerUpgradeQueue).where(and_(*conditions)).order_by(WorkerUpgradeQueue.created_at.desc())
        )
        items = result.scalars().all()
        return items, len(items)

    @staticmethod
    async def delete_by_id(db: AsyncSession, queue_id: str) -> bool:
        """移除队列项（物理删除）"""
        result = await db.execute(
            select(WorkerUpgradeQueue).where(WorkerUpgradeQueue.id == queue_id)
        )
        item = result.scalar_one_or_none()
        if item and item.status == "waiting":
            await db.delete(item)
            await db.commit()
            return True
        return False

    @staticmethod
    async def cleanup_completed(db: AsyncSession, days: int = 7) -> int:
        """清理 completed 记录（物理删除）"""
        threshold = datetime.now() - timedelta(days=days)
        result = await db.execute(
            select(WorkerUpgradeQueue).where(
                and_(
                    WorkerUpgradeQueue.status == "completed",
                    WorkerUpgradeQueue.completed_at < threshold
                )
            )
        )
        items = result.scalars().all()
        count = 0
        for item in items:
            await db.delete(item)
            count += 1
        await db.commit()
        return count

    @staticmethod
    async def cleanup_failed(db: AsyncSession, days: int = 7) -> int:
        """清理 failed 记录（物理删除）。

        waiting 超时转 failed 时不写 completed_at，所以统一按入队时间 created_at 判断，
        否则这批记录（最常见的失败来源）永远清不掉。
        不带 is_deleted 过滤：早先被软删的 failed 记录也一并真正清掉。
        """
        threshold = datetime.now() - timedelta(days=days)
        result = await db.execute(
            select(WorkerUpgradeQueue).where(
                and_(
                    WorkerUpgradeQueue.status == "failed",
                    WorkerUpgradeQueue.created_at < threshold
                )
            )
        )
        items = result.scalars().all()
        count = 0
        for item in items:
            await db.delete(item)
            count += 1
        await db.commit()
        return count

    @staticmethod
    async def delete_failed_for_machines(db: AsyncSession, machine_ids: List[str]) -> int:
        """物理删除指定机器已有的 failed 记录（不带 commit，由调用者统一 commit）。

        机器已经升到目标版本，或者有了新的升级尝试（立即下发成功、重新入队）之后，
        之前的失败记录已被取代，继续留在队列里只会让人误以为还没升级。
        """
        machine_ids = list(dict.fromkeys(machine_ids))
        if not machine_ids:
            return 0
        result = await db.execute(
            select(WorkerUpgradeQueue).where(
                and_(
                    WorkerUpgradeQueue.machine_id.in_(machine_ids),
                    WorkerUpgradeQueue.status == "failed"
                )
            )
        )
        items = result.scalars().all()
        count = 0
        for item in items:
            await db.delete(item)
            count += 1
        return count

    @staticmethod
    async def mark_timeout_waiting(db: AsyncSession, hours: int = 24) -> int:
        """标记超时的 waiting 为 failed"""
        threshold = datetime.now() - timedelta(hours=hours)
        result = await db.execute(
            select(WorkerUpgradeQueue).where(
                and_(
                    WorkerUpgradeQueue.status == "waiting",
                    WorkerUpgradeQueue.created_at < threshold
                )
            )
        )
        items = result.scalars().all()
        count = 0
        for item in items:
            item.status = "failed"
            count += 1
        await db.commit()
        return count

    @staticmethod
    async def mark_timeout_processing(db: AsyncSession, minutes: int = 30) -> int:
        """标记超时的 processing 为 failed（下发过程中异常）"""
        threshold = datetime.now() - timedelta(minutes=minutes)
        result = await db.execute(
            select(WorkerUpgradeQueue).where(
                and_(
                    WorkerUpgradeQueue.status == "processing",
                    WorkerUpgradeQueue.is_deleted.is_(False)
                )
            )
        )
        items = result.scalars().all()
        count = 0
        for item in items:
            # 检查 created_at 是否超时（processing 状态没有单独的时间字段，使用 created_at）
            if item.created_at < threshold:
                item.status = "failed"
                item.completed_at = datetime.now()
                count += 1
        await db.commit()
        return count

    @staticmethod
    async def get_waiting_batch(db: AsyncSession) -> List[WorkerUpgradeQueue]:
        """获取全部 waiting 状态的队列项（FIFO，按入队时间排序）。

        不在 SQL 里限制条数：队首可能是暂时不能下发的机器（使用中/离线），
        按槽位数截断会让它们堵住后面可下发的机器；发到哪儿由调用方按槽位数决定。
        """
        result = await db.execute(
            select(WorkerUpgradeQueue).where(
                and_(
                    WorkerUpgradeQueue.status == "waiting",
                    WorkerUpgradeQueue.is_deleted.is_(False)
                )
            ).order_by(WorkerUpgradeQueue.created_at.asc())
        )
        return result.scalars().all()

    @staticmethod
    async def mark_processing(db: AsyncSession, queue_id: str) -> None:
        """标记为正在处理（不带 commit，由调用者统一 commit）"""
        result = await db.execute(
            select(WorkerUpgradeQueue).where(WorkerUpgradeQueue.id == queue_id)
        )
        item = result.scalar_one_or_none()
        if item:
            item.status = "processing"

    @staticmethod
    async def mark_failed(db: AsyncSession, queue_id: str) -> None:
        """标记为失败（不带 commit，由调用者统一 commit）"""
        result = await db.execute(
            select(WorkerUpgradeQueue).where(WorkerUpgradeQueue.id == queue_id)
        )
        item = result.scalar_one_or_none()
        if item:
            item.status = "failed"
            item.completed_at = datetime.now()

    @staticmethod
    async def mark_completed_no_commit(db: AsyncSession, queue_id: str) -> None:
        """标记为完成（不带 commit，由调用者统一 commit）"""
        result = await db.execute(
            select(WorkerUpgradeQueue).where(WorkerUpgradeQueue.id == queue_id)
        )
        item = result.scalar_one_or_none()
        if item:
            item.status = "completed"
            item.completed_at = datetime.now()


class UpgradeConcurrencyService:
    """升级并发控制服务 - 管理全局并发限制和队列处理"""

    @staticmethod
    async def get_upgrading_count(db: AsyncSession) -> int:
        """获取当前 upgrading 状态的机器数量"""
        result = await db.execute(
            select(EnvMachine).where(
                and_(
                    EnvMachine.status == "upgrading",
                    EnvMachine.is_deleted.is_(False),
                    EnvMachine.is_virtual.is_(False)  # 新增：跳过虚拟设备
                )
            )
        )
        machines = result.scalars().all()
        return len(machines)

    @staticmethod
    async def get_available_slots(db: AsyncSession) -> int:
        """计算可用升级槽位"""
        upgrading_count = await UpgradeConcurrencyService.get_upgrading_count(db)
        return MAX_CONCURRENT_UPGRADES - upgrading_count

    @staticmethod
    async def process_queue_batch(db: AsyncSession) -> int:
        """从队列批量下发升级任务（Worker 注册时触发）

        返回：成功下发的数量
        """
        # 1. 检查当前 upgrading 数量
        available_slots = await UpgradeConcurrencyService.get_available_slots(db)
        if available_slots <= 0:
            return 0

        # 2. 从队列 FIFO 取出 waiting 状态的记录
        queue_items = await WorkerUpgradeQueueService.get_waiting_batch(db)
        if not queue_items:
            return 0

        # 3. 按入队顺序遍历，发满可用槽位为止
        processed_count = 0
        for item in queue_items:
            if processed_count >= available_slots:
                break

            if item.device_type not in SUPPORTED_WORKER_UPGRADE_TYPES:
                await WorkerUpgradeQueueService.mark_failed(db, item.id)
                logger.warning(
                    "跳过不支持的 Worker 升级队列项: machine_id=%s device_type=%s",
                    item.machine_id,
                    item.device_type,
                )
                continue

            # 获取机器信息
            result = await db.execute(
                select(EnvMachine).where(EnvMachine.id == item.machine_id)
            )
            machine = result.scalar_one_or_none()

            if not machine:
                await WorkerUpgradeQueueService.mark_failed(db, item.id)
                continue

            # 状态检查：只有 online 才能下发，其余状态不能判失败——
            # 使用中的机器入队就是为了等释放后延迟升级，离线的机器等上线后再处理；
            # 升级中的机器已在升级，等待项视同完成，免得它升完又被下发一次
            if machine.status == "upgrading":
                await WorkerUpgradeQueueService.mark_completed_no_commit(db, item.id)
                continue
            if machine.status != "online":
                logger.info(
                    "队列升级项暂缓，等待机器就绪: machine_id=%s, status=%s",
                    item.machine_id,
                    machine.status,
                )
                continue

            # 获取升级配置
            config = await WorkerUpgradeConfigService.get_by_device_type(db, item.device_type)
            if not config:
                await WorkerUpgradeQueueService.mark_failed(db, item.id)
                continue

            # 标记为 processing，防止重复取出
            await WorkerUpgradeQueueService.mark_processing(db, item.id)

            # 下发升级指令
            success, message, machine_id = await send_upgrade_to_worker(
                machine, config.version, config.download_url
            )

            if success:
                from core.env_machine.state_service import MachineStateService
                await MachineStateService.transition(
                    db, machine, "upgrading", source="queue_upgrade"
                )
                await WorkerUpgradeQueueService.mark_completed_no_commit(db, item.id)
                processed_count += 1
                logger.info(f"队列升级下发成功: machine_id={machine.id}")
            else:
                await WorkerUpgradeQueueService.mark_failed(db, item.id)
                logger.warning(f"队列升级下发失败: machine_id={machine.id}, reason={message}")

        # 4. 统一提交事务
        await db.commit()
        return processed_count


async def send_upgrade_to_worker(machine: EnvMachine, version: str, download_url: str) -> Tuple[bool, str, str]:
    """调用 Worker 升级接口

    返回: (是否成功, 消息, machine_id)
    """
    url = f"http://{machine.ip}:{machine.port}/worker/upgrade"
    payload = {
        "version": version,
        "download_url": download_url,
    }

    try:
        async with httpx.AsyncClient(timeout=WORKER_UPGRADE_TIMEOUT, trust_env=False, verify=False) as client:
            response = await client.post(url, json=payload)
            if response.status_code == 200:
                data = response.json()
                if data.get("status") == "upgrading":
                    return True, "升级指令已下发", machine.id
                else:
                    return False, f"Worker 返回异常状态: {data.get('status')}", machine.id
            else:
                return False, f"Worker 返回错误状态码: {response.status_code}", machine.id
    except httpx.TimeoutException:
        return False, "Worker 响应超时", machine.id
    except Exception as e:
        logger.error(f"调用 Worker 升级接口失败: {e}")
        return False, f"网络错误: {str(e)}", machine.id


class UpgradeService:
    """升级管理服务"""

    @staticmethod
    async def batch_upgrade(
        db: AsyncSession,
        machine_ids: Optional[List[str]] = None,
        namespace: Optional[str] = None,
        device_type: Optional[str] = None,
    ) -> BatchUpgradeResponse:
        """批量升级（带并发控制，最多同时10台升级）"""
        if device_type and device_type not in SUPPORTED_WORKER_UPGRADE_TYPES:
            raise ValueError(f"设备类型 {device_type} 暂不支持 Worker 升级")

        # 获取版本配置
        configs = await WorkerUpgradeConfigService.get_all(db)
        config_map = {c.device_type: c for c in configs}

        # 查询机器
        conditions = [
            EnvMachine.is_deleted.is_(False),
            EnvMachine.is_virtual.is_(False)  # 新增：跳过虚拟设备
        ]
        if machine_ids:
            conditions.append(EnvMachine.id.in_(machine_ids))
        if namespace:
            conditions.append(EnvMachine.namespace == namespace)
        if device_type:
            conditions.append(EnvMachine.device_type == device_type)
        else:
            conditions.append(EnvMachine.device_type.in_(SUPPORTED_WORKER_UPGRADE_TYPES))

        result = await db.execute(select(EnvMachine).where(and_(*conditions)))
        machines = result.scalars().all()

        response = BatchUpgradeResponse()

        # 获取当前 upgrading 数量和可用槽位
        upgrading_count = await UpgradeConcurrencyService.get_upgrading_count(db)
        available_slots = MAX_CONCURRENT_UPGRADES - upgrading_count

        # 分类处理：立即下发的机器 vs 入队等待的机器
        immediate_upgrades = []  # 立即下发的机器（数量 <= available_slots）
        upgrade_machine_map = {}  # machine_id -> (machine, config)
        superseded_machine_ids = []  # 已升级或有新尝试的机器，其 failed 记录被取代

        # 已在队列里的机器不重复入队：同一机器多条 waiting 会让释放机器时的延迟升级查询出错
        queued_machine_ids = await WorkerUpgradeQueueService.get_waiting_machine_ids(
            db, [machine.id for machine in machines]
        )

        def already_queued(machine: EnvMachine) -> bool:
            """机器已在队列里等着：不重复入队，只记一条等待明细"""
            if machine.id not in queued_machine_ids:
                return False
            superseded_machine_ids.append(machine.id)
            response.waiting_count += 1
            response.details.append(UpgradeDetail(
                machine_id=machine.id,
                ip=machine.ip,
                status="waiting",
                message="已在升级队列中等待"
            ))
            return True

        for machine in machines:
            config = config_map.get(machine.device_type)
            if not config:
                response.skipped_count += 1
                response.details.append(UpgradeDetail(
                    machine_id=machine.id,
                    ip=machine.ip,
                    status="skipped",
                    message="未找到对应设备类型的升级配置"
                ))
                continue

            # 版本比对（分段数值比较，避免 "10.0" < "9.0" 的字符串误判）
            if machine.version and compare_versions(machine.version, config.version) >= 0:
                superseded_machine_ids.append(machine.id)
                response.skipped_count += 1
                response.details.append(UpgradeDetail(
                    machine_id=machine.id,
                    ip=machine.ip,
                    status="skipped",
                    message="已是最新版本"
                ))
                continue

            # 状态判断
            if machine.status == "online":
                # 有可用槽位则立即下发，否则入队等待
                if len(immediate_upgrades) < available_slots:
                    immediate_upgrades.append(send_upgrade_to_worker(machine, config.version, config.download_url))
                    upgrade_machine_map[machine.id] = (machine, config)
                else:
                    # 入队等待
                    if already_queued(machine):
                        continue
                    queue_item = WorkerUpgradeQueue(
                        machine_id=machine.id,
                        target_version=config.version,
                        device_type=machine.device_type,
                        namespace=machine.namespace,
                        status="waiting",
                        created_at=datetime.now(),
                    )
                    db.add(queue_item)
                    superseded_machine_ids.append(machine.id)
                    response.waiting_count += 1
                    response.details.append(UpgradeDetail(
                        machine_id=machine.id,
                        ip=machine.ip,
                        status="waiting",
                        message="并发槽位已满，已加入升级队列等待"
                    ))

            elif machine.status == "using":
                # 使用中，入队等待
                if already_queued(machine):
                    continue
                queue_item = WorkerUpgradeQueue(
                    machine_id=machine.id,
                    target_version=config.version,
                    device_type=machine.device_type,
                    namespace=machine.namespace,
                    status="waiting",
                    created_at=datetime.now(),
                )
                db.add(queue_item)
                superseded_machine_ids.append(machine.id)
                response.waiting_count += 1
                response.details.append(UpgradeDetail(
                    machine_id=machine.id,
                    ip=machine.ip,
                    status="waiting",
                    message="机器使用中，已加入升级队列等待"
                ))

            else:
                # offline, upgrading 状态跳过
                response.skipped_count += 1
                response.details.append(UpgradeDetail(
                    machine_id=machine.id,
                    ip=machine.ip,
                    status="skipped",
                    message=f"机器状态为 {machine.status}，无法升级"
                ))

        # 立即下发升级（串行调用，避免并发超出限制）
        for upgrade_task in immediate_upgrades:
            try:
                success, message, machine_id = await upgrade_task
                machine, config = upgrade_machine_map[machine_id]

                if success:
                    from core.env_machine.state_service import MachineStateService
                    await MachineStateService.transition(
                        db, machine, "upgrading", source="batch_upgrade"
                    )
                    superseded_machine_ids.append(machine_id)
                    response.upgraded_count += 1
                    response.details.append(UpgradeDetail(
                        machine_id=machine.id,
                        ip=machine.ip,
                        status="upgraded",
                        message=message
                    ))
                else:
                    response.failed_count += 1
                    response.details.append(UpgradeDetail(
                        machine_id=machine.id,
                        ip=machine.ip,
                        status="failed",
                        message=message
                    ))
            except Exception as e:
                logger.error(f"升级任务异常: {e}")
                response.failed_count += 1

        # 已升级 / 立即下发成功 / 重新入队 的机器，之前的 failed 记录已被取代
        await WorkerUpgradeQueueService.delete_failed_for_machines(db, superseded_machine_ids)
        await db.commit()
        return response

    @staticmethod
    async def get_preview(db: AsyncSession, namespace: Optional[str] = None, device_type: Optional[str] = None, ip: Optional[str] = None) -> dict:
        """获取升级预览"""
        if device_type and device_type not in SUPPORTED_WORKER_UPGRADE_TYPES:
            raise ValueError(f"设备类型 {device_type} 暂不支持 Worker 升级")

        configs = await WorkerUpgradeConfigService.get_all(db)
        config_map = {c.device_type: c for c in configs}

        conditions = [
            EnvMachine.is_deleted.is_(False),
            EnvMachine.is_virtual.is_(False)  # 新增：跳过虚拟设备
        ]
        if namespace:
            conditions.append(EnvMachine.namespace == namespace)
        if device_type:
            conditions.append(EnvMachine.device_type == device_type)
        else:
            conditions.append(EnvMachine.device_type.in_(SUPPORTED_WORKER_UPGRADE_TYPES))
        if ip:
            conditions.append(EnvMachine.ip.contains(ip))

        result = await db.execute(select(EnvMachine).where(and_(*conditions)))
        machines = result.scalars().all()

        upgradable = []
        waiting = []
        latest = []
        offline = []

        for machine in machines:
            config = config_map.get(machine.device_type)
            upgrade_status = "待升级"

            if not config:
                upgrade_status = "无配置"
            elif machine.version and compare_versions(machine.version, config.version) >= 0:
                upgrade_status = "已最新"
            elif machine.status == "online":
                upgrade_status = "待升级"
            elif machine.status == "using":
                upgrade_status = "待队列"
            elif machine.status == "upgrading":
                upgrade_status = "升级中"
            else:
                upgrade_status = "离线"

            machine_info = {
                "id": machine.id,
                "ip": machine.ip,
                "device_type": machine.device_type,
                "version": machine.version or "-",
                "status": machine.status,
                "upgrade_status": upgrade_status,
            }

            if upgrade_status == "待升级":
                upgradable.append(machine_info)
            elif upgrade_status == "待队列":
                waiting.append(machine_info)
            elif upgrade_status in ["已最新", "升级中"]:
                latest.append(machine_info)
            else:
                offline.append(machine_info)

        return {
            "upgradable_count": len(upgradable),
            "waiting_count": len(waiting),
            "latest_count": len(latest),
            "offline_count": len(offline),
            "machines": upgradable + waiting + latest + offline,
        }
