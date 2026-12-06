#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_stats.py
@Desc: 汇总统计口径（按 HTML 文件数）单测
"""
from datetime import datetime, timedelta

from core.test_report.stats import FailRecord, RawStats, compute_summary, is_stale

T0 = datetime(2026, 12, 5, 20, 0, 0)
FAILED = [f"case-{i}" for i in range(15)]  # 第 1 轮失败的 15 条用例


def fails(*cases, step="步骤A"):
    """(用例名, 轮次) 列表 → 失败明细"""
    return [FailRecord(case_name=name, round=round_no, fail_step=step) for name, round_no in cases]


class TestComputeSummary:
    def test_two_rounds_counts_html_files_not_blocks(self):
        """196 条用例：第 1 轮 15 条失败，第 2 轮重跑这 15 条、6 条仍失败 → 用例 196、执行 211"""
        raw = RawStats(
            upload_round_counts={1: 196, 2: 15},
            fail_records=fails(*[(name, 1) for name in FAILED], *[(name, 2) for name in FAILED[:6]]),
        )

        summary = compute_summary(raw)

        assert summary["total_cases"] == 196
        assert summary["execute_total"] == 211
        assert summary["fail_total"] == 6
        assert summary["fail_always"] == 6
        assert summary["fail_unstable"] == 9
        assert summary["round_stats"] == [
            {"round": 1, "fail_count": 15},
            {"round": 2, "fail_count": 6},
        ]
        assert summary["pass_rate"] == "96.9%"
        assert summary["step_distribution"] == [{"step": "步骤A", "count": 21}]

    def test_all_pass_run_is_visible(self):
        """全部通过：用例 196、成功 196、失败 0"""
        raw = RawStats(upload_round_counts={1: 196})

        summary = compute_summary(raw)

        assert summary["total_cases"] == 196
        assert summary["execute_total"] == 196
        assert summary["fail_total"] == 0
        assert summary["fail_always"] == 0
        assert summary["fail_unstable"] == 0
        assert summary["round_stats"] == [{"round": 1, "fail_count": 0}]
        assert summary["pass_rate"] == "100%"

    def test_rerun_all_pass_reports_zero_fail_and_unstable(self):
        """重跑后全部通过：最后一轮来自上传日志，失败 0、不稳定 = 之前失败的用例数"""
        raw = RawStats(
            upload_round_counts={1: 196, 2: 15},
            fail_records=fails(*[(name, 1) for name in FAILED]),
        )

        summary = compute_summary(raw)

        assert summary["fail_total"] == 0
        assert summary["fail_unstable"] == 15
        assert summary["fail_always"] == 0
        assert summary["round_stats"] == [
            {"round": 1, "fail_count": 15},
            {"round": 2, "fail_count": 0},
        ]
        assert summary["pass_rate"] == "100%"

    def test_without_uploads_falls_back_to_failed_case_count(self):
        """没有任何上传记录：用例总数与执行总数都取失败用例数（去重）"""
        raw = RawStats(fail_records=fails(("a", 1), ("b", 1), ("a", 2)))

        summary = compute_summary(raw)

        assert summary["total_cases"] == 2
        assert summary["execute_total"] == 2
        assert summary["fail_total"] == 1
        assert summary["fail_unstable"] == 1
        assert summary["pass_rate"] == "50%"

    def test_no_raw_data_gives_all_zero(self):
        summary = compute_summary(RawStats())

        assert summary["total_cases"] == 0
        assert summary["execute_total"] == 0
        assert summary["fail_total"] == 0
        assert summary["round_stats"] == []
        assert summary["step_distribution"] == []

    def test_round_fail_count_is_distinct_cases(self):
        """同一用例同一轮重复上报只算一条"""
        raw = RawStats(upload_round_counts={1: 3}, fail_records=fails(("a", 1), ("a", 1), ("b", 1)))

        assert compute_summary(raw)["round_stats"] == [{"round": 1, "fail_count": 2}]

    def test_step_distribution_counts_every_failure_record_top_20(self):
        """失败步骤分布按失败记录计数，取前 20"""
        records = [FailRecord(case_name="c", round=1, fail_step="登录超时") for _ in range(30)]
        records += [FailRecord(case_name="c", round=1, fail_step=f"步骤{i}") for i in range(21)]

        raw = RawStats(upload_round_counts={1: 1}, fail_records=records)

        distribution = compute_summary(raw)["step_distribution"]

        assert len(distribution) == 20
        assert distribution[0] == {"step": "登录超时", "count": 30}


class TestRawStatsTimes:
    def test_last_event_time_is_max_of_upload_and_fail_create_time(self):
        raw = RawStats(
            last_upload_time=T0 + timedelta(minutes=30),
            fail_records=[FailRecord(case_name="a", round=1, fail_step="s", create_time=T0 + timedelta(minutes=31))],
        )

        assert raw.last_event_time == T0 + timedelta(minutes=31)

    def test_first_fail_time_falls_back_to_create_time(self):
        raw = RawStats(fail_records=[
            FailRecord(case_name="a", round=1, fail_step="s", fail_time=None, create_time=T0 + timedelta(seconds=3)),
            FailRecord(case_name="b", round=1, fail_step="s", fail_time=T0 + timedelta(seconds=5)),
        ])

        assert raw.first_fail_time == T0 + timedelta(seconds=3)

    def test_has_data(self):
        assert RawStats().has_data is False
        assert RawStats(upload_round_counts={1: 3}).has_data is True
        assert RawStats(fail_records=fails(("a", 1))).has_data is True


class TestIsStale:
    def test_lag_within_threshold_is_not_stale(self):
        """刚好等于阈值不算落后，要「超过」才重算"""
        assert is_stale(T0, T0 + timedelta(seconds=10), 10) is False

    def test_lag_beyond_threshold_is_stale(self):
        assert is_stale(T0, T0 + timedelta(seconds=11), 10) is True

    def test_never_computed_with_raw_data_is_stale(self):
        assert is_stale(None, T0, 10) is True

    def test_without_raw_data_is_not_stale(self):
        """原始记录已清理或从未上报：不算落后"""
        assert is_stale(None, None, 10) is False
        assert is_stale(T0, None, 10) is False
