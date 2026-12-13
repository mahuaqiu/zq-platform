#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_read_repair.py
@Desc: 读时校验单测：落后的汇总行在列表 / 详情返回前同步重算
"""
from datetime import date, timedelta

import pytest

from core.test_report import service as report_service
from core.test_report import summary_refresh
from core.test_report.summary_refresh import (
    ensure_fresh,
    find_stale_task_ids,
    get_raw_latest_times,
)
from tests.report_test_support import T0, add_fail, add_summary, add_upload, read_summary, seed

AGGREGATION_ENV = '{"登录模块回归测试": ["t1", "t2"]}'


@pytest.fixture
def threshold(monkeypatch):
    """读时校验的落后阈值固定为 10 秒（默认值）"""
    monkeypatch.setattr(summary_refresh.settings, "TEST_REPORT_READ_REPAIR_THRESHOLD_SECONDS", 10)


class TestGetRawLatestTimes:
    async def test_merges_latest_upload_and_fail_time_per_task(self, report_db):
        add_upload(report_db, "t1", 1, "a.html", upload_time=T0)
        add_fail(report_db, "t1", "a", 1, create_time=T0 + timedelta(seconds=30))
        add_upload(report_db, "t2", 1, "b.html", upload_time=T0 + timedelta(minutes=5))
        add_fail(report_db, "t2", "b", 1, create_time=T0 + timedelta(minutes=2))
        add_upload(report_db, "t3", 1, "gone.html", upload_time=T0, is_deleted=True)  # 软删除的不算
        await seed(report_db)

        latest = await get_raw_latest_times(report_db, ["t1", "t2", "t3", "t4"])

        assert latest == {"t1": T0 + timedelta(seconds=30), "t2": T0 + timedelta(minutes=5)}

    async def test_empty_ids_means_no_query(self, report_db):
        assert await get_raw_latest_times(report_db, []) == {}

        assert report_db.queries == 0


class TestFindStaleTaskIds:
    async def test_returns_only_stale_ids_in_input_order(self, report_db, threshold):
        add_upload(report_db, "fresh", 1, "a.html", upload_time=T0 + timedelta(seconds=5))
        add_summary(report_db, "fresh", last_event_time=T0)  # 落后 5 秒：没超过阈值
        add_upload(report_db, "stale", 1, "a.html", upload_time=T0 + timedelta(seconds=60))
        add_summary(report_db, "stale", last_event_time=T0)
        add_upload(report_db, "never", 1, "a.html", upload_time=T0)
        add_summary(report_db, "never")  # 从未重算过
        add_summary(report_db, "purged", last_event_time=None)  # 没有原始数据
        await seed(report_db)

        stale = await find_stale_task_ids(
            report_db, [read_summary(report_db, task_id) for task_id in ["fresh", "stale", "never", "purged"]]
        )

        assert stale == ["stale", "never"]


class TestEnsureFresh:
    async def test_lag_within_threshold_does_not_recompute(self, report_db, report_lock, threshold):
        add_upload(report_db, "t1", 1, "a.html", upload_time=T0 + timedelta(seconds=5))
        add_summary(report_db, "t1", last_event_time=T0, total_cases=7)
        await seed(report_db)

        repaired = await ensure_fresh(report_db, [read_summary(report_db, "t1")])

        assert repaired == []
        assert report_lock == []  # 没落后：不拿锁、不写库
        assert read_summary(report_db, "t1").total_cases == 7

    async def test_lag_beyond_threshold_is_recomputed_in_place(self, report_db, report_lock, threshold):
        add_upload(report_db, "t1", 1, "a.html", upload_time=T0)
        add_upload(report_db, "t1", 1, "b.html", upload_time=T0 + timedelta(seconds=60))  # 队列还没算的新上传
        add_summary(report_db, "t1", last_event_time=T0, total_cases=1)
        await seed(report_db)
        row = read_summary(report_db, "t1")

        repaired = await ensure_fresh(report_db, [row])

        assert repaired == ["t1"]
        assert (row.total_cases, row.last_event_time) == (2, T0 + timedelta(seconds=60))
        assert report_db.refreshed_ids == [row.id]

    async def test_row_without_raw_data_is_left_alone(self, report_db, report_lock, threshold):
        """原始记录已清理、但还没被清理任务扫到冻结的行：不算落后"""
        add_summary(report_db, "t1", last_event_time=None, total_cases=7)
        await seed(report_db)

        assert await ensure_fresh(report_db, [read_summary(report_db, "t1")]) == []

        assert report_lock == []

    async def test_frozen_row_with_late_upload_is_left_alone(self, report_db, report_lock, threshold):
        add_upload(report_db, "t1", 1, "late.html", upload_time=T0 + timedelta(days=40))
        add_summary(report_db, "t1", last_event_time=T0, raw_purged_at=T0 + timedelta(days=31), total_cases=7)
        await seed(report_db)

        assert await ensure_fresh(report_db, [read_summary(report_db, "t1")]) == []

        assert report_lock == []
        assert read_summary(report_db, "t1").total_cases == 7

    async def test_refresh_error_is_swallowed_and_loaded_rows_are_reloaded(
        self, report_db, report_lock, threshold, monkeypatch
    ):
        add_upload(report_db, "t1", 1, "a.html", upload_time=T0)
        add_summary(report_db, "t1", last_event_time=None, total_cases=7)
        await seed(report_db)

        async def boom(db, task_id):
            raise RuntimeError("数据库抖动")

        monkeypatch.setattr(summary_refresh, "refresh_summary", boom)
        row = read_summary(report_db, "t1")

        assert await ensure_fresh(report_db, [row]) == []

        assert report_db.rollbacks == 1
        # 回滚会让已加载的行过期，异步会话下过期后不能再读：必须显式重载过
        assert report_db.refreshed_ids == [row.id]
        assert row.task_project_id == "t1"
        assert row.total_cases == 7

    async def test_skipped_recompute_reloads_rows_after_rollback(
        self, report_db, report_lock, threshold, monkeypatch
    ):
        """refresh_summary 跳过重算时自己回滚（如报告刚被删除）：过期的行同样要重载"""
        add_upload(report_db, "t1", 1, "a.html", upload_time=T0)
        add_summary(report_db, "t1", last_event_time=None, total_cases=7)
        await seed(report_db)

        async def skipped(db, task_id):
            await db.rollback()
            return "deleted"

        monkeypatch.setattr(summary_refresh, "refresh_summary", skipped)
        row = read_summary(report_db, "t1")

        assert await ensure_fresh(report_db, [row]) == []

        assert report_db.refreshed_ids == [row.id]


class TestListReadRepair:
    async def test_flat_list_repairs_only_rows_on_the_page(self, report_db, report_lock, threshold, monkeypatch):
        monkeypatch.setattr(report_service.settings, "TASK_AGGREGATION_CONFIG", "")
        for index, task_id in enumerate(["t1", "t2"]):
            add_upload(report_db, task_id, 1, "c.html", upload_time=T0 + timedelta(hours=index))
            add_upload(report_db, task_id, 1, "d.html", upload_time=T0 + timedelta(hours=index, minutes=1))
            add_summary(report_db, task_id, last_event_time=T0, total_cases=1,
                        execute_time=T0 + timedelta(hours=index))
        await seed(report_db)

        items, total, _ = await report_service.TestReportSummaryService.get_list_with_filter(
            report_db, page=1, page_size=1, task_name=None, business_date=None
        )

        assert total == 2
        assert [item.task_project_id for item in items] == ["t2"]  # 按执行时间倒序
        assert items[0].total_cases == 2  # 当页的行已重算
        assert report_lock == ["t2"]  # 不在当页的 t1 没动

    async def test_daily_list_orders_by_execute_time_ascending(self, report_db, report_lock, threshold, monkeypatch):
        """日报是夜跑时间线：按执行时间正序；时间相同的按任务 ID 定序，翻页稳定。"""
        monkeypatch.setattr(report_service.settings, "TASK_AGGREGATION_CONFIG", "")
        for index, task_id in enumerate(["t2", "t1", "t3"]):
            add_upload(report_db, task_id, 1, "c.html", upload_time=T0)
            add_summary(report_db, task_id, last_event_time=T0, total_cases=1,
                        execute_time=T0 + timedelta(hours=index // 2))
        await seed(report_db)

        first_page, total, _ = await report_service.TestReportSummaryService.get_list_with_filter(
            report_db, page=1, page_size=2, task_name=None, business_date="2026-12-06"
        )
        second_page, _, _ = await report_service.TestReportSummaryService.get_list_with_filter(
            report_db, page=2, page_size=2, task_name=None, business_date="2026-12-06"
        )

        assert total == 3
        assert [item.task_project_id for item in first_page] == ["t1", "t2"]
        assert [item.task_project_id for item in second_page] == ["t3"]

    async def test_daily_stats_repairs_stale_rows(self, report_db, report_lock, monkeypatch):
        """日期状态点接口在计算前修复队列尚未刷新的汇总"""
        monkeypatch.setattr(report_service.settings, "TASK_AGGREGATION_CONFIG", "")
        add_upload(report_db, "t1", 1, "a.html", upload_time=T0)
        add_summary(report_db, "t1", last_event_time=None, total_cases=0, fail_total=0, execute_time=T0)
        await seed(report_db)

        stats = await report_service.TestReportSummaryService.get_daily_stats(
            report_db, days=3, today=date(2026, 12, 6)
        )

        assert report_lock == ["t1"]
        assert stats[-1]["totalCases"] == 1


class TestAggregatedReadRepair:
    async def test_aggregated_list_repairs_only_rows_in_window(
        self, report_db, report_lock, threshold, monkeypatch
    ):
        monkeypatch.setattr(report_service.settings, "TASK_AGGREGATION_CONFIG", AGGREGATION_ENV)
        add_upload(report_db, "t1", 1, "a.html", upload_time=T0)
        add_upload(report_db, "t1", 1, "b.html", upload_time=T0 + timedelta(minutes=1))
        add_summary(report_db, "t1", last_event_time=T0, total_cases=1, execute_time=T0)
        # t2 在窗口外：不参与展示，也不重算
        add_upload(report_db, "t2", 1, "a.html", upload_time=T0 - timedelta(days=5))
        add_upload(report_db, "t2", 1, "b.html", upload_time=T0 - timedelta(days=5) + timedelta(minutes=1))
        add_summary(report_db, "t2", last_event_time=T0 - timedelta(days=5), total_cases=1,
                    execute_time=T0 - timedelta(days=5))
        await seed(report_db)

        items, total, _ = await report_service.TestReportSummaryService.get_aggregated_list(
            report_db, page=1, page_size=20, task_name=None, business_date="2026-12-06"
        )

        assert total == 1
        assert items[0].total_cases == 2
        assert report_lock == ["t1"]

    async def test_aggregated_daily_list_orders_by_execute_time_ascending(
        self, report_db, report_lock, threshold, monkeypatch
    ):
        """聚合模式下日报同样按执行时间正序。"""
        monkeypatch.setattr(
            report_service.settings,
            "TASK_AGGREGATION_CONFIG",
            '{"登录模块回归测试": ["t1"], "支付模块冒烟测试": ["t2"]}',
        )
        for task_id, hours in [("t1", 2), ("t2", 0)]:
            add_upload(report_db, task_id, 1, "a.html", upload_time=T0 + timedelta(hours=hours))
            add_summary(report_db, task_id, last_event_time=T0 + timedelta(hours=hours), total_cases=1,
                        execute_time=T0 + timedelta(hours=hours))
        await seed(report_db)

        items, _, _ = await report_service.TestReportSummaryService.get_aggregated_list(
            report_db, page=1, page_size=20, task_name=None, business_date="2026-12-06"
        )

        assert [(item.aggregated_name, item.execute_time) for item in items] == [
            ("支付模块冒烟测试", T0),
            ("登录模块回归测试", T0 + timedelta(hours=2)),
        ]

    async def test_summary_detail_repairs_every_row_of_the_group(self, report_db, report_lock, threshold, monkeypatch):
        monkeypatch.setattr(report_service.settings, "TASK_AGGREGATION_CONFIG", AGGREGATION_ENV)
        for task_id in ["t1", "t2"]:
            add_upload(report_db, task_id, 1, "a.html", upload_time=T0)
            add_upload(report_db, task_id, 1, "b.html", upload_time=T0 + timedelta(minutes=1))
            add_summary(report_db, task_id, last_event_time=T0, total_cases=1)
        await seed(report_db)

        summary = await report_service.TestReportSummaryService.get_aggregated_summary(
            report_db, "登录模块回归测试"
        )

        assert summary.total_cases == 4
        assert sorted(report_lock) == ["t1", "t2"]

    async def test_summary_detail_of_single_task_is_repaired(self, report_db, report_lock, threshold, monkeypatch):
        monkeypatch.setattr(report_service.settings, "TASK_AGGREGATION_CONFIG", AGGREGATION_ENV)
        add_upload(report_db, "t1", 1, "a.html", upload_time=T0)
        add_upload(report_db, "t1", 1, "b.html", upload_time=T0 + timedelta(minutes=1))
        add_summary(report_db, "t1", last_event_time=T0, total_cases=1)
        await seed(report_db)

        summary = await report_service.TestReportSummaryService.get_aggregated_summary(report_db, "t1")

        assert summary.total_cases == 2
        assert report_lock == ["t1"]

    async def test_failed_repair_in_a_later_group_reloads_rows_kept_for_daily_summary(
        self, report_db, report_lock, threshold, monkeypatch
    ):
        """聚合列表按组依次重算：后一组失败回滚后，前一组留着算日报摘要的行也已过期，要一起重载"""
        monkeypatch.setattr(
            report_service.settings, "TASK_AGGREGATION_CONFIG", '{"模块A": ["t1"], "模块B": ["t2"]}'
        )
        for task_id, file_name in [("t1", "a.html"), ("t2", "b.html")]:
            add_upload(report_db, task_id, 1, file_name, upload_time=T0)
            add_summary(report_db, task_id, last_event_time=None, total_cases=7, execute_time=T0)
        await seed(report_db)
        real_refresh = summary_refresh.refresh_summary

        async def fail_second_group(db, task_id):
            if task_id == "t2":
                raise RuntimeError("数据库抖动")
            return await real_refresh(db, task_id)

        monkeypatch.setattr(summary_refresh, "refresh_summary", fail_second_group)
        rows = [read_summary(report_db, task_id) for task_id in ["t1", "t2"]]

        _, total, daily_summary = await report_service.TestReportSummaryService.get_aggregated_list(
            report_db, page=1, page_size=20, task_name=None, business_date="2026-12-06"
        )

        assert total == 2
        assert daily_summary["totalCases"] == 8  # t1 已重算为 1，t2 重算失败仍是旧值 7
        assert set(report_db.refreshed_ids) == {row.id for row in rows}
