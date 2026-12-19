#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Author: 臧成龙
@Contact: 939589097@qq.com
@Time: 2025-03-25
@File: pool_manager.py
@Desc: 执行机池缓存管理器 - Redis 缓存操作和机器分配逻辑
"""
import asyncio
import json
import re
import time
from datetime import datetime, timedelta
from typing import Optional

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.env_machine.lock_manager import EnvLockManager, LockAcquireError
from core.env_machine.extra_message import get_tag_config
from core.env_machine.model import EnvMachine
from core.env_machine.log_service import EnvMachineLogService
from core.env_machine.log_schema import EnvMachineLogCreate, EnvMachineLogUpdate
from utils.logging_config import get_logger
from utils.redis import RedisClient, cache

logger = get_logger("env_machine")


class EnvPoolManager:
    """
    执行机池缓存管理器

    负责管理机器池的 Redis 缓存，包括：
    - 服务启动时加载机器池
    - 注册时同步机器状态到缓存
    - 申请时分配机器并更新缓存
    - 释放时将机器重新加入缓存

    缓存设计：
    - Key: env_pool:{namespace}
    - Type: Hash
    - Field: machine_id
    - Value: JSON 字符串

    特殊规则：
    - manual namespace 不加入缓存
    - 只缓存 status=online 且 available=true 的机器
    - public namespace 机器可被其他 namespace 借用
    """

    POOL_PREFIX = "env_pool:"  # 机器池缓存前缀
    MANUAL_NAMESPACE = "manual"  # 不加入缓存的 namespace
    PUBLIC_NAMESPACE = "public"  # 公共机器池

    # 标签允许的前缀列表
    ALLOWED_TAG_PREFIXES = (
        "windows", "web", "android", "ios", "mac", "harmony_mobile",
        "harmony_pc", "api"
    )

    @classmethod
    def validate_single_tag(cls, tag: str) -> tuple[bool, str]:
        """
        校验单个标签格式

        规则：
        - 必须小写
        - 前缀必须是允许列表之一：windows/web/android/ios/mac
        - 下划线后必须有内容（不能以 _ 结尾）

        Args:
            tag: 单个标签字符串

        Returns:
            tuple: (是否合法, 错误信息)
        """
        if not tag:
            return False, "标签不能为空"

        if not tag.islower():
            return False, "标签必须小写"

        prefix = next(
            (item for item in cls.ALLOWED_TAG_PREFIXES
             if tag == item or tag.startswith(f"{item}_")),
            None,
        )
        if prefix is None:
            return False, f"标签前缀必须是 {cls.ALLOWED_TAG_PREFIXES} 之一"

        # 检查下划线后是否有内容
        if "_" in tag:
            suffix = tag.split("_", 1)[1]
            if not suffix:
                return False, "标签下划线后必须有内容"

        return True, ""

    @classmethod
    def validate_mark_field(cls, mark: Optional[str]) -> tuple[bool, str]:
        """
        校验 mark 字段（多个标签用逗号分隔）

        支持英文逗号、中文逗号、顿号作为分隔符

        Args:
            mark: 标签字符串，如 "windows,web" 或 "windows，web" 或 "windows、web"

        Returns:
            tuple: (是否合法, 错误信息)
        """
        if not mark:
            return True, ""  # 空 mark 是允许的

        # 支持多种分隔符：英文逗号、中文逗号、顿号
        tags = [t.strip() for t in re.split(r'[,,、]', mark)]
        for tag in tags:
            if not tag:
                continue
            is_valid, error_msg = cls.validate_single_tag(tag)
            if not is_valid:
                return False, f"标签 '{tag}' 不合法：{error_msg}"

        return True, ""

    @classmethod
    def _get_pool_hierarchy(cls, namespace: str) -> list[str]:
        """
        获取 namespace 的机器池查找顺序

        Args:
            namespace: 申请的命名空间

        Returns:
            list: 查找顺序列表 [私有池, 项目公共池(可选), 全局公共池(可选)]
        """
        pools = [namespace]  # Level 1: 私有池

        # 特殊 namespace 处理
        # manual 和 *_manual 都不参与申请（手动分配的机器池）
        if namespace == cls.MANUAL_NAMESPACE or namespace.endswith("_manual"):
            return []

        if namespace == cls.PUBLIC_NAMESPACE or namespace.endswith("_public"):
            return pools  # public 和 xxx_public 只查自己池

        # Level 2: 项目公共池（前缀匹配）
        prefix = namespace.split("_")[0]
        project_public = f"{prefix}_public"
        if project_public != namespace:
            pools.append(project_public)

        # Level 3: 全局公共池
        pools.append(cls.PUBLIC_NAMESPACE)  # "public"

        return pools

    @classmethod
    def _get_pool_key(cls, namespace: str) -> str:
        """获取机器池的 Redis key"""
        return cache._make_key(cls.POOL_PREFIX + namespace)

    @classmethod
    def _machine_to_cache_value(cls, machine: EnvMachine) -> str:
        """将机器对象转换为缓存 JSON 字符串"""
        return json.dumps(machine.to_cache_dict(), ensure_ascii=False, default=str)

    @classmethod
    async def _get_redis_client(cls) -> Redis:
        """获取 Redis 客户端"""
        return await RedisClient.get_client()

    @classmethod
    async def load_machine_pool(cls, db: AsyncSession) -> None:
        """
        服务启动时按数据库完整重建机器池 Redis 缓存

        先锁住注册流程和涉及的机器池，避免重建期间申请/注册并发修改缓存；
        再用数据库中 online 且启用的机器替换旧缓存，清除上次运行留下的失效条目。

        Args:
            db: 数据库会话
        """
        client = await cls._get_redis_client()
        pool_key_prefix = cache._make_key(cls.POOL_PREFIX)

        async def discover_namespaces() -> set[str]:
            namespace_result = await db.execute(
                select(EnvMachine.namespace).where(EnvMachine.namespace.is_not(None)).distinct()
            )
            namespaces = {name for name in namespace_result.scalars().all() if name}
            async for key in client.scan_iter(match=f"{pool_key_prefix}*"):
                if key.startswith(pool_key_prefix):
                    namespace = key[len(pool_key_prefix):]
                    if namespace:
                        namespaces.add(namespace)
            return namespaces

        # 先拿注册锁，再锁住所有已知机器池。锁到位后重新检查命名空间集合，
        # 防止锁列表生成期间恰好注册出一个新 namespace。
        lock_wait_deadline = time.monotonic() + EnvLockManager.LOCK_TTL + 35
        while True:
            namespaces = await discover_namespaces()
            pool_lock_keys = {
                lock_key
                for namespace in namespaces
                for lock_key in EnvLockManager._get_required_locks(namespace)
            }
            requested_locks = [EnvLockManager.REGISTRATION_LOCK_KEY, *pool_lock_keys]
            acquired, holder_id, acquired_locks = await EnvLockManager.acquire_lock_keys(
                requested_locks
            )
            if not acquired:
                if time.monotonic() >= lock_wait_deadline:
                    raise LockAcquireError("重建设备池缓存时获取 Redis 锁超时")
                # 异常退出的旧进程无法主动释放锁，等待其 TTL 到期后再重试。
                await asyncio.sleep(1)
                continue

            current_namespaces = await discover_namespaces()
            current_pool_lock_keys = {
                lock_key
                for namespace in current_namespaces
                for lock_key in EnvLockManager._get_required_locks(namespace)
            }
            if current_pool_lock_keys.issubset(pool_lock_keys):
                break

            await EnvLockManager.release_env_locks(holder_id, acquired_locks)

        async with EnvLockManager._hold_locks(acquired_locks, holder_id):
            # 锁持有期间重新读取 DB，确保快照不会覆盖申请或释放的结果。
            stmt = select(EnvMachine).where(
                EnvMachine.status == "online",
                EnvMachine.available.is_(True),
                EnvMachine.is_deleted.is_(False),
                EnvMachine.namespace != cls.MANUAL_NAMESPACE,
            )
            result = await db.execute(stmt)
            machines = result.scalars().all()

            # 按 namespace 分组
            namespace_machines: dict[str, dict[str, str]] = {}
            for machine in machines:
                ns = machine.namespace
                if ns not in namespace_machines:
                    namespace_machines[ns] = {}
                namespace_machines[ns][str(machine.id)] = cls._machine_to_cache_value(machine)

            # 一次 Redis 事务替换全部池，避免先清空后逐池写入时暴露半成品缓存。
            old_pool_keys = []
            async for key in client.scan_iter(match=f"{pool_key_prefix}*"):
                old_pool_keys.append(key)
            pipe = client.pipeline(transaction=True)
            for key in old_pool_keys:
                pipe.delete(key)
            for namespace, machine_data in namespace_machines.items():
                if machine_data:
                    pipe.hset(cls._get_pool_key(namespace), mapping=machine_data)
            await pipe.execute()

        logger.info(f"执行机池加载完成 | 机器数: {len(machines)}")

    @classmethod
    async def sync_machine_to_cache(cls, machine: EnvMachine) -> None:
        """
        同步单个机器状态到 Redis 缓存

        - available=true 且 status=online 且 namespace!=manual：加入缓存
        - 否则：从缓存移除

        Args:
            machine: 机器对象
        """
        # manual namespace 不加入缓存
        if machine.namespace == cls.MANUAL_NAMESPACE:
            return

        client = await cls._get_redis_client()
        pool_key = cls._get_pool_key(machine.namespace)

        # 判断是否应该加入缓存
        should_cache = (
            machine.available is True
            and machine.status == "online"
            and machine.is_deleted is False
        )

        if should_cache:
            # 加入缓存
            await client.hset(pool_key, str(machine.id), cls._machine_to_cache_value(machine))
            # 缓存变化日志：机器加入池
            logger.info(
                f"[CACHE_ADD] 机器加入缓存池 | "
                f"machine_id={machine.id} | ip={machine.ip} | "
                f"namespace={machine.namespace} | pool_key={pool_key} | "
                f"status={machine.status} | available={machine.available} | "
                f"device_type={machine.device_type} | mark={machine.mark}"
            )
        else:
            # 从缓存移除
            await client.hdel(pool_key, str(machine.id))
            # 缓存变化日志：机器移出池
            logger.info(
                f"[CACHE_DEL] 机器移出缓存池 | "
                f"machine_id={machine.id} | ip={machine.ip} | "
                f"namespace={machine.namespace} | pool_key={pool_key} | "
                f"status={machine.status} | available={machine.available} | "
                f"device_type={machine.device_type} | mark={machine.mark}"
            )

    @classmethod
    async def remove_machine_from_cache(cls, machine_id: str, namespace: str) -> None:
        """
        从缓存中移除机器

        Args:
            machine_id: 机器ID
            namespace: 机器分类
        """
        if namespace == cls.MANUAL_NAMESPACE:
            return

        client = await cls._get_redis_client()
        pool_key = cls._get_pool_key(namespace)
        await client.hdel(pool_key, machine_id)
        # 缓存变化日志：机器移出池（按ID）
        logger.info(
            f"[CACHE_DEL_BY_ID] 机器移出缓存池 | "
            f"machine_id={machine_id} | namespace={namespace} | pool_key={pool_key}"
        )

    @classmethod
    async def get_pool_machines(cls, namespace: str) -> dict[str, dict]:
        """
        获取指定 namespace 机器池中的所有机器

        Args:
            namespace: 机器分类

        Returns:
            dict: {machine_id: machine_data_dict, ...}
        """
        client = await cls._get_redis_client()
        pool_key = cls._get_pool_key(namespace)
        data = await client.hgetall(pool_key)

        result = {}
        for machine_id, value in data.items():
            try:
                result[machine_id] = json.loads(value)
            except (json.JSONDecodeError, TypeError) as e:
                logger.debug(f"Failed to decode cached machine data: {e}")
                continue

        return result

    @classmethod
    def _match_tag(cls, mark: Optional[str], request_tag: str) -> bool:
        """
        检查机器标签是否匹配申请标签

        申请标签需完全匹配机器 mark 字段中的某一个标签
        支持多种分隔符：英文逗号、中文逗号、顿号

        Args:
            mark: 机器标签字符串（如 "windows,web" 或 "windows、web"）
            request_tag: 申请的标签

        Returns:
            bool: 是否匹配
        """
        if not mark:
            return False

        tags = [t.strip() for t in re.split(r'[,,、]', mark)]
        return request_tag in tags

    @classmethod
    def _merge_extra_message(
        cls,
        machine_data: dict,
        request_tag: str
    ) -> dict:
        """
        合并机器信息和扩展信息

        基础字段：id, ip, port, device_type, device_sn
        扩展字段：从 extra_message 中申请标签对应的配置取所有字段合并到响应；
        多个标签共用一份配置时（key 为逗号分隔的标签），按 key 里的标签匹配

        注意：返回的 device_type 是从申请标签提取的前缀，
        例如申请 web_browser 标签时返回 device_type: web

        Args:
            machine_data: 机器缓存数据
            request_tag: 申请的标签

        Returns:
            dict: 合并后的分配信息
        """
        # 从申请标签提取 device_type（取前缀）
        device_type = cls._device_type_from_tag(request_tag)

        # 判断是否为虚拟设备
        is_virtual = machine_data.get("is_virtual", False)

        # 基础字段
        result = {
            "id": machine_data.get("id"),
            "ip": machine_data.get("ip"),
            "device_type": device_type,  # 使用标签前缀（用于响应给调用方）
        }

        # 真实设备需要额外字段
        if not is_virtual:
            result["port"] = machine_data.get("port")
            result["device_sn"] = machine_data.get("device_sn")

        # 合并扩展信息（账号配置）
        tag_extra = get_tag_config(machine_data.get("extra_message"), request_tag)
        if tag_extra:
            result.update(tag_extra)

        return result

    @classmethod
    def _device_type_from_tag(cls, request_tag: str) -> str:
        """从申请标签提取平台类型，鸿蒙类型保留完整名称。"""
        for device_type in ("harmony_mobile", "harmony_pc"):
            if request_tag == device_type or request_tag.startswith(f"{device_type}_"):
                return device_type
        return request_tag.split("_")[0]

    @classmethod
    def _is_mobile_device(cls, device_type: str) -> bool:
        """判断是否按独立设备目标占用资源。"""
        return device_type in ("android", "ios", "harmony_mobile", "harmony_pc")

    @classmethod
    def _allocate_single(
        cls,
        machines: dict[str, dict],
        request_tag: str,
        occupied_ips: set[str],
        occupied_sns: set[str],
    ) -> Optional[dict]:
        """
        从指定机器池中分配一台机器

        Args:
            machines: 机器池数据
            request_tag: 申请的标签
            occupied_ips: 已占用的 IP 集合
            occupied_sns: 已占用的 SN 集合

        Returns:
            Optional[dict]: 分配成功返回机器信息，否则返回 None
        """
        # 宿主机（windows/mac）升级中的 IP，其挂载的移动/鸿蒙设备同样不可申请：
        # 设备执行要经宿主 Worker 的 HTTP 接口转发，Worker 升级重启窗口内必然失败
        upgrading_host_ips = {
            machine_data.get("ip")
            for machine_data in machines.values()
            if machine_data.get("device_type") in ("windows", "mac")
            and machine_data.get("status") == "upgrading"
        }

        for machine_id, machine_data in machines.items():
            # 检查状态和可用性（upgrading 非 online，宿主机自身在此被排除）
            if machine_data.get("status") != "online":
                continue
            if not machine_data.get("available"):
                continue

            # 排除升级中宿主机挂载的设备
            if machine_data.get("ip") in upgrading_host_ips:
                continue

            # 检查标签匹配
            if not cls._match_tag(machine_data.get("mark"), request_tag):
                continue

            device_type = machine_data.get("device_type")
            ip = machine_data.get("ip")
            device_sn = machine_data.get("device_sn")

            # 检查占用情况
            if cls._is_mobile_device(device_type):
                # 移动端按 device_sn 独立占用
                if device_sn and device_sn in occupied_sns:
                    continue
            else:
                # Windows/Mac 按 IP 占用
                if ip in occupied_ips:
                    continue

            # 分配成功，更新占用记录
            if cls._is_mobile_device(device_type):
                if device_sn:
                    occupied_sns.add(device_sn)
            else:
                occupied_ips.add(ip)

            # 合并扩展信息并返回
            return cls._merge_extra_message(machine_data, request_tag)

        return None

    @classmethod
    def _calculate_tag_scarcity(
        cls,
        candidate_pools: list[tuple[str, dict]],
        requests: dict[str, str],
    ) -> dict[str, int]:
        """
        计算每个申请标签的稀缺度（能匹配该标签的可用机器数量）

        稀缺度越低（匹配机器越少），优先级越高

        Args:
            candidate_pools: 候选机器池列表 [(namespace, machines_dict), ...]
            requests: 申请请求 {"userA": "web", "userB": "web_app", ...}

        Returns:
            dict: {标签: 可匹配机器数量}，数量越少越稀缺
        """
        scarcity = {}
        unique_tags = set(requests.values())

        for tag in unique_tags:
            matching_count = 0
            for pool_ns, machines in candidate_pools:
                for machine_data in machines.values():
                    # 检查是否匹配标签
                    if cls._match_tag(machine_data.get("mark"), tag):
                        matching_count += 1
            scarcity[tag] = matching_count

        return scarcity

    @classmethod
    async def allocate_machines(
        cls,
        db: AsyncSession,
        namespace: str,
        requests: dict[str, str],
        testcase_id: Optional[str] = None
    ) -> tuple[bool, dict[str, dict] | str]:
        """
        分配机器（稀缺优先策略）

        Args:
            db: 数据库会话
            namespace: 申请的命名空间
            requests: 申请请求 {"userA": "windows", "userB": "web"}
            testcase_id: 测试用例ID（可选）

        Returns:
            tuple: (是否成功, 成功时返回分配结果字典，失败时返回错误信息)
        """
        # 1. 参数校验：请求体不能为空
        if not requests:
            return False, "请求体不能为空"

        # 2. 获取分布式锁
        try:
            async with EnvLockManager.env_lock_or_raise(namespace):
                # 3. 获取查找顺序
                pool_hierarchy = cls._get_pool_hierarchy(namespace)

                if not pool_hierarchy:
                    return False, "namespace 不支持申请"

                # 4. 按顺序获取所有候选池
                candidate_pools: list[tuple[str, dict]] = []
                for pool_ns in pool_hierarchy:
                    machines = await cls.get_pool_machines(pool_ns)
                    candidate_pools.append((pool_ns, machines))

                # 5. 计算标签稀缺度，按稀缺优先排序申请
                scarcity = cls._calculate_tag_scarcity(candidate_pools, requests)
                sorted_requests = sorted(
                    requests.items(),
                    key=lambda x: scarcity.get(x[1], float('inf')),
                    reverse=False  # 稀缺度低的（匹配机器少的）先分配
                )

                # 6. 筛选可用机器
                # 记录已占用的 IP/SN，避免重复分配
                occupied_ips: set[str] = set()
                occupied_sns: set[str] = set()

                # 分配结果
                allocations: dict[str, dict] = {}
                # 需要更新数据库的机器ID列表
                allocated_machine_ids: list[str] = []

                # 7. 按稀缺优先顺序分配机器
                for user, request_tag in sorted_requests:
                    # 按池层级顺序查找
                    allocated = None
                    for pool_ns, machines in candidate_pools:
                        allocated = cls._allocate_single(
                            machines,
                            request_tag,
                            occupied_ips,
                            occupied_sns,
                        )
                        if allocated:
                            allocated["source_pool"] = pool_ns  # 记录来源池
                            break

                    if not allocated:
                        # 分配失败，记录失败日志
                        now = datetime.now()
                        await EnvMachineLogService.create_log(db, EnvMachineLogCreate(
                            namespace=namespace,
                            machine_id="",
                            ip=None,
                            device_type=cls._device_type_from_tag(request_tag),
                            device_sn=None,
                            mark=request_tag,
                            testcase_id=testcase_id,
                            action="apply",
                            result="fail",
                            fail_reason="env not enough",
                            apply_time=now
                        ))
                        await db.commit()
                        return False, "env not enough"

                    # 记录分配结果
                    allocations[user] = allocated
                    allocated_machine_ids.append(allocated["id"])
                    # 记录分配日志
                    logger.info(f"执行机分配 | 机器ID: {allocated['id']} | 用户: {user} | 标签: {request_tag} | 稀缺度: {scarcity.get(request_tag, 0)}")

                # 8. 分配成功，更新数据库
                now = datetime.now()

                # 8.1 删除同一 testcase_id 的失败记录（如果有）
                if testcase_id:
                    await EnvMachineLogService.delete_failed_logs_by_testcase_id(db, testcase_id)

                stmt = (
                    update(EnvMachine)
                    .where(
                        EnvMachine.id.in_(allocated_machine_ids),
                        EnvMachine.namespace.in_(pool_hierarchy),
                        EnvMachine.status == "online",
                        EnvMachine.available.is_(True),
                        EnvMachine.is_deleted.is_(False),
                    )
                    .values(
                        status="using",
                        last_keepusing_time=now,
                    )
                )
                reserve_result = await db.execute(stmt)
                if reserve_result.rowcount != len(allocated_machine_ids):
                    # Redis 可能残留旧候选；DB 条件更新失败时整单回滚，
                    # 再按 DB 当前状态修复这些候选，绝不返回未成功占用的设备。
                    await db.rollback()
                    current_result = await db.execute(
                        select(EnvMachine).where(
                            EnvMachine.id.in_(allocated_machine_ids)
                        )
                    )
                    current_machines = {
                        str(machine.id): machine
                        for machine in current_result.scalars().all()
                    }
                    for machine_id in allocated_machine_ids:
                        for pool_ns in pool_hierarchy:
                            await cls.remove_machine_from_cache(machine_id, pool_ns)
                        current_machine = current_machines.get(machine_id)
                        if current_machine:
                            await cls.sync_machine_to_cache(current_machine)
                    return False, "设备状态已变化，请重试申请"

                # 8.2 记录申请成功日志
                for user, allocated in allocations.items():
                    await EnvMachineLogService.create_log(db, EnvMachineLogCreate(
                        namespace=namespace,
                        machine_id=allocated["id"],
                        ip=allocated.get("ip"),
                        device_type=allocated.get("actual_device_type") or allocated.get("device_type"),
                        device_sn=allocated.get("device_sn"),
                        mark=requests.get(user),
                        testcase_id=testcase_id,
                        action="apply",
                        result="success",
                        fail_reason=None,
                        apply_time=now,
                        source_pool=allocated.get("source_pool"),
                    ))
                await db.commit()

                # 9. 更新 Redis 缓存（移除已分配的机器）
                try:
                    for machine_id in allocated_machine_ids:
                        # 从所有涉及的池中移除
                        for pool_ns in pool_hierarchy:
                            await cls.remove_machine_from_cache(machine_id, pool_ns)
                except Exception:
                    # DB 已成功占用；缓存删除失败不能让调用方误以为申请失败并重试。
                    # 后续申请会由 DB 条件更新拒绝旧缓存，并在失败分支修复缓存。
                    logger.exception(
                        "设备已写入 using，但从 Redis 池移除失败 | machine_ids=%s",
                        allocated_machine_ids,
                    )

                # 申请成功汇总日志
                logger.info(
                    f"[ALLOCATE_SUCCESS] 执行机申请成功 | "
                    f"namespace={namespace} | count={len(allocated_machine_ids)} | "
                    f"machine_ids={allocated_machine_ids} | pool_hierarchy={pool_hierarchy} | "
                    f"requests={requests}"
                )

                return True, allocations

        except LockAcquireError as e:
            return False, e.message

    @classmethod
    async def release_machine(
        cls,
        db: AsyncSession,
        machine_id: str,
        namespace: Optional[str] = None,
        *,
        source: str = "release",
    ) -> tuple[bool, str]:
        """按 DB 中设备当前命名空间加池锁，避免与申请、注册并发交错。"""
        registration_success, registration_holder, registration_locks = (
            await EnvLockManager.acquire_lock_keys(
                [EnvLockManager.REGISTRATION_LOCK_KEY]
            )
        )
        if not registration_success:
            return False, "获取设备注册锁超时，请重试"

        try:
            machine_result = await db.execute(
                select(EnvMachine)
                .where(EnvMachine.id == machine_id)
                .execution_options(populate_existing=True)
            )
            machine = machine_result.scalar_one_or_none()
            if not machine:
                return False, "机器不存在"

            # 命名空间可能已在接口预读后被注册更新；以锁内 DB 当前值决定要锁的池。
            current_namespace = machine.namespace
            pool_acquired, pool_holder, pool_locks = (
                await EnvLockManager.acquire_env_locks(current_namespace)
            )
        except LockAcquireError as e:
            return False, e.message
        finally:
            await EnvLockManager.release_env_locks(
                registration_holder, registration_locks
            )

        if not pool_acquired:
            return False, "获取设备池锁超时，请重试"

        async with EnvLockManager._hold_locks(pool_locks, pool_holder):
            return await cls._release_machine_locked(
                db, machine_id, current_namespace, source=source
            )

    @classmethod
    async def _release_machine_locked(
        cls,
        db: AsyncSession,
        machine_id: str,
        namespace: str,
        *,
        source: str,
    ) -> tuple[bool, str]:
        """
        释放机器

        释放后，如果 available=true，将机器重新加入缓存

        Args:
            db: 数据库会话
            machine_id: 机器ID
            namespace: 机器分类

        Returns:
            tuple: (是否成功, 错误信息)
        """
        # 查询机器状态
        stmt = (
            select(EnvMachine)
            .where(EnvMachine.id == machine_id)
            .execution_options(populate_existing=True)
        )
        result = await db.execute(stmt)
        machine = result.scalar_one_or_none()

        if not machine:
            return False, "机器不存在"

        # 重复释放保持幂等：只有当前确实处于 using 才关闭申请日志并改变状态。
        if machine.status != "using":
            await cls.sync_machine_to_cache(machine)
            return True, ""

        now = datetime.now()

        # 更新申请日志的释放时间和占用时长
        apply_log = await EnvMachineLogService.get_latest_apply_log(db, machine_id)
        if apply_log and apply_log.apply_time:
            duration_minutes = int((now - apply_log.apply_time).total_seconds() / 60)
            await EnvMachineLogService.update_log(db, apply_log.id, EnvMachineLogUpdate(
                release_time=now,
                duration_minutes=duration_minutes
            ))

        # 超时释放时，只有心跳仍在离线阈值内才重新进入在线池；
        # 心跳过期的设备先置离线，避免释放后短暂分配给新任务。
        from core.env_machine.scheduler import EnvMachineScheduler
        online_threshold = now - timedelta(
            minutes=EnvMachineScheduler.OFFLINE_THRESHOLD_MINUTES
        )
        next_status = (
            "online"
            if machine.sync_time and machine.sync_time >= online_threshold
            else "offline"
        )

        # 先提交 DB，再按提交后的状态更新 Redis。
        from core.env_machine.state_service import MachineStateService
        transition = await MachineStateService.transition(
            db,
            machine,
            next_status,
            source=source,
            sync_cache=False,
        )
        if not transition.ok:
            logger.error(
                f"释放机器状态转移被拒绝: machine_id={machine_id}, "
                f"{transition.previous_status} -> {next_status}"
            )
        machine.last_keepusing_time = None
        await db.commit()
        await cls.sync_machine_to_cache(machine)

        # 检查升级队列，触发延迟升级
        from core.env_machine.upgrade_service import (
            WorkerUpgradeConfigService,
            WorkerUpgradeQueueService,
            send_upgrade_to_worker,
        )

        queue_item = await WorkerUpgradeQueueService.get_waiting_by_machine_id(db, machine_id)
        if queue_item:
            # 获取版本配置
            config = await WorkerUpgradeConfigService.get_by_device_type(db, queue_item.device_type)
            if config:
                # 重新获取机器对象（状态已更新为 online）
                from core.env_machine.service import EnvMachineService
                machine = await EnvMachineService.get_by_id(db, machine_id)
                success, message = await send_upgrade_to_worker(machine, config.version, config.download_url)
                if success:
                    # 升级状态先提交，再同步 Redis，避免 DB 失败时缓存先变化。
                    await MachineStateService.transition(
                        db,
                        machine,
                        "upgrading",
                        source="release_with_upgrade",
                        sync_cache=False,
                    )
                    # 更新队列状态
                    await WorkerUpgradeQueueService.mark_completed(db, queue_item.id)
                    await db.commit()
                    await cls.sync_machine_to_cache(machine)
                    logger.info(f"释放后触发升级: machine_id={machine_id}")
                else:
                    logger.warning(f"释放后升级失败: machine_id={machine_id}, reason={message}")

        return True, ""

    @classmethod
    async def update_machine_status(
        cls,
        db: AsyncSession,
        machine_id: str,
        status: str,
    ) -> tuple[bool, str]:
        """
        更新机器状态并同步缓存

        Args:
            db: 数据库会话
            machine_id: 机器ID
            status: 新状态 (online/using/offline)

        Returns:
            tuple: (是否成功, 错误信息)
        """
        # 查询机器
        stmt = select(EnvMachine).where(EnvMachine.id == machine_id)
        result = await db.execute(stmt)
        machine = result.scalar_one_or_none()

        if not machine:
            return False, "机器不存在"

        # 经唯一写入口校验转移合法性并统一同步缓存
        from core.env_machine.state_service import MachineStateService
        transition = await MachineStateService.transition(
            db, machine, status, source="update_machine_status"
        )
        if not transition.ok:
            await db.rollback()
            return False, transition.reason

        await db.commit()
        return True, ""

    @classmethod
    async def update_machine_available(
        cls,
        db: AsyncSession,
        machine_id: str,
        available: bool,
    ) -> tuple[bool, str]:
        """
        更新机器启用状态并同步缓存

        启用且 online 则加入缓存，停用则移除

        Args:
            db: 数据库会话
            machine_id: 机器ID
            available: 是否启用

        Returns:
            tuple: (是否成功, 错误信息)
        """
        # 查询机器
        stmt = select(EnvMachine).where(EnvMachine.id == machine_id)
        result = await db.execute(stmt)
        machine = result.scalar_one_or_none()

        if not machine:
            return False, "机器不存在"

        # 更新可用状态
        machine.available = available
        await db.commit()

        # 同步到缓存
        await cls.sync_machine_to_cache(machine)

        return True, ""

    @classmethod
    async def batch_sync_cache(cls, db: AsyncSession, machine_ids: list[str]) -> None:
        """
        批量同步机器缓存状态

        Args:
            db: 数据库会话
            machine_ids: 机器ID列表
        """
        if not machine_ids:
            return

        stmt = select(EnvMachine).where(EnvMachine.id.in_(machine_ids))
        result = await db.execute(stmt)
        machines = result.scalars().all()

        for machine in machines:
            await cls.sync_machine_to_cache(machine)

    @classmethod
    async def get_pool_stats(cls, namespace: str) -> dict:
        """
        获取机器池统计信息

        Args:
            namespace: 机器分类

        Returns:
            dict: 统计信息
        """
        machines = await cls.get_pool_machines(namespace)

        stats = {
            "total": len(machines),
            "by_device_type": {},
            "by_mark": {},
        }

        for machine_data in machines.values():
            device_type = machine_data.get("device_type", "unknown")
            stats["by_device_type"][device_type] = stats["by_device_type"].get(device_type, 0) + 1

            mark = machine_data.get("mark", "")
            # 支持多种分隔符：英文逗号、中文逗号、顿号
            for tag in re.split(r'[,,、]', mark):
                tag = tag.strip()
                if tag:
                    stats["by_mark"][tag] = stats["by_mark"].get(tag, 0) + 1

        return stats
