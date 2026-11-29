"""测试报告业务日窗口工具函数测试。"""

from datetime import datetime

import pytest

from core.test_report.utils import (
    business_day_range,
    compute_daily_stats,
    compute_daily_summary,
    extract_rounds,
    filter_rows_in_window,
)


def test_business_day_window_start_and_end():
    """业务日 D = [D-1 15:00, D 15:00)。"""
    start, end = business_day_range("2026-03-29")
    assert start == datetime(2026, 3, 28, 15, 0, 0)
    assert end == datetime(2026, 3, 29, 15, 0, 0)


def test_business_day_exact_boundary_belongs_to_window_start():
    """恰好 15:00:00 的执行归窗口起点（含头不含尾）。"""
    start, _ = business_day_range("2026-03-29")
    assert start == datetime(2026, 3, 28, 15, 0, 0)


def test_business_day_invalid_format_raises():
    """斜杠/无分隔/空串非法；strptime 宽松接受非补零日期（如 2026-3-29），无歧义故允许。"""
    for bad in ["2026/03/29", "20260329", "", "abc"]:
        with pytest.raises(ValueError):
            business_day_range(bad)


class _Row:
    """模拟 TestReportSummary 行。"""

    def __init__(self, total_cases, fail_total, execute_time, round_stats=None):
        self.total_cases = total_cases
        self.fail_total = fail_total
        self.execute_time = execute_time
        self.round_stats = round_stats


def test_filter_rows_in_window_inclusive_exclusive():
    rows = [
        _Row(10, 1, datetime(2026, 3, 28, 15, 0, 0)),   # 窗口起点 → 含
        _Row(10, 1, datetime(2026, 3, 28, 16, 30, 0)),  # 窗口内 → 含
        _Row(10, 1, datetime(2026, 3, 29, 15, 0, 0)),   # 窗口终点 → 不含
        _Row(10, 1, None),                              # 无时间 → 剔除
    ]
    start, end = business_day_range("2026-03-29")
    kept = filter_rows_in_window(rows, start, end)
    assert len(kept) == 2
    assert kept[0].execute_time == datetime(2026, 3, 28, 15, 0, 0)


def test_extract_rounds():
    assert extract_rounds([{"round": 1, "fail_count": 5}, {"round": 3, "fail_count": 2}]) == 3
    assert extract_rounds([]) is None
    assert extract_rounds(None) is None


def test_compute_daily_summary():
    rows = [
        _Row(96, 12, datetime(2026, 3, 28, 15, 20, 0)),
        _Row(120, 0, datetime(2026, 3, 28, 18, 45, 0)),
    ]
    s = compute_daily_summary(rows, prev_fail_total=17)
    assert s["taskCount"] == 2
    assert s["totalCases"] == 216
    assert s["failTotal"] == 12
    assert s["avgPassRate"] == "94.4%"  # (216-12)/216 加权
    assert s["comparePrevDay"] == -5
    assert s["lastUpdateTime"] == "2026-03-28T18:45:00"


def test_compute_daily_summary_empty():
    s = compute_daily_summary([], prev_fail_total=None)
    assert s["taskCount"] == 0 and s["avgPassRate"] == "0%" and s["lastUpdateTime"] is None


def test_compute_daily_stats_flat_mode():
    rows = [
        _Row(96, 12, datetime(2026, 3, 28, 15, 20, 0)),   # 业务日 03-29
        _Row(64, 0, datetime(2026, 3, 27, 22, 10, 0)),    # 业务日 03-28
    ]
    stats = compute_daily_stats(rows, days=3, today=datetime(2026, 3, 29).date())
    assert [d["date"] for d in stats] == ["2026-03-27", "2026-03-28", "2026-03-29"]
    assert stats[-1]["taskCount"] == 1 and stats[-1]["failTotal"] == 12 and stats[-1]["hasFail"] is True
    assert stats[-1]["totalCases"] == 96
    assert stats[0]["taskCount"] == 0 and stats[0]["hasFail"] is False


def test_compute_daily_stats_group_mode():
    groups = {
        "登录模块回归测试": [
            _Row(96, 12, datetime(2026, 3, 28, 15, 20, 0)),  # 03-29
            _Row(88, 3, datetime(2026, 3, 27, 16, 0, 0)),    # 03-27 16:00 → 业务日 03-28（跨 15:00 边界）
        ],
        "订单链路回归测试": [
            _Row(64, 0, datetime(2026, 3, 28, 22, 10, 0)),   # 03-29
        ],
    }
    stats = compute_daily_stats(
        groups["登录模块回归测试"] + groups["订单链路回归测试"],
        days=2,
        today=datetime(2026, 3, 29).date(),
        groups=groups,
    )
    # 03-29：登录组的 1 条 + 订单组的 1 条 → 2 组
    assert stats[-1]["taskCount"] == 2
    assert stats[-1]["totalCases"] == 160 and stats[-1]["failTotal"] == 12
    # 03-28：登录组 03-27 16:00 那条（15:00 后）落在业务日 03-28 → 1 组
    assert stats[0]["taskCount"] == 1 and stats[0]["failTotal"] == 3
