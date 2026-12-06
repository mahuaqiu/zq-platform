#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_pass_total.py
@Desc: 接口新增 passTotal（成功总数）：列表与汇总详情都带，聚合行取组内各子任务的和
"""
from datetime import datetime

from core.test_report import api as report_api
from core.test_report import model as report_model
from core.test_report import service as report_service
from core.test_report.schema import (
    AggregatedReportSummaryResponse,
    TestReportListItem,
    TestReportSummaryResponse,
)
from core.test_report.service import AggregatedReportSummary

AGGREGATION_ENV = '{"登录模块回归测试": ["t1", "t2"]}'


def make_summary(task_id, total_cases, fail_total):
    """196 条用例、6 条最终失败这类汇总行的最小字段集"""
    return report_model.TestReportSummary(
        id=task_id,  # 没落库的对象不会生成主键，校验响应模型需要它
        task_project_id=task_id,
        task_name="登录回归",
        total_cases=total_cases,
        execute_total=total_cases,
        fail_total=fail_total,
        pass_rate="96.9%",
        round_stats=[{"round": 1, "fail_count": fail_total}],
        execute_time=datetime(2026, 12, 5, 20, 0, 0),
    )


async def call_list_endpoint():
    return await report_api.get_report_list(
        page=1, page_size=20, task_name=None, business_date=None, db=None
    )


def test_summary_row_exposes_pass_total_without_storing_it():
    """成功总数 = 用例总数 − 最终失败，是模型上的只读属性，不是列"""
    assert make_summary("t1", 196, 6).pass_total == 190
    assert make_summary("t1", 196, 0).pass_total == 196
    assert "pass_total" not in report_model.TestReportSummary.__table__.columns


def test_response_models_expose_pass_total():
    """三个响应模型都有成功总数，序列化后的键是 passTotal"""
    assert TestReportListItem.model_fields["pass_total"].alias == "passTotal"
    assert TestReportSummaryResponse.model_fields["pass_total"].alias == "passTotal"
    assert "passTotal" in AggregatedReportSummaryResponse.model_fields


def test_list_item_serializes_pass_total():
    item = TestReportListItem(
        id="1", taskProjectID="t1", taskName="登录回归",
        totalCases=196, executeTotal=211, failTotal=6, passRate="96.9%", passTotal=190,
    )

    assert item.model_dump(by_alias=True)["passTotal"] == 190


async def test_flat_list_response_carries_pass_total(monkeypatch):
    monkeypatch.setattr(report_api.settings, "TASK_AGGREGATION_CONFIG", "")

    async def fake_list(db, page, page_size, task_name, business_date):
        return [make_summary("t1", 196, 6)], 1, None

    monkeypatch.setattr(report_service.TestReportSummaryService, "get_list_with_filter", fake_list)

    response = await call_list_endpoint()

    assert response.items[0].pass_total == 190
    assert response.model_dump(by_alias=True)["items"][0]["passTotal"] == 190


async def test_aggregated_list_response_sums_pass_total_of_sub_tasks(monkeypatch):
    monkeypatch.setattr(report_api.settings, "TASK_AGGREGATION_CONFIG", AGGREGATION_ENV)
    group = AggregatedReportSummary("登录模块回归测试", [make_summary("t1", 196, 6), make_summary("t2", 100, 10)])

    async def fake_aggregated_list(db, page, page_size, task_name, business_date):
        return [group], 1, None

    monkeypatch.setattr(report_service.TestReportSummaryService, "get_aggregated_list", fake_aggregated_list)

    response = await call_list_endpoint()

    assert response.items[0].passTotal == 190 + 90  # 196 − 6 + 100 − 10


async def test_summary_detail_of_single_task_carries_pass_total(monkeypatch):
    monkeypatch.setattr(report_api.settings, "TASK_AGGREGATION_CONFIG", "")

    async def fake_summary(db, name):
        return make_summary("t1", 196, 6)

    monkeypatch.setattr(report_service.TestReportSummaryService, "get_aggregated_summary", fake_summary)

    response = await report_api.get_report_summary("t1", db=None)

    assert response.pass_total == 190
    assert response.model_dump(by_alias=True)["passTotal"] == 190


async def test_summary_detail_of_group_sums_pass_total(monkeypatch):
    monkeypatch.setattr(report_api.settings, "TASK_AGGREGATION_CONFIG", AGGREGATION_ENV)
    group = AggregatedReportSummary("登录模块回归测试", [make_summary("t1", 196, 6), make_summary("t2", 100, 10)])

    async def fake_summary(db, name):
        return group

    monkeypatch.setattr(report_service.TestReportSummaryService, "get_aggregated_summary", fake_summary)

    response = await report_api.get_report_summary("登录模块回归测试", db=None)

    assert response.pass_total == 280
    assert response.model_dump(by_alias=True)["passTotal"] == 280
