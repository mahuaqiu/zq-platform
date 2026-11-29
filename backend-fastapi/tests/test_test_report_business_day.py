"""测试报告业务日窗口工具函数测试。"""

from datetime import datetime

import pytest

from core.test_report.utils import business_day_range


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
