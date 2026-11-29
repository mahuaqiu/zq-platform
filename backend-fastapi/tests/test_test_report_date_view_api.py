"""日期视图 API 契约测试（遵循仓库惯例：签名/模型检查 + fake + asyncio.run，不连真实 DB）。"""

import asyncio
import inspect
from datetime import datetime

import pytest
from fastapi import Query

from core.test_report import api as report_api
from core.test_report import service as report_service
from core.test_report import utils as report_utils
from core.test_report.schema import AggregatedReportSummaryResponse, ReportListResponse, TestReportListItem
from core.test_report.utils import (
    business_day_range,
    compute_daily_summary,
    filter_rows_in_window,
)


def test_list_endpoint_accepts_business_date_with_alias():
    """businessDate 为可选 Query 参数（与全库 pageSize alias 惯例一致）。"""
    default = inspect.signature(report_api.get_report_list).parameters[
        "business_date"
    ].default
    assert getattr(default, "alias", None) == "businessDate"
    assert default.default is None


def test_list_response_model_has_daily_summary():
    """响应模型包含 dailySummary 字段。"""
    assert "dailySummary" in ReportListResponse.model_fields


def test_list_item_models_have_rounds():
    assert "rounds" in TestReportListItem.model_fields
    assert "rounds" in AggregatedReportSummaryResponse.model_fields


def test_service_signatures_have_business_date():
    for fn in (
        report_service.TestReportSummaryService.get_list_with_filter,
        report_service.TestReportSummaryService.get_aggregated_list,
    ):
        sig = inspect.signature(fn)
        assert "business_date" in sig.parameters
        assert sig.parameters["business_date"].default is None


def test_daily_summary_composition_from_window():
    """窗口过滤 + 摘要的组合口径（service 层拼装前的纯逻辑）。"""
    class _Row:
        def __init__(self, total_cases, fail_total, execute_time):
            self.total_cases = total_cases
            self.fail_total = fail_total
            self.execute_time = execute_time

    start, end = business_day_range("2026-03-29")
    rows = [
        _Row(96, 12, datetime(2026, 3, 28, 15, 20, 0)),
        _Row(64, 0, datetime(2026, 3, 27, 22, 10, 0)),   # 业务日 03-28，不在窗口
    ]
    kept = filter_rows_in_window(rows, start, end)
    summary = compute_daily_summary(kept, prev_fail_total=17)
    assert summary["taskCount"] == 1
    assert summary["failTotal"] == 12
    assert summary["comparePrevDay"] == -5


def test_daily_stats_endpoint_contract():
    """days 默认 14（ge/le 边界由 FastAPI 执行期校验，契约只锁定默认值）。"""
    default = inspect.signature(report_api.get_daily_stats).parameters["days"].default
    assert default.default == 14


def test_get_daily_stats_flat_mode(monkeypatch):
    """平铺模式：加载全部行交纯函数分桶。"""

    class _Row:
        def __init__(self, total_cases, fail_total, execute_time):
            self.total_cases = total_cases
            self.fail_total = fail_total
            self.execute_time = execute_time

    rows = [_Row(96, 12, datetime(2026, 3, 28, 15, 20, 0))]

    class _FakeResult:
        def scalars(self):
            class _S:
                def all(self):
                    return rows
            return _S()

    class _FakeDB:
        async def execute(self, *a, **k):
            return _FakeResult()

    monkeypatch.setattr(report_service.settings, "TASK_AGGREGATION_CONFIG", "")
    stats = asyncio.run(
        report_service.TestReportSummaryService.get_daily_stats(
            _FakeDB(), days=3, today=datetime(2026, 3, 29).date()
        )
    )
    assert len(stats) == 3
    assert stats[-1]["failTotal"] == 12 and stats[-1]["hasFail"] is True
    assert stats[0]["taskCount"] == 0
