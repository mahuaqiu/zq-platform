#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-05
@File: test_upgrade_queue_failed_cleanup.py
@Desc: 升级队列 failed 记录清理单测
"""
from unittest.mock import AsyncMock, patch

from core.env_machine.pool_manager import EnvPoolManager
from core.env_machine.scheduler import cleanup_upgrade_queue
from core.env_machine.upgrade_service import UpgradeService, WorkerUpgradeQueueService
from tests.upgrade_queue_test_support import (
    EIGHT_DAYS_AGO,
    SessionContext,
    YESTERDAY,
    add_config,
    add_machine,
    add_queue,
    queue_rows,
)


class TestDeleteFailedForMachines:
    """机器有了新的升级尝试后，它之前的 failed 记录被物理删除"""

    async def test_only_failed_records_of_given_machines_are_removed(self, queue_db):
        add_queue(queue_db, "m-1", "failed")
        add_queue(queue_db, "m-1", "waiting")
        add_queue(queue_db, "m-1", "completed")
        add_queue(queue_db, "m-2", "failed")
        add_queue(queue_db, "m-9", "failed")

        removed = await WorkerUpgradeQueueService.delete_failed_for_machines(
            queue_db, ["m-1", "m-2"]
        )

        assert removed == 2
        assert queue_rows(queue_db) == [
            ("m-1", "completed"),
            ("m-1", "waiting"),
            ("m-9", "failed"),
        ]

    async def test_leaves_commit_to_the_caller(self, queue_db):
        add_queue(queue_db, "m-1", "failed")

        await WorkerUpgradeQueueService.delete_failed_for_machines(queue_db, ["m-1"])

        assert queue_db.commits == 0

    async def test_no_machine_ids_means_no_query(self, queue_db):
        removed = await WorkerUpgradeQueueService.delete_failed_for_machines(queue_db, [])

        assert removed == 0
        assert queue_db.queries == 0


class TestCleanupFailed:
    """定时清理：超过保留期的 failed 记录被物理删除"""

    async def test_old_failed_records_are_cleaned_even_without_completed_at(self, queue_db):
        # waiting 超时转 failed 的记录不写 completed_at，只能按入队时间判断
        add_queue(queue_db, "timeout", "failed", created_at=EIGHT_DAYS_AGO)
        add_queue(queue_db, "dispatch", "failed", created_at=EIGHT_DAYS_AGO, completed_at=EIGHT_DAYS_AGO)
        add_queue(queue_db, "recent", "failed", created_at=YESTERDAY, completed_at=YESTERDAY)
        add_queue(queue_db, "still-waiting", "waiting", created_at=EIGHT_DAYS_AGO)
        add_queue(queue_db, "done", "completed", created_at=EIGHT_DAYS_AGO, completed_at=EIGHT_DAYS_AGO)

        cleaned = await WorkerUpgradeQueueService.cleanup_failed(queue_db, days=7)

        assert cleaned == 2
        assert queue_rows(queue_db) == [
            ("done", "completed"),
            ("recent", "failed"),
            ("still-waiting", "waiting"),
        ]
        assert queue_db.commits == 1


class TestCleanupFailedPurgesLegacySoftDeletedRows:
    """改成物理删除之前被软删的 failed 记录，定时清理顺手真正删掉"""

    async def test_old_soft_deleted_rows_are_purged_too(self, queue_db):
        add_queue(queue_db, "legacy", "failed", created_at=EIGHT_DAYS_AGO, is_deleted=True)
        add_queue(queue_db, "recent", "failed", created_at=YESTERDAY, is_deleted=True)

        cleaned = await WorkerUpgradeQueueService.cleanup_failed(queue_db, days=7)

        assert cleaned == 1
        assert queue_rows(queue_db) == [("recent", "failed")]


class TestCleanupJob:
    """队列清理定时任务把 failed 记录也纳入清理"""

    async def test_job_cleans_failed_records_as_well(self, queue_db):
        add_queue(queue_db, "old", "failed", created_at=EIGHT_DAYS_AGO)
        add_queue(queue_db, "recent", "failed", created_at=YESTERDAY)

        # scheduler 在模块顶部导入 AsyncSessionLocal，必须 patch 它手里的引用；
        # 同时把 app.database 上的真会话工厂换成直接报错，测试绝不能连到真实数据库
        with (
            patch(
                "core.env_machine.scheduler.AsyncSessionLocal",
                return_value=SessionContext(queue_db),
            ),
            patch("app.database.AsyncSessionLocal", side_effect=AssertionError("测试不应连接真实数据库")),
        ):
            result = await cleanup_upgrade_queue()

        assert result["failed_cleaned"] == 1
        assert queue_rows(queue_db) == [("recent", "failed")]


class TestBatchUpgradeRetiresFailedRecords:
    """后面升级成功过了，机器之前的失败记录不该再留在队列里"""

    async def test_new_attempt_retires_earlier_failed_records(self, queue_db):
        add_config(queue_db)
        add_machine(queue_db, "ok", "10.0.0.1")
        add_machine(queue_db, "busy", "10.0.0.2", status="using")
        add_machine(queue_db, "neterr", "10.0.0.3")
        for machine_id in ("ok", "busy", "neterr"):
            add_queue(queue_db, machine_id, "failed", created_at=EIGHT_DAYS_AGO)
        await queue_db.commit()

        send = AsyncMock(side_effect=[
            (True, "升级指令已下发", "ok"),
            (False, "网络错误", "neterr"),
        ])
        with (
            patch("core.env_machine.upgrade_service.send_upgrade_to_worker", send),
            patch.object(EnvPoolManager, "sync_machine_to_cache", AsyncMock()),
        ):
            response = await UpgradeService.batch_upgrade(
                queue_db, machine_ids=["ok", "busy", "neterr"]
            )

        # ok：立即下发成功；busy：重新入队 → 两台之前的 failed 记录被取代
        # neterr：这次也没发出去 → failed 记录保留
        assert queue_rows(queue_db) == [("busy", "waiting"), ("neterr", "failed")]
        assert (response.upgraded_count, response.waiting_count, response.failed_count) == (1, 1, 1)

    async def test_machine_already_at_target_retires_its_failed_record(self, queue_db):
        """已经升到目标版本的机器，之前的失败记录没有意义了"""
        add_config(queue_db)
        add_machine(queue_db, "latest", "10.0.0.1", version="2.0.0")
        add_queue(queue_db, "latest", "failed", created_at=EIGHT_DAYS_AGO)
        await queue_db.commit()

        with patch.object(EnvPoolManager, "sync_machine_to_cache", AsyncMock()):
            response = await UpgradeService.batch_upgrade(queue_db, machine_ids=["latest"])

        assert response.skipped_count == 1
        assert queue_rows(queue_db) == []

    async def test_machine_skipped_for_status_keeps_failed_record(self, queue_db):
        """离线等状态原因被跳过的机器还没升级，failed 记录保留"""
        add_config(queue_db)
        add_machine(queue_db, "off", "10.0.0.1", status="offline")
        add_queue(queue_db, "off", "failed", created_at=EIGHT_DAYS_AGO)
        await queue_db.commit()

        with patch.object(EnvPoolManager, "sync_machine_to_cache", AsyncMock()):
            response = await UpgradeService.batch_upgrade(queue_db, machine_ids=["off"])

        assert response.skipped_count == 1
        assert queue_rows(queue_db) == [("off", "failed")]
