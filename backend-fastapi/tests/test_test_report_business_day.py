"""测试报告业务日窗口工具函数测试。

库里的时间统一存 UTC 裸时间；测试里说的"北京时间几点执行"都用 bjt() 换算成落库值。
窗口函数按业务时区（默认 Asia/Shanghai）划界后再换算回 UTC，两边时基必须一致，
否则归日会整体偏掉一个时差（晚上 15:00~23:00 的执行被归到前一天）。
"""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.config import settings
from core.test_report.utils import (
    business_day_range,
    business_today,
    compute_daily_stats,
    compute_daily_summary,
    extract_rounds,
    filter_rows_in_window,
    to_utc_naive,
)


def bjt(year, month, day, hour, minute=0, second=0) -> datetime:
    """北京时间（业务时区）的执行时刻 → 库里的 UTC 裸时间。"""
    return to_utc_naive(datetime(year, month, day, hour, minute, second))


def test_business_day_window_is_business_local_boundary_in_utc():
    """业务日 D = [D-1 15:00, D 15:00)（业务时区），返回值是换算后的 UTC 裸时间。"""
    start, end = business_day_range("2026-03-29")
    assert start == datetime(2026, 3, 28, 7, 0)  # 03-28 15:00 北京时间
    assert end == datetime(2026, 3, 29, 7, 0)  # 03-29 15:00 北京时间


def test_business_day_exact_boundary_belongs_to_window_start():
    """恰好 15:00:00 的执行归窗口起点（含头不含尾）：03-28 15:00 归 03-29，14:59:59 归 03-28。"""
    prev_start, prev_end = business_day_range("2026-03-28")
    start, end = business_day_range("2026-03-29")
    assert prev_start <= bjt(2026, 3, 28, 14, 59, 59) < prev_end
    assert start <= bjt(2026, 3, 28, 15, 0, 0) < end


@pytest.mark.parametrize("hour", [15, 16, 20, 22, 23])
def test_evening_run_goes_to_next_business_day(hour):
    """03-28 下午/晚上（15:00 之后）的执行归业务日 03-29，不能因为落库是 UTC 被归回 03-28。"""
    execute_time = bjt(2026, 3, 28, hour)
    start, end = business_day_range("2026-03-29")
    assert start <= execute_time < end
    assert execute_time >= business_day_range("2026-03-28")[1]


@pytest.mark.parametrize("hour", [0, 6, 9, 14])
def test_morning_run_stays_in_same_business_day(hour):
    """03-28 15:00 之前的执行（含凌晨）仍归业务日 03-28。"""
    execute_time = bjt(2026, 3, 28, hour)
    start, end = business_day_range("2026-03-28")
    assert start <= execute_time < end


def test_business_day_window_follows_configured_timezone(monkeypatch):
    """业务时区可配置：改成 UTC 后窗口就是 UTC 的 15:00，不依赖服务器本地时区。"""
    monkeypatch.setattr(settings, "TEST_REPORT_BUSINESS_TIMEZONE", "UTC")
    assert business_day_range("2026-03-29") == (
        datetime(2026, 3, 28, 15, 0, 0),
        datetime(2026, 3, 29, 15, 0, 0),
    )


def test_business_day_invalid_format_raises():
    """斜杠/无分隔/空串非法；strptime 宽松接受非补零日期（如 2026-3-29），无歧义故允许。"""
    for bad in ["2026/03/29", "20260329", "", "abc"]:
        with pytest.raises(ValueError):
            business_day_range(bad)


def test_to_utc_naive_treats_naive_as_business_local():
    """Agent 上报的 failTime 是不带时区的北京时间，按业务时区解释。"""
    assert to_utc_naive(datetime(2026, 12, 18, 22, 55)) == datetime(2026, 12, 18, 14, 55)


def test_to_utc_naive_converts_aware_datetime():
    aware = datetime(2026, 12, 18, 22, 55, tzinfo=timezone(timedelta(hours=8)))
    result = to_utc_naive(aware)
    assert result == datetime(2026, 12, 18, 14, 55)
    assert result.tzinfo is None


