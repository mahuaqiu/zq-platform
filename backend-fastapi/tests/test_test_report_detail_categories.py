#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_detail_categories.py
@Desc: 明细分类口径与汇总对齐：「最后一轮」取上传日志与失败明细里出现过的最大轮次
"""
from core.test_report import api as report_api
from core.test_report import service as report_service
from core.test_report.service import TestReportDetailQueryService, count_categories
from tests.report_test_support import add_fail, add_upload, seed


class Detail:
    """模拟失败明细行"""

    def __init__(self, case_name, round_no):
        self.case_name = case_name
        self.round = round_no


class TestCountCategories:
    def test_rerun_all_pass_counts_earlier_failures_as_unstable(self):
        """重跑后全部通过：最后一轮在第 2 轮（来自上传日志），第 1 轮失败的用例算不稳定"""
        details = [Detail("a", 1), Detail("b", 1)]

        counts = count_categories(details, last_round=2)

        assert counts == {"all": 2, "finalFail": 0, "alwaysFail": 0, "unstable": 2}

    def test_without_last_round_falls_back_to_detail_rounds(self):
        """不传最后一轮时沿用明细里的最大轮次（与原行为一致）"""
        details = [Detail("a", 1), Detail("a", 2), Detail("b", 1), Detail("b", 2)]

        assert count_categories(details) == {"all": 4, "finalFail": 2, "alwaysFail": 2, "unstable": 0}


class TestGetLastRound:
    async def test_takes_the_max_of_upload_rounds_and_fail_rounds(self, report_db):
        add_upload(report_db, "t1", 1, "a.html")
        add_upload(report_db, "t1", 2, "a.html")
        add_upload(report_db, "t1", 3, "soft-deleted.html", is_deleted=True)  # 软删除的不算
        add_fail(report_db, "t1", "a", 1)
        add_upload(report_db, "t2", 1, "b.html")
        add_fail(report_db, "t2", "b", 1)
        add_fail(report_db, "t2", "b", 2)
        await seed(report_db)

        assert await TestReportDetailQueryService.get_last_round(report_db, ["t1"]) == 2
        assert await TestReportDetailQueryService.get_last_round(report_db, ["t2"]) == 2
        assert await TestReportDetailQueryService.get_last_round(report_db, ["t1", "t2", "t3"]) == 2
        assert await TestReportDetailQueryService.get_last_round(report_db, ["t3"]) == 0


class TestGetDetailsByCategory:
    async def test_rerun_all_pass_moves_failures_to_unstable(self, report_db):
        add_upload(report_db, "t1", 1, "a.html")
        add_upload(report_db, "t1", 1, "b.html")
        add_upload(report_db, "t1", 2, "a.html")  # 第 2 轮重跑通过：没有失败记录
        add_fail(report_db, "t1", "a", 1)
        add_fail(report_db, "t1", "b", 1)
        await seed(report_db)

        final_fail = await TestReportDetailQueryService.get_details_by_category(
            report_db, ["t1"], "final_fail", 2
        )
        unstable = await TestReportDetailQueryService.get_details_by_category(
            report_db, ["t1"], "unstable", 2
        )

        assert final_fail == []
        assert sorted(detail.case_name for detail in unstable) == ["a", "b"]


async def test_detail_endpoint_feeds_last_round_into_counts_and_lists(monkeypatch):
    """明细接口先取最后一轮，再传给分类计数和分类查询，两处口径一致"""
    calls = {}

    async def fake_last_round(db, task_project_ids):
        calls["ids"] = task_project_ids
        return 2

    async def fake_counts(db, task_project_ids, last_round=None):
        calls["counts_round"] = last_round
        return {"all": 2, "finalFail": 0, "alwaysFail": 0, "unstable": 2}

    async def fake_details(db, task_project_ids, category, last_round=None):
        calls["details_round"] = last_round
        return []

    async def fake_get_by_task_id(db, task_id):
        return object()

    monkeypatch.setattr(TestReportDetailQueryService, "get_last_round", fake_last_round)
    monkeypatch.setattr(TestReportDetailQueryService, "get_category_counts", fake_counts)
    monkeypatch.setattr(TestReportDetailQueryService, "get_details_by_category", fake_details)
    monkeypatch.setattr(
        report_service.TestReportSummaryService, "get_by_task_id", fake_get_by_task_id
    )
    monkeypatch.setattr(report_api.settings, "TASK_AGGREGATION_CONFIG", "")

    response = await report_api.get_report_detail("t1", category="all", db=None)

    assert calls == {"ids": ["t1"], "counts_round": 2, "details_round": 2}
    assert response.counts.finalFail == 0
