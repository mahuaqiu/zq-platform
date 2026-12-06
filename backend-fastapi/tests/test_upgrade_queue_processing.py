#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-05
@File: test_upgrade_queue_processing.py
@Desc: 升级队列处理单测：等待项按机器状态处置、队首不阻塞、同一机器不重复入队
"""
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

from core.env_machine.pool_manager import EnvPoolManager
from core.env_machine.upgrade_service import (
    UpgradeConcurrencyService,
    UpgradeService,
    WorkerUpgradeQueueService,
)
from tests.upgrade_queue_test_support import add_config, add_machine, add_queue, queue_rows

T0 = datetime(2026, 12, 1, 10, 0, 0)


def _at(minutes):
    return T0 + timedelta(minutes=minutes)


async def _process_queue(queue_db):
    """跑一次队列批次处理，返回 (成功下发数, 下发调用的 mock)"""
    send = AsyncMock(return_value=(True, "升级指令已下发", "ignored"))
    with (
        patch("core.env_machine.upgrade_service.send_upgrade_to_worker", send),
        patch.object(EnvPoolManager, "sync_machine_to_cache", AsyncMock()),
    ):
        processed = await UpgradeConcurrencyService.process_queue_batch(queue_db)
    return processed, send


class TestProcessQueueBatch:
    """队列批次处理：只有 online 的机器才下发"""

    async def test_machine_in_use_keeps_waiting(self, queue_db):
        """使用中的机器入队就是为了等释放，不能被判失败"""
        add_config(queue_db)
        add_machine(queue_db, "busy", "10.0.0.1", status="using")
        add_queue(queue_db, "busy", "waiting")

        processed, send = await _process_queue(queue_db)

        assert processed == 0
        send.assert_not_called()
        assert queue_rows(queue_db) == [("busy", "waiting")]

    async def test_offline_machine_keeps_waiting(self, queue_db):
        add_config(queue_db)
        add_machine(queue_db, "off", "10.0.0.1", status="offline")
        add_queue(queue_db, "off", "waiting")

        processed, send = await _process_queue(queue_db)

        assert processed == 0
        send.assert_not_called()
        assert queue_rows(queue_db) == [("off", "waiting")]

    async def test_machine_already_upgrading_completes_its_item(self, queue_db):
        """升级中的机器已经在升级，它的等待项视同完成，免得升完又被下发一次"""
        add_config(queue_db)
        add_machine(queue_db, "mid", "10.0.0.1", status="upgrading")
        add_queue(queue_db, "mid", "waiting")

        processed, send = await _process_queue(queue_db)

        assert processed == 0
        send.assert_not_called()
        assert queue_rows(queue_db) == [("mid", "completed")]

    async def test_machines_not_ready_at_queue_head_do_not_block_ready_ones(self, queue_db):
        """队首是使用中/离线的机器时，后面的在线机器照样能下发"""
        add_config(queue_db)
        add_machine(queue_db, "busy", "10.0.0.1", status="using")
        add_machine(queue_db, "off", "10.0.0.2", status="offline")
        add_machine(queue_db, "ready", "10.0.0.3")
        add_queue(queue_db, "busy", "waiting", created_at=_at(1))
        add_queue(queue_db, "off", "waiting", created_at=_at(2))
        add_queue(queue_db, "ready", "waiting", created_at=_at(3))

        processed, send = await _process_queue(queue_db)

        assert processed == 1
        send.assert_awaited_once()
        assert queue_rows(queue_db) == [
            ("busy", "waiting"),
            ("off", "waiting"),
            ("ready", "completed"),
        ]

    async def test_dispatch_is_capped_by_available_slots(self, queue_db):
        """已有 9 台在升级时只剩 1 个槽位：只下发队首，其余继续等待"""
        add_config(queue_db)
        for i in range(9):
            add_machine(queue_db, f"up-{i}", f"10.1.0.{i}", status="upgrading")
        for i, machine_id in enumerate(("m-1", "m-2", "m-3")):
            add_machine(queue_db, machine_id, f"10.0.0.{i}")
            add_queue(queue_db, machine_id, "waiting", created_at=_at(i + 1))

        processed, send = await _process_queue(queue_db)

        assert processed == 1
        send.assert_awaited_once()
        assert queue_rows(queue_db) == [
            ("m-1", "completed"),
            ("m-2", "waiting"),
            ("m-3", "waiting"),
        ]

    async def test_unsupported_device_type_is_still_marked_failed(self, queue_db):
        """永远无法下发的队列项照旧判失败"""
        add_queue(queue_db, "pad", "waiting", created_at=_at(1), device_type="harmony_pc")

        processed, send = await _process_queue(queue_db)

        assert processed == 0
        send.assert_not_called()
        assert queue_rows(queue_db) == [("pad", "failed")]


class TestSingleWaitingRecordPerMachine:
    """同一机器只留一条 waiting 记录"""

    async def test_lookup_returns_oldest_record_when_legacy_duplicates_exist(self, queue_db):
        """旧数据里同一机器可能有多条 waiting，释放机器时的查询不能因此报错"""
        add_queue(queue_db, "m", "waiting", created_at=_at(1))
        add_queue(queue_db, "m", "waiting", created_at=_at(2))

        item = await WorkerUpgradeQueueService.get_waiting_by_machine_id(queue_db, "m")

        assert item is not None
        assert item.created_at == _at(1)

    async def test_batch_upgrade_does_not_queue_a_machine_twice(self, queue_db):
        add_config(queue_db)
        add_machine(queue_db, "busy", "10.0.0.1", status="using")
        add_queue(queue_db, "busy", "waiting", created_at=_at(1))
        await queue_db.commit()

        with patch.object(EnvPoolManager, "sync_machine_to_cache", AsyncMock()):
            response = await UpgradeService.batch_upgrade(queue_db, machine_ids=["busy"])

        assert response.waiting_count == 1
        assert [detail.message for detail in response.details] == ["已在升级队列中等待"]
        assert queue_rows(queue_db) == [("busy", "waiting")]

    async def test_running_batch_upgrade_twice_keeps_one_waiting_record(self, queue_db):
        add_config(queue_db)
        add_machine(queue_db, "busy", "10.0.0.1", status="using")
        await queue_db.commit()

        with patch.object(EnvPoolManager, "sync_machine_to_cache", AsyncMock()):
            await UpgradeService.batch_upgrade(queue_db, machine_ids=["busy"])
            await UpgradeService.batch_upgrade(queue_db, machine_ids=["busy"])

        assert queue_rows(queue_db) == [("busy", "waiting")]
