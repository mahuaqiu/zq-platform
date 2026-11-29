#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试报告工具函数
"""
import re
from datetime import datetime, timedelta
from typing import List as TypingList, Optional, Tuple

from app.config import settings


def parse_task_base_name(task_name: str) -> str:
    """
    解析任务基础名称（去除日期后缀）

    示例：
    - "登录模块回归测试_2026-03-29" → "登录模块回归测试"
    - "支付模块测试_20260329" → "支付模块测试"
    - "订单测试-2026-03-29" → "订单测试"

    :param task_name: 任务名称
    :return: 任务基础名称
    """
    if not task_name:
        return task_name

    # 匹配常见日期后缀格式
    patterns = [
        r'[_\-\s]+\d{4}[-_]?\d{2}[-_]?\d{2}$',  # _2026-03-29, _20260329, -2026-03-29
        r'[_\-\s]+\d{4}年\d{1,2}月\d{1,2}日$',    # _2026年3月29日
    ]

    result = task_name
    for pattern in patterns:
        result = re.sub(pattern, '', result)

    return result.strip()


def calculate_pass_rate(total: int, fail: int) -> str:
    """
    计算通过率

    :param total: 用例总数
    :param fail: 失败数
    :return: 通过率字符串，如 "90%"
    """
    if total <= 0:
        return "0%"
    passed = total - fail
    rate = (passed / total) * 100
    return f"{rate:.1f}%".replace(".0%", "%")


def format_compare_change(change: Optional[int]) -> Tuple[str, str]:
    """
    格式化同比变化

    :param change: 变化值（正数上升，负数下降，None首次）
    :return: (显示文本, 颜色类)
    """
    if change is None:
        return "--", "text-gray-400"
    if change > 0:
        return f"↑{change}", "text-red-500"
    elif change < 0:
        return f"↓{abs(change)}", "text-green-500"
    else:
        return "→0", "text-gray-500"


def should_store_task(task_project_id: Optional[str]) -> bool:
    """
    检查任务是否应该存储

    根据聚合配置判断：
    - 空配置时存储所有任务
    - 有配置时只存储配置中的子任务
    - 无效参数返回 False（不存储）

    :param task_project_id: 任务项目ID
    :return: 是否应该存储该任务
    """
    # 边界情况：无效参数不存储
    if not task_project_id:
        return False

    aggregation_map = settings.task_aggregation_map
    all_sub_tasks = set()
    for sub_tasks in aggregation_map.values():
        all_sub_tasks.update(sub_tasks)

    if not all_sub_tasks:
        return True

    return task_project_id in all_sub_tasks


def resolve_aggregation_task_ids(summary_id: str) -> Optional[TypingList[str]]:
    """
    若 summary_id 是聚合配置中的组名，返回组内 task_project_ids；否则返回 None。

    修复：前端聚合行删除传的是聚合名而非 UUID 主键（spec §6.4）。
    """
    return settings.task_aggregation_map.get(summary_id)


def business_day_range(date_str: str) -> Tuple[datetime, datetime]:
    """
    计算业务日窗口 [D-1 15:00, D 15:00)，含头不含尾。

    早上看"今天"的日报 = 昨天 15:00 之后到今天 15:00 之前的执行。

    :param date_str: 业务日，格式 YYYY-MM-DD
    :return: (窗口起点, 窗口终点) naive datetime
    :raises ValueError: 日期格式非法
    """
    try:
        day = datetime.strptime(date_str, "%Y-%m-%d")
    except (TypeError, ValueError) as e:
        raise ValueError(f"业务日格式非法，需 YYYY-MM-DD: {date_str!r}") from e
    start = datetime(day.year, day.month, day.day, 15, 0, 0) - timedelta(days=1)
    end = datetime(day.year, day.month, day.day, 15, 0, 0)
    return start, end


def filter_rows_in_window(rows: TypingList, start: datetime, end: datetime) -> TypingList:
    """按 execute_time 过滤 [start, end)，execute_time 为 None 的行剔除。"""
    return [
        r for r in rows
        if r.execute_time is not None and start <= r.execute_time < end
    ]


def extract_rounds(round_stats) -> Optional[int]:
    """从 round_stats 取最大轮次；空返回 None。"""
    if not round_stats:
        return None
    rounds = [item["round"] for item in round_stats if item.get("round")]
    return max(rounds) if rounds else None


def compute_daily_summary(rows: TypingList, prev_fail_total: Optional[int]) -> dict:
    """
    当日摘要：任务数/用例总数/失败用例/平均通过率(按用例加权)/较前一日/最近更新时间。

    taskCount 取 len(rows)，适用于已按窗口过滤后的行列表。
    """
    task_count = len(rows)
    total_cases = sum(r.total_cases for r in rows)
    fail_total = sum(r.fail_total for r in rows)
    last_time = max((r.execute_time for r in rows if r.execute_time), default=None)
    return {
        "taskCount": task_count,
        "totalCases": total_cases,
        "failTotal": fail_total,
        "avgPassRate": calculate_pass_rate(total_cases, fail_total),
        "comparePrevDay": (fail_total - prev_fail_total) if prev_fail_total is not None else None,
        "lastUpdateTime": last_time.isoformat() if last_time else None,
    }


def compute_daily_stats(rows: TypingList, days: int, today, groups: Optional[dict] = None) -> TypingList[dict]:
    """
    最近 N 个业务日的状态点统计。

    :param rows: 全部 summary 行（groups=None 时按平铺统计）
    :param days: 天数（含今天所在的业务日，向前数 N 天）
    :param today: 当前本地 date
    :param groups: 聚合模式传 dict[组名, rows]，taskCount = 当日有执行的组数
    """
    stats = []
    for offset in range(days - 1, -1, -1):
        day = today - timedelta(days=offset)
        start, end = business_day_range(day.strftime("%Y-%m-%d"))
        if groups is None:
            day_rows = filter_rows_in_window(rows, start, end)
            task_count = len(day_rows)
        else:
            day_rows = []
            task_count = 0
            for group_rows in groups.values():
                in_window = filter_rows_in_window(group_rows, start, end)
                if in_window:
                    task_count += 1
                    day_rows.extend(in_window)
        fail_total = sum(r.fail_total for r in day_rows)
        stats.append({
            "date": day.strftime("%Y-%m-%d"),
            "taskCount": task_count,
            "totalCases": sum(r.total_cases for r in day_rows),
            "failTotal": fail_total,
            "hasFail": fail_total > 0,
        })
    return stats