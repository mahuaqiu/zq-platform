"""日期视图 API 契约测试（遵循仓库惯例：签名/模型检查 + fake + asyncio.run，不连真实 DB）。"""

import asyncio
import inspect
from datetime import datetime
from types import SimpleNamespace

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


def test_daily_stats_endpoint_returns_items_without_envelope(monkeypatch):
    """前端请求客户端按响应体原样读取：items 必须在顶层，包一层 code/data 日期横条就取不到数据。"""
    async def fake_stats(db, days):
        return [{"date": "2026-12-06", "taskCount": 1, "totalCases": 3, "failTotal": 1, "hasFail": True}]

    monkeypatch.setattr(report_service.TestReportSummaryService, "get_daily_stats", fake_stats)

    response = asyncio.run(report_api.get_daily_stats(days=14, db=None))

    assert response.model_dump() == {
        "items": [{"date": "2026-12-06", "taskCount": 1, "totalCases": 3, "failTotal": 1, "hasFail": True}]
    }


def test_case_log_endpoint_returns_log_url_without_envelope():
    """用例日志地址同样直接返回：前端读的是 res.logUrl。"""

    class _Result:
        def scalar_one_or_none(self):
            return SimpleNamespace(log_url="http://host/a.html")

    class _Db:
        async def execute(self, *args, **kwargs):
            return _Result()

    response = asyncio.run(report_api.get_case_log("t1", "a", db=_Db()))

    assert response.model_dump() == {"logUrl": "http://host/a.html"}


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

    async def skip_db_repair(*_args, **_kwargs):
        return []

    monkeypatch.setattr(report_service, "ensure_missing_summaries", skip_db_repair)
    monkeypatch.setattr(report_service, "ensure_fresh", skip_db_repair)
    stats = asyncio.run(
        report_service.TestReportSummaryService.get_daily_stats(
            _FakeDB(), days=3, today=datetime(2026, 3, 29).date()
        )
    )
    assert len(stats) == 3
    assert stats[-1]["failTotal"] == 12 and stats[-1]["hasFail"] is True
    assert stats[0]["taskCount"] == 0


AGGREGATION_ENV = '{"登录模块回归测试": ["id_aaa", "id_bbb"]}'


def test_resolve_aggregation_task_ids(monkeypatch):
    monkeypatch.setattr(report_utils.settings, "TASK_AGGREGATION_CONFIG", AGGREGATION_ENV)
    assert report_utils.resolve_aggregation_task_ids("登录模块回归测试") == ["id_aaa", "id_bbb"]
    assert report_utils.resolve_aggregation_task_ids("id_aaa") is None
    assert report_utils.resolve_aggregation_task_ids("不存在") is None


def test_delete_endpoint_handles_aggregated_name(monkeypatch):
    """聚合名删除：解析组内 task_ids → 逐个软删 → 清理文件目录（修 404 bug）。"""
    captured = {"updates": 0, "html_dirs": [], "committed": 0}

    class _GroupSummary:
        def __init__(self, pid):
            self.task_project_id = pid
            self.is_deleted = False

    group_rows = [_GroupSummary("id_aaa"), _GroupSummary("id_bbb")]

    class _FakeResult:
        def scalars(self):
            class _S:
                def all(self):
                    return group_rows
            return _S()

    async def fake_execute(stmt, *a, **k):
        return _FakeResult()

    class _FakeDB:
        async def execute(self, *a, **k):
            if str(k["args"][0] if "args" in k else a[0]).lstrip().upper().startswith("UPDATE"):
                captured["updates"] += 1
            return await fake_execute(*a, **k)

        async def get(self, model, pk):
            return None  # 聚合名不是 UUID 主键，db.get 查不到

        async def commit(self):
            captured["committed"] += 1

        async def rollback(self):
            pass

    monkeypatch.setattr(report_utils.settings, "TASK_AGGREGATION_CONFIG", AGGREGATION_ENV)
    monkeypatch.setattr(
        report_api, "_cleanup_html_dir",
        lambda p: captured["html_dirs"].append(str(p)) or True,
    )

    async def fake_to_thread(fn, *args):
        return fn(*args)

    monkeypatch.setattr(report_api.asyncio, "to_thread", fake_to_thread)

    resp = asyncio.run(report_api.delete_report("登录模块回归测试", _FakeDB()))
    assert resp.message == "删除成功"
    assert captured["committed"] == 1
    assert captured["updates"] == 4  # 2 个 task_id × (Detail + UploadLog)
    assert len(captured["html_dirs"]) == 2


def test_delete_endpoint_aggregated_name_404_when_empty(monkeypatch):
    """聚合名命中配置但组内无 summaries → 404（保持现状语义，spec §8）。"""

    class _EmptyResult:
        def scalars(self):
            class _S:
                def all(self):
                    return []
            return _S()

    class _FakeDB:
        async def execute(self, *a, **k):
            return _EmptyResult()

        async def get(self, model, pk):
            return None

        async def commit(self):
            pass

        async def rollback(self):
            pass

    monkeypatch.setattr(report_utils.settings, "TASK_AGGREGATION_CONFIG", AGGREGATION_ENV)

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(report_api.delete_report("登录模块回归测试", _FakeDB()))
    assert exc_info.value.status_code == 404


def test_count_categories():
    """分类计数口径与 get_details_by_category 一致。"""
    from core.test_report.service import count_categories

    class _Detail:
        def __init__(self, case_name, round):
            self.case_name = case_name
            self.round = round

    details = [
        _Detail("case_a", 1), _Detail("case_a", 2), _Detail("case_a", 3),  # 全程失败
        _Detail("case_b", 3),                                              # 最终失败
        _Detail("case_c", 1), _Detail("case_c", 2),                        # 不稳定
    ]
    counts = count_categories(details)
    assert counts == {"all": 6, "finalFail": 2, "alwaysFail": 1, "unstable": 1}


def test_detail_endpoint_contract_has_counts():
    """明细接口响应模型含 counts 字段（路由级 response_model 校验）。"""
    from core.test_report.schema import DetailListResponse

    assert "counts" in DetailListResponse.model_fields
    detail_route = next(
        r for r in report_api.router.routes
        if getattr(r, "path", "").endswith("/detail/{task_id}")
    )
    assert detail_route.response_model is DetailListResponse
