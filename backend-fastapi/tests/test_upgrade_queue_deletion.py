#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-12
@File: test_upgrade_queue_deletion.py
@Desc: 升级队列删除单测：移除队列项与定时清理都是物理删除；历史软删行不会重新出现在队列里
"""
from datetime import datetime, timedelta

import pytest

from core.env_machine.upgrade_service import WorkerUpgradeQueueService
from tests.upgrade_queue_test_support import add_queue, queue_rows


class TestRemoveQueueItem:
    """手动移除队列项"""

    async def test_waiting_item_is_physically_deleted(self, queue_db):
        add_queue(queue_db, "m-1", "waiting")
        add_queue(queue_db, "m-2", "waiting")
        item = await WorkerUpgradeQueueService.get_waiting_by_machine_id(queue_db, "m-1")

        removed = await WorkerUpgradeQueueService.delete_by_id(queue_db, item.id)

        assert removed is True
        assert queue_rows(queue_db) == [("m-2", "waiting")]
        assert queue_db.commits == 1

    @pytest.mark.parametrize("status", ["processing", "completed", "failed"])
    async def test_only_waiting_items_can_be_removed(self, queue_db, status):
        add_queue(queue_db, "m-1", status)
        items, _ = await WorkerUpgradeQueueService.get_list(queue_db)
        commits_before = queue_db.commits

        removed = await WorkerUpgradeQueueService.delete_by_id(queue_db, items[0].id)

        assert removed is False
        assert queue_rows(queue_db) == [("m-1", status)]
        assert queue_db.commits == commits_before

    async def test_unknown_id_removes_nothing(self, queue_db):
        add_queue(queue_db, "m-1", "waiting")

        removed = await WorkerUpgradeQueueService.delete_by_id(queue_db, "no-such-id")

        assert removed is False
        assert queue_rows(queue_db) == [("m-1", "waiting")]


class TestCleanupCompleted:
    """定时清理：超过保留期的 completed 记录被物理删除"""

    async def test_old_completed_records_are_physically_deleted(self, queue_db):
        now = datetime.now()
        add_queue(queue_db, "old", "completed", completed_at=now - timedelta(days=8))
        add_queue(queue_db, "recent", "completed", completed_at=now - timedelta(days=1))
        add_queue(queue_db, "unfinished", "completed")
        add_queue(queue_db, "old-failed", "failed", created_at=now - timedelta(days=8))

        cleaned = await WorkerUpgradeQueueService.cleanup_completed(queue_db, days=7)

        assert cleaned == 1
        assert queue_rows(queue_db) == [
            ("old-failed", "failed"),
            ("recent", "completed"),
            ("unfinished", "completed"),
        ]
        assert queue_db.commits == 1


class TestLegacySoftDeletedRows:
    """改成物理删除之前留下的软删行：查询仍然把它们挡在队列外"""

    async def test_removed_waiting_row_is_not_picked_up_again(self, queue_db):
        """曾被手动移除的 waiting 记录不能再被取出来下发"""
        add_queue(queue_db, "removed", "waiting", is_deleted=True)
        add_queue(queue_db, "kept", "waiting")

        waiting = await WorkerUpgradeQueueService.get_waiting_batch(queue_db)

        assert [item.machine_id for item in waiting] == ["kept"]
        machine_ids = await WorkerUpgradeQueueService.get_waiting_machine_ids(
            queue_db, ["removed", "kept"]
        )
        assert machine_ids == {"kept"}
        assert await WorkerUpgradeQueueService.get_waiting_by_machine_id(queue_db, "removed") is None

    async def test_removed_rows_are_not_listed(self, queue_db):
        add_queue(queue_db, "removed", "waiting", is_deleted=True)
        add_queue(queue_db, "kept", "completed", completed_at=datetime.now())

        items, total = await WorkerUpgradeQueueService.get_list(queue_db)

        assert [item.machine_id for item in items] == ["kept"]
        assert total == 1
