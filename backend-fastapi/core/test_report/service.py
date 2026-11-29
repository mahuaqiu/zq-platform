#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试报告服务 - Test Report Service
"""
from typing import List, Optional, Tuple, List as TypingList
from datetime import datetime, timedelta
from collections import Counter

from sqlalchemy import select, func, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.base_service import BaseService
from app.config import settings
from core.test_report.model import TestReportDetail, TestReportSummary, TestReportUploadLog
from core.test_report.schema import FailReportCreate
from core.test_report.utils import (
    parse_task_base_name,
    calculate_pass_rate,
    business_day_range,
    compute_daily_summary,
    compute_daily_stats,
    filter_rows_in_window,
)


class AggregatedReportSummary:
    """聚合后的报告汇总（辅助类）"""

    def __init__(self, aggregated_name: str, summaries: TypingList[TestReportSummary]):
        self.aggregated_name = aggregated_name
        self.task_project_ids = [s.task_project_id for s in summaries]
        self.total_cases = sum(s.total_cases for s in summaries)
        self.execute_total = sum(s.execute_total for s in summaries)
        self.fail_total = sum(s.fail_total for s in summaries)
        self.pass_rate = self._calculate_pass_rate()
        self.execute_time = max((s.execute_time for s in summaries if s.execute_time), default=None)
        self.compare_change = sum(s.compare_change or 0 for s in summaries)
        self.round_stats = self._merge_round_stats(summaries)
        self.fail_always = sum(s.fail_always or 0 for s in summaries)
        self.fail_unstable = sum(s.fail_unstable or 0 for s in summaries)
        self.step_distribution = self._merge_step_distribution(summaries)

    def _calculate_pass_rate(self) -> str:
        if self.total_cases == 0:
            return "0%"
        rate = (self.total_cases - self.fail_total) / self.total_cases * 100
        return f"{rate:.1f}%"

    def _merge_round_stats(self, summaries: TypingList[TestReportSummary]) -> TypingList[dict]:
        merged = {}
        for s in summaries:
            if s.round_stats:
                for item in s.round_stats:
                    r = item['round']
                    if r not in merged:
                        merged[r] = 0
                    merged[r] += item['fail_count']
        return [{'round': r, 'fail_count': c} for r, c in sorted(merged.items())]

    def _merge_step_distribution(self, summaries: TypingList[TestReportSummary]) -> TypingList[dict]:
        merged = {}
        for s in summaries:
            if s.step_distribution:
                for item in s.step_distribution:
                    step = item['step']
                    if step not in merged:
                        merged[step] = 0
                    merged[step] += item['count']
        return [{'step': step, 'count': count} for step, count in sorted(merged.items(), key=lambda x: -x[1])[:20]]

    @property
    def id(self) -> str:
        """返回聚合名作为ID"""
        return self.aggregated_name

    @property
    def task_name(self) -> str:
        """返回聚合名作为任务名"""
        return self.aggregated_name


class TestReportDetailService(BaseService[TestReportDetail, FailReportCreate, FailReportCreate]):
    """失败明细服务"""
    model = TestReportDetail
    excel_columns = {}
    excel_sheet_name = "失败明细"


class TestReportSummaryService(BaseService[TestReportSummary, FailReportCreate, FailReportCreate]):
    """汇总服务"""
    model = TestReportSummary
    excel_columns = {}
    excel_sheet_name = "报告汇总"

    @classmethod
    async def get_list_with_filter(
        cls,
        db: AsyncSession,
        page: int = 1,
        page_size: int = 20,
        task_name: Optional[str] = None,
        business_date: Optional[str] = None,
    ) -> Tuple[TypingList[TestReportSummary], int, Optional[dict]]:
        """获取列表（支持任务名称筛选；business_date 时按业务日窗口过滤并返回摘要）"""
        query = select(TestReportSummary).where(
            TestReportSummary.is_deleted.is_(False)
        )

        if task_name and task_name.strip():
            query = query.where(TestReportSummary.task_name.like(f"%{task_name}%"))

        daily_summary = None
        if business_date:
            start, end = business_day_range(business_date)
            query = query.where(
                TestReportSummary.execute_time >= start,
                TestReportSummary.execute_time < end,
            )

            # 当日摘要：全窗口聚合（不随分页）
            summary_result = await db.execute(
                select(
                    func.count().label("task_count"),
                    func.coalesce(func.sum(TestReportSummary.total_cases), 0).label("total_cases"),
                    func.coalesce(func.sum(TestReportSummary.fail_total), 0).label("fail_total"),
                    func.max(TestReportSummary.execute_time).label("last_time"),
                ).where(
                    TestReportSummary.is_deleted.is_(False),
                    TestReportSummary.execute_time >= start,
                    TestReportSummary.execute_time < end,
                )
            )
            s = summary_result.one()

            # 前一业务日的失败总数（供"较前一日"）
            prev_result = await db.execute(
                select(func.coalesce(func.sum(TestReportSummary.fail_total), 0)).where(
                    TestReportSummary.is_deleted.is_(False),
                    TestReportSummary.execute_time >= start - timedelta(days=1),
                    TestReportSummary.execute_time < start,
                )
            )
            prev_fail_total = prev_result.scalar()

            daily_summary = {
                "taskCount": s.task_count,
                "totalCases": s.total_cases,
                "failTotal": s.fail_total,
                "avgPassRate": calculate_pass_rate(s.total_cases, s.fail_total),
                "comparePrevDay": (s.fail_total - prev_fail_total) if prev_fail_total is not None else None,
                "lastUpdateTime": s.last_time.isoformat() if s.last_time else None,
            }

        # 按执行时间倒序
        query = query.order_by(desc(TestReportSummary.execute_time))

        # 获取总数
        count_query = select(func.count()).select_from(query.subquery())
        total = (await db.execute(count_query)).scalar() or 0

        # 分页
        offset = (page - 1) * page_size
        query = query.offset(offset).limit(page_size)

        result = await db.execute(query)
        items = list(result.scalars().all())

        return items, total, daily_summary

    @classmethod
    async def get_by_task_id(cls, db: AsyncSession, task_id: str) -> Optional[TestReportSummary]:
        """根据 task_id 获取汇总"""
        result = await db.execute(
            select(TestReportSummary).where(
                TestReportSummary.task_project_id == task_id,
                TestReportSummary.is_deleted.is_(False)
            )
        )
        return result.scalar_one_or_none()

    @classmethod
    async def get_daily_stats(
        cls,
        db: AsyncSession,
        days: int = 14,
        today=None,
    ) -> TypingList[dict]:
        """最近 N 个业务日的状态点统计（平铺/聚合两模式；today 供测试注入）"""
        aggregation_map = settings.task_aggregation_map
        today = today or datetime.now().date()

        if not aggregation_map:
            result = await db.execute(
                select(TestReportSummary).where(TestReportSummary.is_deleted.is_(False))
            )
            rows = list(result.scalars().all())
            return compute_daily_stats(rows, days, today)

        groups = {}
        for _name, sub_task_ids in aggregation_map.items():
            result = await db.execute(
                select(TestReportSummary).where(
                    TestReportSummary.task_project_id.in_(sub_task_ids),
                    TestReportSummary.is_deleted.is_(False)
                )
            )
            groups[_name] = list(result.scalars().all())
        all_rows = [r for rows in groups.values() for r in rows]
        return compute_daily_stats(all_rows, days, today, groups=groups)

    @classmethod
    async def get_aggregated_list(
        cls,
        db: AsyncSession,
        page: int = 1,
        page_size: int = 20,
        task_name: Optional[str] = None,
        business_date: Optional[str] = None,
    ) -> Tuple[TypingList, int, Optional[dict]]:
        """获取聚合后的报告列表（business_date 时子任务级窗口过滤，见 spec §5.2）"""
        aggregation_map = settings.task_aggregation_map

        if not aggregation_map:
            items, total, daily_summary = await cls.get_list_with_filter(
                db, page, page_size, task_name, business_date
            )
            return items, total, daily_summary

        daily_summary = None
        aggregated_items = []
        stats_rows = []  # 供日报摘要使用的扁平行
        for aggregated_name, sub_task_ids in aggregation_map.items():
            if task_name and task_name.lower() not in aggregated_name.lower():
                continue
            result = await db.execute(
                select(TestReportSummary).where(
                    TestReportSummary.task_project_id.in_(sub_task_ids),
                    TestReportSummary.is_deleted.is_(False)
                )
            )
            summaries = list(result.scalars().all())
            stats_rows.extend(summaries)

            if business_date:
                start, end = business_day_range(business_date)
                summaries = filter_rows_in_window(summaries, start, end)
                if not summaries:
                    continue  # 组内当晚无执行 → 该组当日不出现（spec §5.2）
            if summaries:
                aggregated_items.append(AggregatedReportSummary(aggregated_name, summaries))

        if business_date:
            start, end = business_day_range(business_date)
            prev_rows = filter_rows_in_window(stats_rows, start - timedelta(days=1), start)
            current_rows = filter_rows_in_window(stats_rows, start, end)
            prev_fail_total = sum(r.fail_total for r in prev_rows) if prev_rows else None
            daily_summary = compute_daily_summary(current_rows, prev_fail_total)

        aggregated_items.sort(key=lambda x: x.execute_time or datetime.min, reverse=True)
        total = len(aggregated_items)
        start = (page - 1) * page_size
        return aggregated_items[start:start + page_size], total, daily_summary

    @classmethod
    async def get_aggregated_summary(cls, db: AsyncSession, name: str):
        """获取聚合后的报告汇总"""
        aggregation_map = settings.task_aggregation_map
        if name in aggregation_map:
            result = await db.execute(
                select(TestReportSummary).where(
                    TestReportSummary.task_project_id.in_(aggregation_map[name]),
                    TestReportSummary.is_deleted.is_(False)
                )
            )
            summaries = list(result.scalars().all())
            if summaries:
                return AggregatedReportSummary(name, summaries)
            return None
        return await cls.get_by_task_id(db, name)

    @classmethod
    async def analyze_summary(cls, db: AsyncSession, task_id: str) -> TestReportSummary:
        """
        执行汇总分析

        :param db: 数据库会话
        :param task_id: 任务执行ID
        :return: 汇总记录
        """
        # 1. 查询所有明细
        result = await db.execute(
            select(TestReportDetail).where(
                TestReportDetail.task_project_id == task_id,
                TestReportDetail.is_deleted.is_(False)
            ).order_by(TestReportDetail.round)
        )
        details = list(result.scalars().all())

        if not details:
            raise ValueError(f"未找到 task_id={task_id} 的明细记录")

        first_detail = details[0]
        task_name = first_detail.task_name

        # 从 UploadLog 统计用例数
        total_result = await db.execute(
            select(func.count()).select_from(TestReportUploadLog).where(
                TestReportUploadLog.task_project_id == task_id,
                TestReportUploadLog.round == 1,
                TestReportUploadLog.is_deleted.is_(False)
            )
        )
        total_cases = total_result.scalar() or 0

        execute_result = await db.execute(
            select(func.count()).select_from(TestReportUploadLog).where(
                TestReportUploadLog.task_project_id == task_id,
                TestReportUploadLog.is_deleted.is_(False)
            )
        )
        execute_total = execute_result.scalar() or 0

        # 2. 统计各轮次失败数
        round_fail_counts = Counter(d.round for d in details)
        max_round = max(round_fail_counts.keys())
        round_stats = [
            {"round": r, "fail_count": round_fail_counts.get(r, 0)}
            for r in range(1, max_round + 1)
        ]

        # 3. 统计最后一轮失败的用例（本轮失败）
        last_round = max_round
        last_round_cases = {d.case_name for d in details if d.round == last_round}
        fail_total = len(last_round_cases)

        # 4. 统计每轮都失败的用例（全程失败）
        all_rounds = set(range(1, max_round + 1))
        case_rounds = {}
        for d in details:
            if d.case_name not in case_rounds:
                case_rounds[d.case_name] = set()
            case_rounds[d.case_name].add(d.round)

        fail_always = sum(
            1 for case_name, rounds in case_rounds.items()
            if rounds == all_rounds
        )

        # 5. 统计不稳定用例（前几轮失败，最后一轮无记录）
        fail_unstable = sum(
            1 for case_name, rounds in case_rounds.items()
            if case_name not in last_round_cases and len(rounds) > 0
        )

        # 6. 统计失败步骤分布
        step_counter = Counter(d.case_fail_step for d in details)
        step_distribution = [
            {"step": step, "count": count}
            for step, count in step_counter.most_common(20)
        ]

        # 7. 计算通过率
        pass_rate = calculate_pass_rate(total_cases, fail_total)

        # 8. 查询上次执行记录
        task_base_name = parse_task_base_name(task_name)
        execute_time = min(d.fail_time or d.sys_create_datetime for d in details)

        last_summary = await db.execute(
            select(TestReportSummary).where(
                TestReportSummary.task_base_name == task_base_name,
                TestReportSummary.execute_time < execute_time,
                TestReportSummary.is_deleted.is_(False)
            ).order_by(desc(TestReportSummary.execute_time)).limit(1)
        )
        last_record = last_summary.scalar_one_or_none()

        compare_change = None
        last_fail_total = None
        if last_record:
            last_fail_total = last_record.fail_total
            compare_change = fail_total - last_fail_total

        # 9. 创建或更新汇总记录
        existing = await cls.get_by_task_id(db, task_id)
        if existing:
            # 更新
            existing.task_base_name = task_base_name
            existing.total_cases = total_cases
            existing.execute_total = execute_total
            existing.fail_total = fail_total
            existing.pass_rate = pass_rate
            existing.compare_change = compare_change
            existing.last_fail_total = last_fail_total
            existing.round_stats = round_stats
            existing.fail_always = fail_always
            existing.fail_unstable = fail_unstable
            existing.step_distribution = step_distribution
            existing.execute_time = execute_time
            existing.last_report_time = datetime.now()
            existing.analysis_status = "pending"
            await db.commit()
            await db.refresh(existing)
            return existing
        else:
            # 创建
            summary = TestReportSummary(
                task_project_id=task_id,
                task_name=task_name,
                task_base_name=task_base_name,
                total_cases=total_cases,
                execute_total=execute_total,
                fail_total=fail_total,
                pass_rate=pass_rate,
                compare_change=compare_change,
                last_fail_total=last_fail_total,
                round_stats=round_stats,
                fail_always=fail_always,
                fail_unstable=fail_unstable,
                step_distribution=step_distribution,
                execute_time=execute_time,
                last_report_time=datetime.now(),
                analysis_status="pending"
            )
            db.add(summary)
            await db.commit()
            await db.refresh(summary)
            return summary


def count_categories(all_details: TypingList) -> dict:
    """统计各分类的用例数（口径与 get_details_by_category 一致）。"""
    case_rounds: dict = {}
    for d in all_details:
        case_rounds.setdefault(d.case_name, set()).add(d.round)

    max_round = max((d.round for d in all_details), default=1)
    all_rounds = set(range(1, max_round + 1))
    last_round_cases = {d.case_name for d in all_details if d.round == max_round}

    return {
        "all": len(all_details),
        "finalFail": len(last_round_cases),
        "alwaysFail": sum(1 for rounds in case_rounds.values() if rounds == all_rounds),
        "unstable": sum(
            1 for case_name, rounds in case_rounds.items()
            if case_name not in last_round_cases
        ),
    }


class TestReportDetailQueryService:
    """明细查询服务"""

    @staticmethod
    async def get_details_by_category(
        db: AsyncSession,
        task_project_ids: TypingList[str],  # 改为列表，支持聚合查询
        category: str = "all"
    ) -> List[TestReportDetail]:
        """
        按分类获取明细（支持多 task_project_id）

        :param db: 数据库会话
        :param task_project_ids: 任务执行ID列表
        :param category: 分类（all/final_fail/always_fail/unstable）
        :return: 明细列表
        """
        # 先获取所有明细
        result = await db.execute(
            select(TestReportDetail).where(
                TestReportDetail.task_project_id.in_(task_project_ids),
                TestReportDetail.is_deleted.is_(False)
            ).order_by(TestReportDetail.round)
        )
        all_details = list(result.scalars().all())

        if category == "all":
            return all_details

        # 统计每个用例出现的轮次
        case_rounds = {}
        case_detail_map = {}  # 记录每个用例最后一条明细
        for d in all_details:
            if d.case_name not in case_rounds:
                case_rounds[d.case_name] = set()
            case_rounds[d.case_name].add(d.round)
            case_detail_map[d.case_name] = d

        max_round = max((d.round for d in all_details), default=1)
        last_round_cases = {d.case_name for d in all_details if d.round == max_round}

        filtered_details = []

        if category == "final_fail":
            # 本轮失败：最后一轮失败的用例
            for case_name in last_round_cases:
                if case_name in case_detail_map:
                    filtered_details.append(case_detail_map[case_name])

        elif category == "always_fail":
            # 全程失败：所有轮次都失败
            all_rounds = set(range(1, max_round + 1))
            for case_name, rounds in case_rounds.items():
                if rounds == all_rounds and case_name in case_detail_map:
                    filtered_details.append(case_detail_map[case_name])

        elif category == "unstable":
            # 不稳定用例：前几轮失败，最后一轮无记录
            for case_name, rounds in case_rounds.items():
                if case_name not in last_round_cases and case_name in case_detail_map:
                    filtered_details.append(case_detail_map[case_name])

        return filtered_details

    @staticmethod
    async def get_category_counts(db: AsyncSession, task_project_ids: TypingList[str]) -> dict:
        """明细分类计数（供详情页 Tab 角标）。"""
        result = await db.execute(
            select(TestReportDetail).where(
                TestReportDetail.task_project_id.in_(task_project_ids),
                TestReportDetail.is_deleted.is_(False)
            )
        )
        return count_categories(list(result.scalars().all()))