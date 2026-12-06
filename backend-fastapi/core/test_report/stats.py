#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试报告统计口径 - 纯计算，不碰数据库
"""
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

from core.test_report.utils import calculate_pass_rate


@dataclass(frozen=True)
class FailRecord:
    """一条失败明细里参与统计的字段"""
    case_name: str
    round: int
    fail_step: str
    task_name: Optional[str] = None
    fail_time: Optional[datetime] = None
    create_time: Optional[datetime] = None


@dataclass
class RawStats:
    """一个任务的原始数据（上传日志 + 失败明细）"""

    # 轮次 → 该轮上传的 HTML 文件数
    upload_round_counts: dict = field(default_factory=dict)
    first_upload_time: Optional[datetime] = None
    last_upload_time: Optional[datetime] = None
    upload_task_name: Optional[str] = None
    fail_records: list = field(default_factory=list)

    @property
    def has_data(self) -> bool:
        return bool(self.upload_round_counts) or bool(self.fail_records)

    @property
    def first_fail_time(self) -> Optional[datetime]:
        """最早的失败时间（失败时间为空时退回创建时间）"""
        times = [record.fail_time or record.create_time for record in self.fail_records]
        times = [t for t in times if t]
        return min(times) if times else None

    @property
    def last_event_time(self) -> Optional[datetime]:
        """原始数据的最新时间：上传时间与失败记录创建时间的最大值"""
        times = [self.last_upload_time] + [record.create_time for record in self.fail_records]
        times = [t for t in times if t]
        return max(times) if times else None


def compute_summary(raw: RawStats) -> dict:
    """
    按设计第 4 节的口径计算汇总字段。

    用例总数 / 执行总数按 HTML 文件数（上传日志行数）统计；
    「最后一轮」取上传日志与失败记录里出现过的最大轮次；
    用例的去重键是 case_name。
    """
    upload_round_counts = raw.upload_round_counts
    execute_total = sum(upload_round_counts.values())
    total_cases = upload_round_counts.get(1, 0)

    case_rounds: dict = {}
    for record in raw.fail_records:
        case_rounds.setdefault(record.case_name, set()).add(record.round)

    # 回退：没有任何上传记录时，用例总数与执行总数都取失败用例数（去重）
    if execute_total == 0:
        total_cases = execute_total = len(case_rounds)

    rounds = set(upload_round_counts) | {record.round for record in raw.fail_records}
    last_round = max(rounds) if rounds else 0

    fail_total = sum(1 for failed_in in case_rounds.values() if last_round in failed_in)
    fail_always = sum(
        1 for failed_in in case_rounds.values() if failed_in == set(range(1, last_round + 1))
    )
    fail_unstable = len(case_rounds) - fail_total

    # 各轮失败用例数：按 1..最后一轮 连续列出，没有失败记录的轮次为 0
    round_cases: dict = {}
    for record in raw.fail_records:
        round_cases.setdefault(record.round, set()).add(record.case_name)
    round_stats = [
        {"round": r, "fail_count": len(round_cases.get(r, ()))}
        for r in range(1, last_round + 1)
    ]

    step_counter = Counter(record.fail_step for record in raw.fail_records)

    return {
        "total_cases": total_cases,
        "execute_total": execute_total,
        "fail_total": fail_total,
        "pass_rate": calculate_pass_rate(total_cases, fail_total),
        "round_stats": round_stats,
        "fail_always": fail_always,
        "fail_unstable": fail_unstable,
        "step_distribution": [
            {"step": step, "count": count} for step, count in step_counter.most_common(20)
        ],
    }


def is_stale(
    last_event_time: Optional[datetime],
    raw_latest_time: Optional[datetime],
    threshold_seconds: float,
) -> bool:
    """
    读时校验：汇总是否落后于原始数据。

    落后 = 原始数据比上次重算时新出超过 threshold_seconds；
    或从未重算过（last_event_time 为空）而原始数据存在。
    没有原始数据（已清理或从未上报）不算落后。
    """
    if raw_latest_time is None:
        return False
    if last_event_time is None:
        return True
    return raw_latest_time - last_event_time > timedelta(seconds=threshold_seconds)
