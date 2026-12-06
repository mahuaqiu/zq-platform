#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_summary_refresh.py
@Desc: 单任务重算（refresh_summary）单测
"""
from datetime import timedelta

from sqlalchemy import func, select

from core.test_report import model as report_model
from core.test_report.summary_refresh import load_raw_stats, refresh_summary
from tests.report_test_support import T0, add_fail, add_summary, add_upload, read_summary, seed

TASK = "task-001"
FAILED = [f"case-{i}" for i in range(15)]


def add_main_example(db, task_id=TASK):
    """196 条用例：第 1 轮 15 条失败，第 2 轮重跑这 15 条、6 条仍失败"""
    for i in range(196):
        add_upload(db, task_id, 1, f"case-{i}.html", upload_time=T0 + timedelta(seconds=i))
    for i in range(15):
        add_upload(db, task_id, 2, f"case-{i}.html", upload_time=T0 + timedelta(minutes=30, seconds=i))
    for i, name in enumerate(FAILED):
        add_fail(db, task_id, name, 1, fail_time=T0 + timedelta(seconds=200 + i))
    for i, name in enumerate(FAILED[:6]):
        add_fail(db, task_id, name, 2, fail_time=T0 + timedelta(minutes=30, seconds=200 + i))


class TestRefreshSummary:
    async def test_creates_summary_from_uploads_and_failures(self, report_db, report_lock):
        add_main_example(report_db)
        await seed(report_db)

        result = await refresh_summary(report_db, TASK)

        assert result == "created"
        assert report_lock == [TASK]
        summary = read_summary(report_db, TASK)
        assert (summary.total_cases, summary.execute_total, summary.fail_total) == (196, 211, 6)
        assert (summary.fail_always, summary.fail_unstable) == (6, 9)
        assert summary.pass_rate == "96.9%"
        assert summary.round_stats == [{"round": 1, "fail_count": 15}, {"round": 2, "fail_count": 6}]
        assert summary.execute_time == T0  # 这次执行最早的 HTML 上传时间
        assert summary.task_name == "登录回归"  # 上传没带任务名，取失败记录里的
        assert summary.last_event_time == T0 + timedelta(minutes=30, seconds=205)
        assert summary.analysis_status == "pending"

    async def test_later_round_updates_the_same_row(self, report_db, report_lock):
        add_upload(report_db, TASK, 1, "a.html", upload_time=T0)
        add_fail(report_db, TASK, "a", 1, fail_time=T0 + timedelta(seconds=5))
        await seed(report_db)
        assert await refresh_summary(report_db, TASK) == "created"
        assert read_summary(report_db, TASK).fail_total == 1

        # 第 2 轮重跑通过：汇总要跟着更新，而不是停在第一次的结果
        add_upload(report_db, TASK, 2, "a.html", upload_time=T0 + timedelta(minutes=1))
        await seed(report_db)

        assert await refresh_summary(report_db, TASK) == "updated"

        count = report_db.read(select(func.count()).select_from(report_model.TestReportSummary))[0][0]
        assert count == 1
        summary = read_summary(report_db, TASK)
        assert (summary.total_cases, summary.execute_total, summary.fail_total) == (1, 2, 0)
        assert summary.fail_unstable == 1
        assert summary.last_event_time == T0 + timedelta(minutes=1)

    async def test_all_pass_run_uses_task_name_from_upload(self, report_db, report_lock):
        for i in range(196):
            add_upload(
                report_db, TASK, 1, f"case-{i}.html",
                upload_time=T0 + timedelta(seconds=i), task_name="登录回归",
            )
        await seed(report_db)

        assert await refresh_summary(report_db, TASK) == "created"

        summary = read_summary(report_db, TASK)
        assert (summary.total_cases, summary.fail_total) == (196, 0)
        assert summary.task_name == "登录回归"
        assert summary.task_base_name == "登录回归"
        assert summary.round_stats == [{"round": 1, "fail_count": 0}]

    async def test_all_pass_run_without_task_name_shows_task_id(self, report_db, report_lock):
        """全部通过、上报没带 taskName：没有别的名称来源，列表里显示任务 ID"""
        add_upload(report_db, TASK, 1, "a.html", upload_time=T0)
        await seed(report_db)

        await refresh_summary(report_db, TASK)

        summary = read_summary(report_db, TASK)
        assert summary.task_name == TASK
        assert summary.compare_change is None  # 任务 ID 每次都是新的，找不到上一次执行

    async def test_task_name_falls_back_to_fail_records(self, report_db, report_lock):
        add_upload(report_db, TASK, 1, "a.html", upload_time=T0)
        add_fail(report_db, TASK, "a", 1, task_name="登录回归_2026-12-05", fail_time=T0 + timedelta(seconds=5))
        await seed(report_db)

        await refresh_summary(report_db, TASK)

        summary = read_summary(report_db, TASK)
        assert summary.task_name == "登录回归_2026-12-05"
        assert summary.task_base_name == "登录回归"

    async def test_without_uploads_uses_failed_cases_and_fail_time(self, report_db, report_lock):
        add_fail(report_db, TASK, "a", 1, fail_time=T0 + timedelta(seconds=5))
        add_fail(report_db, TASK, "b", 1, fail_time=T0 + timedelta(seconds=3))
        await seed(report_db)

        await refresh_summary(report_db, TASK)

        summary = read_summary(report_db, TASK)
        assert (summary.total_cases, summary.execute_total, summary.fail_total) == (2, 2, 2)
        assert summary.execute_time == T0 + timedelta(seconds=3)

    async def test_skips_frozen_summary_even_with_late_upload(self, report_db, report_lock):
        add_summary(report_db, TASK, total_cases=99, fail_total=99, raw_purged_at=T0)
        add_upload(report_db, TASK, 1, "late.html", upload_time=T0 + timedelta(days=40))  # 迟到的上报
        await seed(report_db)

        assert await refresh_summary(report_db, TASK) == "frozen"

        assert report_db.rollbacks == 1
        summary = read_summary(report_db, TASK)
        assert (summary.total_cases, summary.fail_total) == (99, 99)

    async def test_skips_deleted_report_even_with_new_upload(self, report_db, report_lock):
        add_summary(report_db, TASK, total_cases=99, is_deleted=True)
        add_upload(report_db, TASK, 1, "a.html", upload_time=T0 + timedelta(days=1))
        await seed(report_db)

        assert await refresh_summary(report_db, TASK) == "deleted"

        assert report_db.rollbacks == 1
        assert read_summary(report_db, TASK).is_deleted is True

    async def test_skips_when_task_has_no_raw_data(self, report_db, report_lock):
        assert await refresh_summary(report_db, TASK) == "empty"

        assert report_db.rollbacks == 1
        assert read_summary(report_db, TASK) is None

    async def test_compare_change_uses_previous_run_of_same_base_name(self, report_db, report_lock):
        add_summary(report_db, "task-prev", execute_time=T0 - timedelta(days=1), fail_total=10)
        add_summary(report_db, "task-later", execute_time=T0 + timedelta(days=1), fail_total=1)
        add_summary(report_db, "task-deleted", execute_time=T0 - timedelta(days=2), fail_total=3, is_deleted=True)
        add_summary(report_db, "task-other", task_name="支付回归", task_base_name="支付回归",
                    execute_time=T0 - timedelta(days=1), fail_total=100)
        add_upload(report_db, TASK, 1, "a.html", upload_time=T0, task_name="登录回归_2026-12-05")
        add_fail(report_db, TASK, "a", 1, task_name="登录回归_2026-12-05", fail_time=T0 + timedelta(seconds=5))
        await seed(report_db)

        await refresh_summary(report_db, TASK)

        summary = read_summary(report_db, TASK)
        assert summary.last_fail_total == 10
        assert summary.compare_change == 1 - 10


class TestLoadRawStats:
    async def test_loads_upload_counts_times_name_and_fail_records(self, report_db):
        add_upload(report_db, TASK, 1, "a.html", upload_time=T0, task_name="登录回归")
        add_upload(report_db, TASK, 1, "b.html", block_id="blk-2", upload_time=T0 + timedelta(seconds=10))
        add_upload(report_db, TASK, 2, "a.html", upload_time=T0 + timedelta(minutes=1))
        add_upload(report_db, TASK, 2, "gone.html", upload_time=T0 + timedelta(minutes=2), is_deleted=True)
        add_fail(report_db, TASK, "a", 1, step="步骤A", create_time=T0 + timedelta(seconds=20))
        add_fail(report_db, TASK, "a", 2, step="步骤B", create_time=T0 + timedelta(minutes=1, seconds=20))
        await seed(report_db)

        raw = await load_raw_stats(report_db, TASK)

        assert raw.upload_round_counts == {1: 2, 2: 1}
        assert raw.first_upload_time == T0
        assert raw.last_upload_time == T0 + timedelta(minutes=1)
        assert raw.upload_task_name == "登录回归"
        assert [(r.case_name, r.round, r.fail_step) for r in raw.fail_records] == [
            ("a", 1, "步骤A"), ("a", 2, "步骤B"),
        ]
        assert raw.last_event_time == T0 + timedelta(minutes=1, seconds=20)

    async def test_excludes_soft_deleted_fail_records(self, report_db):
        add_fail(report_db, TASK, "a", 1, is_deleted=True)
        await seed(report_db)

        raw = await load_raw_stats(report_db, TASK)

        assert raw.has_data is False
