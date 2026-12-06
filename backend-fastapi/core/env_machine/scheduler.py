#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Author: 臧成龙
@Contact: 939589097@qq.com
@Time: 2025-03-25
@File: scheduler.py
@Desc: 执行机定时任务管理器 - 离线检测、超时释放检测、重启后状态重载
"""
import asyncio
from datetime import datetime, timedelta
from typing import Optional, Dict, List

import httpx
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select, update

from app.database import AsyncSessionLocal
from core.env_machine.lock_manager import EnvLockManager
from core.env_machine.model import EnvMachine
from core.scheduler.service import scheduler_service
from utils.logging_config import get_logger
from utils.version import compare_versions

# 使用专门的 scheduler logger
logger = get_logger("scheduler.env_machine")


def _get_reported_namespace(
    worker_data: Dict,
    device_type: str,
    device_sn: Optional[str] = None,
) -> str:
    """解析 Worker 上报的设备级 namespace。"""
    namespaces = worker_data.get("device_namespaces")
    if not isinstance(namespaces, dict):
        raise ValueError("Worker 响应缺少 device_namespaces")

    value = namespaces.get(device_type)
    if device_sn is None:
        if isinstance(value, str) and value:
            return value
        raise ValueError(f"Worker 响应缺少 {device_type} 的 namespace")

    if isinstance(value, dict):
        namespace = value.get(device_sn)
        if isinstance(namespace, str) and namespace:
            return namespace
    raise ValueError(f"Worker 响应缺少 {device_type}/{device_sn} 的 namespace")


def _validate_worker_namespace_payload(worker_data: Dict, machines: List[dict]) -> None:
    """在更新状态前校验 Worker 的在线设备均具有明确 namespace。

    machines 为机器快照 dict（id/ip/port/device_type/device_sn）。
    """
    devices = worker_data.get("devices")
    if not isinstance(devices, dict):
        raise ValueError("Worker 响应缺少 devices")

    for machine in machines:
        device_type = machine["device_type"]
        if device_type in ("windows", "mac"):
            _get_reported_namespace(worker_data, device_type)
            continue

        if device_type not in ("android", "ios", "harmony_mobile", "harmony_pc"):
            continue

        device_items = devices.get(device_type, [])
        device_sns = {
            item.get("udid") if isinstance(item, dict) else item
            for item in device_items
            if isinstance(item, (dict, str))
        }
        if machine.get("device_sn") in device_sns:
            _get_reported_namespace(worker_data, device_type, machine["device_sn"])


class EnvMachineScheduler:
    """
    执行机定时任务管理器

    功能：
    1. 离线检测任务：周期性检测 sync_time 超时的机器
    2. 超时释放检测：周期性检测 last_keepusing_time 超时的 using 状态机器
    """

    OFFLINE_CHECK_JOB_ID = "env_machine_offline_check"  # 离线检测任务 ID
    QUEUE_CLEANUP_JOB_ID = "env_machine_queue_cleanup"  # 队列清理任务 ID
    TIMEOUT_CHECK_JOB_ID = "env_machine_timeout_check"  # 超时释放检测任务 ID
    OFFLINE_THRESHOLD_MINUTES = 10  # 离线检测阈值（分钟）
    OFFLINE_CHECK_INTERVAL_MINUTES = 2  # 离线检测间隔（分钟）
    TIMEOUT_THRESHOLD_MINUTES = 2  # 超时释放阈值（分钟）
    UPGRADE_TIMEOUT_MINUTES = 30  # 升级超时时间（分钟）
    QUEUE_CLEANUP_INTERVAL_HOURS = 24  # 队列清理间隔（小时）

    @classmethod
    def _get_scheduler(cls):
        """获取调度器实例"""
        return scheduler_service.get_scheduler()


async def check_timeout_machines(job_code: str = None, **kwargs) -> int:
    """
    使用超时检测任务

    检测 last_keepusing_time 超过 2 分钟的 using 状态机器，自动释放

    Args:
        job_code: 任务编码（由调度器自动传入）
        **kwargs: 其他参数

    Returns:
        int: 释放的机器数量
    """
    logger.info(f"[{job_code}] 执行使用超时检测任务")
    threshold = datetime.now() - timedelta(minutes=EnvMachineScheduler.TIMEOUT_THRESHOLD_MINUTES)

    async with AsyncSessionLocal() as db:
        # 查询 last_keepusing_time 超过阈值的 using 状态机器
        stmt = select(EnvMachine).where(
            EnvMachine.status == "using",
            EnvMachine.last_keepusing_time < threshold,
            EnvMachine.is_deleted == False,  # noqa: E712
        )
        result = await db.execute(stmt)
        machines = result.scalars().all()

        if not machines:
            logger.debug("未检测到超时的使用机器")
            return 0

        machine_ids = []

        # 批量释放机器
        from core.env_machine.pool_manager import EnvPoolManager
        for machine in machines:
            success, error = await EnvPoolManager.release_machine(
                db, str(machine.id), machine.namespace, source="timeout_release"
            )
            if success:
                machine_ids.append(str(machine.id))
                logger.info(f"超时释放机器: {machine.id}")
            else:
                logger.error(f"超时释放机器失败: {machine.id}, error={error}")

        release_count = len(machine_ids)
        logger.info(f"使用超时检测完成，共释放 {release_count} 台机器")
        return release_count


async def _timeout_check_job_wrapper():
    """超时释放检测任务包装函数"""
    try:
        await check_timeout_machines()
    except Exception as e:
        logger.error(f"超时释放检测任务执行失败: {str(e)}")


async def _probe_worker_alive(machine: EnvMachine) -> tuple[bool, Optional[str]]:
    """
    探测 Worker 的 /worker_devices 接口是否可达

    Returns:
        tuple[bool, Optional[str]]: (是否可达, Worker 上报的版本号)
    """
    url = f"http://{machine.ip}:{machine.port}/worker_devices"
    try:
        async with httpx.AsyncClient(timeout=5.0, trust_env=False, verify=False) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                logger.warning(
                    f"Worker 探测返回异常状态码: ip={machine.ip}, status={resp.status_code}"
                )
                return False, None
            data = resp.json()
            return True, data.get("version")
    except Exception as e:
        logger.warning(f"Worker 探测失败: ip={machine.ip}, error={type(e).__name__}")
        return False, None


async def check_offline_machines(job_code: str = None, **kwargs) -> int:
    """
    离线检测任务

    检查 sync_time 超过 10 分钟的机器，标记为 offline
    同时回收 upgrading 状态超时 30 分钟的机器：Worker 不可达时标记为 offline，
    Worker 可达时恢复为 online，避免升级失败后状态一直停留在 upgrading

    Args:
        job_code: 任务编码（由调度器自动传入）
        **kwargs: 其他参数

    Returns:
        int: 检测到的离线机器数量
    """
    logger.info(f"[{job_code}] 执行离线检测任务")
    threshold = datetime.now() - timedelta(minutes=EnvMachineScheduler.OFFLINE_THRESHOLD_MINUTES)
    upgrade_threshold = datetime.now() - timedelta(minutes=EnvMachineScheduler.UPGRADE_TIMEOUT_MINUTES)

    async with AsyncSessionLocal() as db:
        # using 表示仍有申请占用，只能由释放接口或保活超时结束；
        # 离线检测不能把占用状态改成 offline。
        # 排除 Linux 设备：Linux 设备没有心跳机制，不参与离线检测
        stmt = select(EnvMachine).where(
            EnvMachine.sync_time < threshold,
            EnvMachine.status == "online",
            EnvMachine.is_deleted == False,  # noqa: E712
            EnvMachine.is_virtual.is_(False),
            EnvMachine.device_type != 'linux',  # 排除 Linux 设备
        )
        result = await db.execute(stmt)
        machines = result.scalars().all()

        # 查询 upgrading 状态超时的机器
        # 排除 Linux 设备：Linux 设备不支持升级操作
        upgrade_stmt = select(EnvMachine).where(
            EnvMachine.sync_time < upgrade_threshold,
            EnvMachine.status == "upgrading",
            EnvMachine.is_deleted == False,  # noqa: E712
            EnvMachine.is_virtual.is_(False),
            EnvMachine.device_type != 'linux',  # 排除 Linux 设备
        )
        upgrade_result = await db.execute(upgrade_stmt)
        upgrading_machines = upgrade_result.scalars().all()

        if not machines and not upgrading_machines:
            logger.debug("未检测到离线机器")
            return 0

        from core.env_machine.state_service import MachineStateService
        from core.env_machine.pool_manager import EnvPoolManager

        offline_count = 0

        # 锁住对应机器池并重新读取状态，避免离线检测覆盖刚完成的申请。
        for snapshot in machines:
            async with EnvLockManager.env_locks_or_raise({snapshot.namespace}):
                current_result = await db.execute(
                    select(EnvMachine)
                    .where(EnvMachine.id == snapshot.id)
                    .execution_options(populate_existing=True)
                )
                machine = current_result.scalar_one_or_none()
                if (
                    machine is None
                    or machine.status != "online"
                    or machine.sync_time >= threshold
                ):
                    continue
                await MachineStateService.transition(
                    db,
                    machine,
                    "offline",
                    source="offline_check",
                    sync_cache=False,
                )
                await db.commit()
                await EnvPoolManager.sync_machine_to_cache(machine)
                offline_count += 1
                logger.info(f"机器 {machine.id} 已标记为离线")

        # 处理 upgrading 状态超时的机器：先探测 Worker 是否存活再定状态。
        # Worker 不可达时置 offline；可达时结束超时升级状态并恢复 online。
        from core.env_machine.upgrade_service import WorkerUpgradeConfigService

        for snapshot in upgrading_machines:
            alive, reported_version = await _probe_worker_alive(snapshot)
            async with EnvLockManager.env_locks_or_raise({snapshot.namespace}):
                current_result = await db.execute(
                    select(EnvMachine)
                    .where(EnvMachine.id == snapshot.id)
                    .execution_options(populate_existing=True)
                )
                machine = current_result.scalar_one_or_none()
                if (
                    machine is None
                    or machine.status != "upgrading"
                    or machine.sync_time >= upgrade_threshold
                ):
                    continue
                if not alive:
                    await MachineStateService.transition(
                        db,
                        machine,
                        "offline",
                        source="offline_check_upgrade_timeout",
                        sync_cache=False,
                    )
                    await db.commit()
                    await EnvPoolManager.sync_machine_to_cache(machine)
                    offline_count += 1
                    logger.warning(
                        f"升级超时且 Worker 不可达，置为离线: machine_id={machine.id}, ip={machine.ip}"
                    )
                    continue

                config = await WorkerUpgradeConfigService.get_by_device_type(
                    db, machine.device_type
                )
                if config and reported_version and compare_versions(reported_version, config.version) < 0:
                    # 已超过升级超时仍未达到目标版本，按升级失败收敛状态，允许后续重试。
                    logger.warning(
                        f"升级超时且 Worker 仍可达但版本未到位，恢复在线: machine_id={machine.id}, "
                        f"ip={machine.ip}, reported_version={reported_version}, target_version={config.version}"
                    )
                else:
                    logger.info(
                        f"升级超时且 Worker 仍可达，恢复在线: machine_id={machine.id}, ip={machine.ip}"
                    )

                machine.sync_time = datetime.now()
                if reported_version:
                    machine.version = reported_version
                await MachineStateService.transition(
                    db,
                    machine,
                    "online",
                    source="upgrade_timeout_recovery",
                    sync_cache=False,
                )
                await db.commit()
                await EnvPoolManager.sync_machine_to_cache(machine)

        logger.info(f"离线检测完成，共标记 {offline_count} 台机器为离线")
        return offline_count


async def _offline_check_job_wrapper():
    """离线检测任务包装函数"""
    try:
        await check_offline_machines()
    except Exception as e:
        logger.error(f"离线检测任务执行失败: {str(e)}")


async def cleanup_upgrade_queue(job_code: str = None, **kwargs) -> dict:
    """
    升级队列清理任务

    清理工作：
    1. 清理 7 天前的 completed / failed 记录
    2. 标记超时 24 小时的 waiting 为 failed

    Args:
        job_code: 任务编码（由调度器自动传入）
        **kwargs: 其他参数

    Returns:
        dict: 清理结果统计
    """
    logger.info(f"[{job_code}] 执行升级队列清理任务")

    async with AsyncSessionLocal() as db:
        # 延迟导入避免循环依赖
        from core.env_machine.upgrade_service import WorkerUpgradeQueueService

        # 清理 7 天前的 completed 记录
        completed_count = await WorkerUpgradeQueueService.cleanup_completed(db, days=7)
        if completed_count > 0:
            logger.info(f"已清理 {completed_count} 条已完成的升级记录")

        # 标记超时 30 分钟的 processing 为 failed（下发过程中异常）
        processing_timeout_count = await WorkerUpgradeQueueService.mark_timeout_processing(db, minutes=30)
        if processing_timeout_count > 0:
            logger.warning(f"已标记 {processing_timeout_count} 条 processing 状态超时的升级记录为失败")

        # 标记超时 24 小时的 waiting 为 failed
        timeout_count = await WorkerUpgradeQueueService.mark_timeout_waiting(db, hours=24)
        if timeout_count > 0:
            logger.warning(f"已标记 {timeout_count} 条超时等待的升级记录为失败")

        # 清理 7 天前的 failed 记录（与 completed 同保留期，避免失败记录一直堆在队列里）
        failed_count = await WorkerUpgradeQueueService.cleanup_failed(db, days=7)
        if failed_count > 0:
            logger.info(f"已清理 {failed_count} 条失败的升级记录")

        logger.info(f"队列清理完成，清理 {completed_count} 条完成记录、{failed_count} 条失败记录，标记 {processing_timeout_count} 条 processing 超时记录，标记 {timeout_count} 条 waiting 超时记录")
        return {
            "completed_cleaned": completed_count,
            "failed_cleaned": failed_count,
            "processing_timeout_marked": processing_timeout_count,
            "waiting_timeout_marked": timeout_count,
        }


async def _queue_cleanup_job_wrapper():
    """队列清理任务包装函数"""
    try:
        await cleanup_upgrade_queue()
    except Exception as e:
        logger.error(f"队列清理任务执行失败: {str(e)}")


async def setup_env_machine_scheduler() -> bool:
    """
    设置执行机定时任务

    - 注册离线检测周期任务
    - 注册队列清理周期任务

    Returns:
        bool: 是否设置成功
    """
    logger.info("开始设置执行机定时任务...")

    scheduler = scheduler_service.get_scheduler()
    if not scheduler:
        logger.warning("调度器未初始化，无法设置执行机定时任务")
        return False

    logger.info(f"调度器获取成功: {scheduler}")

    try:
        # 注册离线检测任务
        offline_job_id = EnvMachineScheduler.OFFLINE_CHECK_JOB_ID
        logger.info(f"正在注册离线检测任务函数: {offline_job_id}")
        await scheduler.configure_task(offline_job_id, func=_offline_check_job_wrapper)
        logger.info(f"任务函数注册成功: {offline_job_id}")

        # 添加离线检测周期调度（每 2 分钟执行一次）
        logger.info(f"正在添加离线检测周期调度，间隔: {EnvMachineScheduler.OFFLINE_CHECK_INTERVAL_MINUTES} 分钟")
        await scheduler.add_schedule(
            func_or_task_id=offline_job_id,
            trigger=IntervalTrigger(minutes=EnvMachineScheduler.OFFLINE_CHECK_INTERVAL_MINUTES),
            id=offline_job_id,
        )
        logger.info(f"离线检测任务已启动，间隔: {EnvMachineScheduler.OFFLINE_CHECK_INTERVAL_MINUTES} 分钟")

        # 注册队列清理任务
        cleanup_job_id = EnvMachineScheduler.QUEUE_CLEANUP_JOB_ID
        logger.info(f"正在注册队列清理任务函数: {cleanup_job_id}")
        await scheduler.configure_task(cleanup_job_id, func=_queue_cleanup_job_wrapper)
        logger.info(f"任务函数注册成功: {cleanup_job_id}")

        # 添加队列清理周期调度（每 24 小时执行一次）
        logger.info(f"正在添加队列清理周期调度，间隔: {EnvMachineScheduler.QUEUE_CLEANUP_INTERVAL_HOURS} 小时")
        await scheduler.add_schedule(
            func_or_task_id=cleanup_job_id,
            trigger=IntervalTrigger(hours=EnvMachineScheduler.QUEUE_CLEANUP_INTERVAL_HOURS),
            id=cleanup_job_id,
        )
        logger.info(f"队列清理任务已启动，间隔: {EnvMachineScheduler.QUEUE_CLEANUP_INTERVAL_HOURS} 小时")

        return True
    except Exception as e:
        logger.error(f"设置执行机定时任务失败: {str(e)}", exc_info=True)
        return False


async def reset_using_machines() -> int:
    """
    重置所有 using 状态的机器为 online

    服务重启后，所有正在使用的机器应该恢复为在线状态，
    因为之前的任务已经丢失。

    Returns:
        int: 重置的机器数量
    """
    from app.database import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        # 批量更新 using -> online
        stmt = (
            update(EnvMachine)
            .where(EnvMachine.status == "using")
            .values(status="online", last_keepusing_time=None)
        )
        result = await db.execute(stmt)
        await db.commit()

        count = result.rowcount
        if count > 0:
            logger.info(f"已重置 {count} 台 using 状态的机器为 online")
        return count


async def _check_single_worker(
    client: httpx.AsyncClient,
    worker_key: str,
    worker_machines: List[dict],
) -> tuple[str, List[dict], bool, Optional[Dict]]:
    """
    检查单个 Worker 的状态

    Args:
        client: HTTP 客户端
        worker_key: Worker 标识 (ip:port)
        worker_machines: 该 Worker 下的所有机器快照 dict（id/ip/port/device_type/device_sn）

    Returns:
        tuple: (worker_key, worker_machines, success, response_data)
    """
    ip = worker_machines[0]["ip"]
    port = worker_machines[0]["port"]
    url = f"http://{ip}:{port}/worker_devices"

    try:
        resp = await client.get(url)
        if resp.status_code == 200:
            data = resp.json()
            _validate_worker_namespace_payload(data, worker_machines)
            return (worker_key, worker_machines, True, data)
        else:
            logger.warning(f"Worker {worker_key} 返回异常状态码: {resp.status_code}")
            return (worker_key, worker_machines, False, None)

    except (httpx.ConnectError, httpx.TimeoutException) as e:
        logger.warning(f"Worker {worker_key} 连接失败: {type(e).__name__}")
        return (worker_key, worker_machines, False, None)

    except ValueError as e:
        logger.warning(f"Worker {worker_key} namespace 映射无效: {e}")
        return (worker_key, worker_machines, False, None)

    except Exception as e:
        logger.error(f"Worker {worker_key} 访问异常: {str(e)}")
        return (worker_key, worker_machines, False, None)


async def reload_machine_status_after_restart() -> Dict:
    """
    服务重启后重载机器状态

    延迟10秒后执行，遍历所有机器，主动访问每台设备的/worker_devices接口验证状态。
    - 访问成功：更新设备状态为 online，刷新缓存
    - 访问失败：更新设备状态为 offline，从缓存移除

    限流策略：每次最多请求10个 Worker，成功后才继续请求下一批。
    会话策略：先用短连接做只读快照，然后每批独立短 session 落库即提交——
    单批失败不影响其他批次成果，也不再长时间占用数据库连接。

    Returns:
        Dict: 重载结果统计 {"online_count": N, "offline_count": M, "total": T}
    """
    logger.info("开始执行重启后机器状态重载...")

    # 延迟导入避免循环依赖
    from core.env_machine.pool_manager import EnvPoolManager
    from core.env_machine.state_service import MachineStateService

    # 等待10秒，让服务完全启动
    await asyncio.sleep(10)

    # 第一步：只读快照，立即释放连接
    async with AsyncSessionLocal() as db:
        # 查询所有机器（不包括已删除的、虚拟设备和 Linux 设备）
        # Linux 设备没有 worker，不支持重载操作
        stmt = select(EnvMachine).where(
            EnvMachine.is_deleted == False,  # noqa: E712
            EnvMachine.is_virtual.is_(False),
            EnvMachine.device_type != 'linux',  # 排除 Linux 设备
        )
        result = await db.execute(stmt)
        machine_snapshot = [
            {
                "id": str(m.id),
                "ip": m.ip,
                "port": m.port,
                "device_type": m.device_type,
                "device_sn": m.device_sn,
            }
            for m in result.scalars().all()
        ]

    total_machines = len(machine_snapshot)
    if not machine_snapshot:
        logger.info("没有机器需要重载")
        return {"online_count": 0, "offline_count": 0, "total": 0}

    # 按 IP+Port 分组（避免重复请求同一台 Worker）
    worker_groups: Dict[str, List[dict]] = {}
    for snapshot in machine_snapshot:
        key = f"{snapshot['ip']}:{snapshot['port']}"
        worker_groups.setdefault(key, []).append(snapshot)

    online_count = 0
    offline_count = 0

    logger.info(f"准备重载 {total_machines} 台机器，涉及 {len(worker_groups)} 个 Worker")

    # 限流策略：每次最多请求10个 Worker
    BATCH_SIZE = 10
    worker_items = list(worker_groups.items())
    total_batches = (len(worker_items) + BATCH_SIZE - 1) // BATCH_SIZE

    async with httpx.AsyncClient(timeout=5.0, trust_env=False, verify=False) as client:
        for batch_idx in range(total_batches):
            start_idx = batch_idx * BATCH_SIZE
            end_idx = min(start_idx + BATCH_SIZE, len(worker_items))
            batch_items = worker_items[start_idx:end_idx]

            logger.info(f"正在处理第 {batch_idx + 1}/{total_batches} 批 Worker，共 {len(batch_items)} 个")

            # 创建当前批次的并发任务
            tasks = [
                _check_single_worker(client, worker_key, worker_machines)
                for worker_key, worker_machines in batch_items
            ]
            results = await asyncio.gather(*tasks)

            now = datetime.now()

            # 每批独立短 session；串行化注册和相关机器池，避免重载覆盖并发申请。
            async with AsyncSessionLocal() as db:
                batch_ids = [s["id"] for _, group in batch_items for s in group]
                async with EnvLockManager.env_registration_lock_or_raise():
                    rows = await db.execute(
                        select(EnvMachine).where(EnvMachine.id.in_(batch_ids))
                    )
                    namespaces = {
                        machine.namespace
                        for machine in rows.scalars().all()
                        if machine.namespace
                    }
                    for _, worker_machines, success, data in results:
                        if not success or not data:
                            continue
                        devices = data.get("devices", {})
                        for snapshot in worker_machines:
                            device_type = snapshot["device_type"]
                            if device_type in ("windows", "mac"):
                                namespaces.add(
                                    _get_reported_namespace(data, device_type)
                                )
                            elif device_type in (
                                "android", "ios", "harmony_mobile", "harmony_pc"
                            ):
                                device_items = devices.get(device_type, [])
                                device_sns = {
                                    item.get("udid") if isinstance(item, dict) else item
                                    for item in device_items
                                    if isinstance(item, (dict, str))
                                }
                                if snapshot["device_sn"] in device_sns:
                                    namespaces.add(
                                        _get_reported_namespace(
                                            data,
                                            device_type,
                                            snapshot["device_sn"],
                                        )
                                    )

                    async with EnvLockManager.env_locks_or_raise(namespaces):
                        # 锁后重读，避免探测期间刚申请的 using 被启动重载覆盖。
                        rows = await db.execute(
                            select(EnvMachine)
                            .where(EnvMachine.id.in_(batch_ids))
                            .execution_options(populate_existing=True)
                        )
                        machines_by_id = {
                            str(machine.id): machine
                            for machine in rows.scalars().all()
                        }
                        machines_to_sync = {}
                        cache_removals = set()

                        for worker_key, worker_machines, success, data in results:
                            devices = data.get("devices", {}) if success and data else {}
                            version = data.get("version") if success and data else None
                            config_version = data.get("config_version") if success and data else None

                            for snapshot in worker_machines:
                                machine = machines_by_id.get(snapshot["id"])
                                if machine is None:
                                    continue

                                device_type = snapshot["device_type"]
                                if device_type not in (
                                    "windows",
                                    "mac",
                                    "android",
                                    "ios",
                                    "harmony_mobile",
                                    "harmony_pc",
                                ):
                                    continue
                                device_present = bool(success and data)
                                if device_present and device_type in (
                                    "android", "ios", "harmony_mobile", "harmony_pc"
                                ):
                                    # 移动设备还需确认 SN 仍出现在 Worker 上报列表中。
                                    device_items = devices.get(device_type, [])
                                    device_sns = [
                                        item.get("udid") if isinstance(item, dict) else item
                                        for item in device_items
                                        if isinstance(item, (dict, str))
                                    ]
                                    device_present = machine.device_sn in device_sns

                                if device_present:
                                    machine.sync_time = now
                                    if version:
                                        machine.version = version
                                    if config_version:
                                        machine.config_version = config_version
                                    reported_namespace = _get_reported_namespace(
                                        data,
                                        device_type,
                                        machine.device_sn
                                        if device_type in (
                                            "android", "ios", "harmony_mobile", "harmony_pc"
                                        )
                                        else None,
                                    )
                                    if reported_namespace != machine.namespace:
                                        cache_removals.add(
                                            (str(machine.id), machine.namespace)
                                        )
                                        machine.namespace = reported_namespace
                                    if machine.status != "using":
                                        await MachineStateService.transition(
                                            db,
                                            machine,
                                            "online",
                                            source="reload_after_restart",
                                            sync_cache=False,
                                        )
                                    # using 表示申请仍占用，只刷新心跳，不释放状态。
                                    online_count += 1
                                elif machine.status != "using":
                                    await MachineStateService.transition(
                                        db,
                                        machine,
                                        "offline",
                                        source="reload_after_restart",
                                        sync_cache=False,
                                    )
                                    offline_count += 1

                                machines_to_sync[str(machine.id)] = machine

                            logger.info(
                                f"Worker {worker_key} 状态重载完成，设备数={len(worker_machines)}"
                            )

                        # DB 是最终状态来源；提交成功后再按最终状态刷新 Redis。
                        await db.commit()
                        for machine_id, old_namespace in cache_removals:
                            await EnvPoolManager.remove_machine_from_cache(
                                machine_id, old_namespace
                            )
                        for machine in machines_to_sync.values():
                            await EnvPoolManager.sync_machine_to_cache(machine)

            # 当前批次处理完成后，继续下一批
            logger.info(f"第 {batch_idx + 1}/{total_batches} 批处理完成")

    result = {
        "online_count": online_count,
        "offline_count": offline_count,
        "total": total_machines,
    }
    logger.info(f"重启后机器状态重载完成: online={online_count}, offline={offline_count}, total={total_machines}")

    return result