def test_business_today_uses_configured_timezone(monkeypatch):
    """"今天"按业务时区算：UTC+14 和 UTC-11 的日期永远相差一天，与服务器时区无关。"""
    monkeypatch.setattr(settings, "TEST_REPORT_BUSINESS_TIMEZONE", "Pacific/Kiritimati")
    east = business_today()
    monkeypatch.setattr(settings, "TEST_REPORT_BUSINESS_TIMEZONE", "Pacific/Pago_Pago")
    west = business_today()
    assert east - west == timedelta(days=1)


class _Row:
    """模拟 TestReportSummary 行，execute_time 是库里的 UTC 裸时间。"""

    def __init__(self, total_cases, fail_total, execute_time, round_stats=None):
        self.total_cases = total_cases
        self.fail_total = fail_total
        self.execute_time = execute_time
        self.round_stats = round_stats


def test_filter_rows_in_window_inclusive_exclusive():
    rows = [
        _Row(10, 1, bjt(2026, 3, 28, 15, 0, 0)),   # 窗口起点 → 含
        _Row(10, 1, bjt(2026, 3, 28, 16, 30, 0)),  # 窗口内 → 含
        _Row(10, 1, bjt(2026, 3, 29, 15, 0, 0)),   # 窗口终点 → 不含
        _Row(10, 1, None),                         # 无时间 → 剔除
    ]
    start, end = business_day_range("2026-03-29")
    kept = filter_rows_in_window(rows, start, end)
    assert len(kept) == 2
    assert kept[0].execute_time == datetime(2026, 3, 28, 7, 0, 0)


def test_extract_rounds():
    assert extract_rounds([{"round": 1, "fail_count": 5}, {"round": 3, "fail_count": 2}]) == 3
    assert extract_rounds([]) is None
    assert extract_rounds(None) is None


def test_compute_daily_summary():
    rows = [
        _Row(96, 12, bjt(2026, 3, 28, 15, 20, 0)),
        _Row(120, 0, bjt(2026, 3, 28, 18, 45, 0)),
    ]
    s = compute_daily_summary(rows, prev_fail_total=17)
    assert s["taskCount"] == 2
    assert s["totalCases"] == 216
    assert s["failTotal"] == 12
    assert s["avgPassRate"] == "94.4%"  # (216-12)/216 加权
    assert s["comparePrevDay"] == -5
    assert s["lastUpdateTime"] == "2026-03-28T10:45:00"  # 库里的 UTC 裸时间，接口输出时再标 Z


def test_compute_daily_summary_empty():
    s = compute_daily_summary([], prev_fail_total=None)
    assert s["taskCount"] == 0 and s["avgPassRate"] == "0%" and s["lastUpdateTime"] is None


def test_compute_daily_stats_flat_mode():
    rows = [
        _Row(96, 12, bjt(2026, 3, 28, 15, 20, 0)),   # 业务日 03-29
        _Row(64, 0, bjt(2026, 3, 27, 22, 10, 0)),    # 业务日 03-28
    ]
    stats = compute_daily_stats(rows, days=3, today=date(2026, 3, 29))
    assert [d["date"] for d in stats] == ["2026-03-27", "2026-03-28", "2026-03-29"]
    assert stats[-1]["taskCount"] == 1 and stats[-1]["failTotal"] == 12 and stats[-1]["hasFail"] is True
    assert stats[-1]["totalCases"] == 96
    assert stats[0]["taskCount"] == 0 and stats[0]["hasFail"] is False


def test_compute_daily_stats_group_mode():
    groups = {
        "登录模块回归测试": [
            _Row(96, 12, bjt(2026, 3, 28, 15, 20, 0)),  # 03-29
            _Row(88, 3, bjt(2026, 3, 27, 16, 0, 0)),    # 03-27 16:00 → 业务日 03-28（跨 15:00 边界）
        ],
        "订单链路回归测试": [
            _Row(64, 0, bjt(2026, 3, 28, 22, 10, 0)),   # 03-29
        ],
    }
    stats = compute_daily_stats(
        groups["登录模块回归测试"] + groups["订单链路回归测试"],
        days=2,
        today=date(2026, 3, 29),
        groups=groups,
    )
    # 03-29：登录组的 1 条 + 订单组的 1 条 → 2 组
    assert stats[-1]["taskCount"] == 2
    assert stats[-1]["totalCases"] == 160 and stats[-1]["failTotal"] == 12
    # 03-28：登录组 03-27 16:00 那条（15:00 后）落在业务日 03-28 → 1 组
    assert stats[0]["taskCount"] == 1 and stats[0]["failTotal"] == 3
