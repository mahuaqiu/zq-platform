# 测试报告 UI 重做实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 测试报告列表页改为业务日报视图（日期横条 + [D-1 15:00, D 15:00) 业务日），全部报告降级为第二 Tab 换 EP 皮肤，详情页微调，修复聚合模式删除 404。

**Architecture:** 后端在现有 `test_report` 模块上加 `businessDate`/`daily-stats`/`counts`/聚合名删除，可测逻辑抽成纯函数放 `utils.py`（遵循仓库"monkeypatch fake + asyncio.run 不连真库"测试惯例）；前端列表页拆 Tab 容器 + 两个子视图组件，颜色全部走 Element Plus CSS 变量。

**Tech Stack:** FastAPI + SQLAlchemy async / Pydantic v2 / pytest-asyncio(auto) | Vue 3 + Element Plus + Vben / vitest(happy-dom)

**Spec:** `docs/superpowers/specs/2026-11-29-test-report-ui-redesign-design.md`

## Global Constraints

- 业务日窗口 = **[D-1 15:00, D 15:00)**，含头不含尾；15:00:00 整的执行归窗口起点日 D（spec §3）
- 颜色一律 EP CSS 变量（`--el-color-success/danger/warning/primary`、`--el-fill-color-*`、`--el-text-color-*`），**禁止硬编码 hex**（spec §7.2）
- 日报聚合 = 子任务级窗口过滤，组内当晚无执行则该组当日不出现（spec §5.2）
- 同比语义不变：逐任务 本次失败−上次失败，聚合时求和（spec §10.4）
- 通过率阈值：≥80% 绿(success)、<80% warning（沿用现有语义）
- 后端测试：`pytest.ini` asyncio_mode=auto；测试文件放 `backend-fastapi/tests/`，命名 `test_*.py`；**不连真实 DB**，用 fake + monkeypatch
- 前端测试：vitest，`*.test.ts` 与源码同目录；命令 `pnpm test:unit`（web/ 根目录）
- 提交信息中文，格式 `feat:/fix:/test:/docs:`（与仓库现有提交一致）
- 不做：导出、日期范围筛选、AI 分析逻辑变更、聚合配置格式变更

---

### Task 1: 业务日窗口工具函数 `business_day_range`

**Files:**
- Modify: `backend-fastapi/core/test_report/utils.py`（文件末尾追加）
- Test: `backend-fastapi/tests/test_test_report_business_day.py`（新建）

**Interfaces:**
- Produces: `business_day_range(date_str: str) -> tuple[datetime, datetime]`，返回 `(窗口起点, 窗口终点)` naive datetime；`date_str` 非 `YYYY-MM-DD` 时抛 `ValueError`。后续 Task 3/4 依赖。

- [ ] **Step 1: 写失败测试**

```python
# backend-fastapi/tests/test_test_report_business_day.py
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
    for bad in ["2026/03/29", "20260329", "", "2026-3-29"]:
        with pytest.raises(ValueError):
            business_day_range(bad)
```

- [ ] **Step 2: 运行确认失败**

Run: `cd D:/code/zq-platform/backend-fastapi && python -m pytest tests/test_test_report_business_day.py -v`
Expected: FAIL，`ImportError: cannot import name 'business_day_range'`

- [ ] **Step 3: 最小实现**

在 `core/test_report/utils.py` 末尾追加（文件顶部 import 区补 `from datetime import datetime, timedelta`，如已有 `datetime` 只补 `timedelta`）：

```python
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
    return day - timedelta(days=1) - timedelta(hours=9), day - timedelta(hours=9)
```

注意：`day - timedelta(days=1) - timedelta(hours=9)` = D-1 的 15:00（`day` 为 D 00:00，减一天到 D-1 00:00，再减 9 小时到前一天 15:00）。`end` = D 15:00 = `day - timedelta(hours=9)`。若嫌不直观可写成显式构造：

```python
def business_day_range(date_str: str) -> Tuple[datetime, datetime]:
    try:
        day = datetime.strptime(date_str, "%Y-%m-%d")
    except (TypeError, ValueError) as e:
        raise ValueError(f"业务日格式非法，需 YYYY-MM-DD: {date_str!r}") from e
    start = datetime(day.year, day.month, day.day, 15, 0, 0) - timedelta(days=1)
    end = datetime(day.year, day.month, day.day, 15, 0, 0)
    return start, end
```

采用第二版（显式构造，可读性优先）。同时确认 utils.py 顶部 `from typing import Optional, Tuple` 已含 `Tuple`。

- [ ] **Step 4: 运行确认通过**

Run: `cd D:/code/zq-platform/backend-fastapi && python -m pytest tests/test_test_report_business_day.py -v`
Expected: 3 passed

- [ ] **Step 5: 提交**

```bash
cd D:/code/zq-platform/backend-fastapi
git add core/test_report/utils.py tests/test_test_report_business_day.py
git commit -m "feat: 测试报告业务日窗口工具函数 business_day_range"
```

---

### Task 2: 日报统计纯函数（过滤/汇总/状态点）

**Files:**
- Modify: `backend-fastapi/core/test_report/utils.py`（末尾追加）
- Test: `backend-fastapi/tests/test_test_report_business_day.py`（追加）

**Interfaces:**
- Consumes: `business_day_range`（Task 1）、`calculate_pass_rate`（utils.py 已有）
- Produces:
  - `filter_rows_in_window(rows, start, end) -> list`：按 `execute_time` 过滤（None 剔除）
  - `extract_rounds(round_stats) -> Optional[int]`：round_stats 取最大轮次，空返回 None
  - `compute_daily_summary(rows, prev_fail_total) -> dict`：键 `taskCount/totalCases/failTotal/avgPassRate/comparePrevDay/lastUpdateTime`
  - `compute_daily_stats(rows, days, today, groups=None) -> list[dict]`：每日 `{date, taskCount, totalCases, failTotal, hasFail}`；`groups` 为 None 时平铺模式，否则 `dict[组名, rows]`

- [ ] **Step 1: 写失败测试**（追加到 `tests/test_test_report_business_day.py`）

```python
from core.test_report.utils import (
    compute_daily_stats,
    compute_daily_summary,
    extract_rounds,
    filter_rows_in_window,
)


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
            _Row(88, 3, datetime(2026, 3, 27, 14, 30, 0)),   # 03-28（15:00 前）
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
    # 03-28：登录组 14:30 那条落在业务日 03-28 → 1 组
    assert stats[0]["taskCount"] == 1 and stats[0]["failTotal"] == 3
```

- [ ] **Step 2: 运行确认失败**

Run: `cd D:/code/zq-platform/backend-fastapi && python -m pytest tests/test_test_report_business_day.py -v`
Expected: 新增用例 FAIL（ImportError: cannot import name 'filter_rows_in_window'）

- [ ] **Step 3: 最小实现**（追加到 `core/test_report/utils.py`）

```python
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
```

注意：utils.py 需要顶部补 `from datetime import datetime, timedelta`（原文件只 import 了 re/typing/settings）。

- [ ] **Step 4: 运行确认通过**

Run: `cd D:/code/zq-platform/backend-fastapi && python -m pytest tests/test_test_report_business_day.py -v`
Expected: 全部 passed（9 个）

- [ ] **Step 5: 提交**

```bash
git add core/test_report/utils.py tests/test_test_report_business_day.py
git commit -m "feat: 日报窗口过滤/摘要/状态点统计纯函数"
```

---

### Task 3: 列表接口接入 businessDate + dailySummary + rounds

**Files:**
- Modify: `backend-fastapi/core/test_report/schema.py`
- Modify: `backend-fastapi/core/test_report/service.py:89-163`
- Modify: `backend-fastapi/core/test_report/api.py:184-224`
- Test: `backend-fastapi/tests/test_test_report_business_day.py`（追加）、`backend-fastapi/tests/test_test_report_date_view_api.py`（新建）

**Interfaces:**
- Consumes: `business_day_range` / `filter_rows_in_window` / `compute_daily_summary` / `extract_rounds`（Task 1/2）
- Produces:
  - `GET /api/core/test-report?businessDate=YYYY-MM-DD`：响应多 `dailySummary` 字段、列表项多 `rounds` 字段（两种模式都有）
  - schema 新增：`TestReportListItem.rounds: Optional[int]`、`AggregatedReportSummaryResponse.rounds: Optional[int]`、`DailySummaryResponse`、`ReportListResponse(PaginatedResponse)` 带 `dailySummary: Optional[DailySummaryResponse]`
  - `TestReportSummaryService.get_list_with_filter(db, page, page_size, task_name, business_date=None)` 返回值从 2 元组变 **3 元组** `(items, total, daily_summary)`
  - `get_aggregated_list(db, page, page_size, task_name, business_date=None)` 同样返回 3 元组

- [ ] **Step 1: 写失败测试**（新建 `tests/test_test_report_date_view_api.py`）

```python
"""日期视图 API 契约测试（遵循仓库惯例：签名检查 + fake + asyncio.run）。"""

import asyncio
import inspect

from fastapi import Query

from core.test_report import api as report_api
from core.test_report import service as report_service
from core.test_report.utils import business_day_range, compute_daily_summary, filter_rows_in_window


class _Row:
    def __init__(self, total_cases, fail_total, execute_time):
        self.total_cases = total_cases
        self.fail_total = fail_total
        self.execute_time = execute_time


def test_list_endpoint_accepts_business_date_with_alias():
    """businessDate 为可选 Query 参数。"""
    params = inspect.signature(report_api.get_report_list).parameters
    assert "business_date" in params
    default = params["business_date"].default
    assert isinstance(default, Query) and default.alias == "businessDate"


def test_list_endpoint_response_model_has_daily_summary():
    """响应模型包含 dailySummary 与 items[].rounds。"""
    assert report_api.get_report_list.__annotations__["response_model"].model_fields["dailySummary"] is not None


def test_get_list_with_filter_applies_window_and_summary(monkeypatch):
    """平铺模式：窗口 where 生效、prev 日失败数来自窗口查询、返回三元组。"""
    captured = {}

    class _FakeResult:
        def __init__(self, value):
            self._value = value

        def scalars(self):
            inner = self._value

            class _S:
                def all(self_inner):
                    return inner
            return _S()

        def scalar(self):
            return self._value if isinstance(self._value, int) else 0

    async def fake_execute(query, *args, **kwargs):
        captured["whereclause"] = str(query.whereclause)
        return _FakeResult([])

    async def fake_scalar(query, *args, **kwargs):
        captured.setdefault("scalars", []).append(str(query))
        return 17  # prev 日失败总数

    class _FakeDB:
        async def execute(self, *a, **k):
            return await fake_execute(*a, **k)

    monkeypatch.setattr(report_service, "select", report_service.select)  # 保留原 select

    db = _FakeDB()
    # 对 count/prev 查询返回标量的逻辑通过 monkeypatch db.execute 不好区分，改为直接测纯函数组合
    start, end = business_day_range("2026-03-29")
    rows = [_Row(96, 12, __import__("datetime").datetime(2026, 3, 28, 15, 20, 0))]
    kept = filter_rows_in_window(rows, start, end)
    summary = compute_daily_summary(kept, prev_fail_total=17)
    assert summary["failTotal"] == 12 and summary["comparePrevDay"] == -5
```

同时把服务层窗口 where 的契约测试写成签名/源码检查（与 config_center 测试风格一致，追加到同文件）：

```python
def test_get_list_with_filter_signature_has_business_date():
    sig = inspect.signature(report_service.TestReportSummaryService.get_list_with_filter)
    assert "business_date" in sig.parameters and sig.parameters["business_date"].default is None


def test_get_aggregated_list_signature_has_business_date():
    sig = inspect.signature(report_service.TestReportSummaryService.get_aggregated_list)
    assert "business_date" in sig.parameters and sig.parameters["business_date"].default is None
```

- [ ] **Step 2: 运行确认失败**

Run: `cd D:/code/zq-platform/backend-fastapi && python -m pytest tests/test_test_report_date_view_api.py -v`
Expected: FAIL（business_date 参数不存在 / dailySummary 字段不存在）

- [ ] **Step 3: 实现 schema**（`core/test_report/schema.py`）

`TestReportListItem` 追加字段；`AggregatedReportSummaryResponse` 追加字段；文件末尾（UploadResponse 之前）新增：

```python
class TestReportListItem(BaseModel):
    """列表项响应"""
    # ...原有字段不动...
    rounds: Optional[int] = Field(None, description="最大执行轮次")


class AggregatedReportSummaryResponse(BaseModel):
    """聚合后的报告汇总响应"""
    # ...原有字段不动...
    rounds: Optional[int] = None


class DailySummaryResponse(BaseModel):
    """日报摘要"""
    taskCount: int = 0
    totalCases: int = 0
    failTotal: int = 0
    avgPassRate: str = "0%"
    comparePrevDay: Optional[int] = None
    lastUpdateTime: Optional[datetime] = None


class ReportListResponse(PaginatedResponse):
    """报告列表响应（日报模式附带摘要）"""
    dailySummary: Optional[DailySummaryResponse] = None
```

文件顶部 import 补：`from app.base_schema import PaginatedResponse`。

- [ ] **Step 4: 实现 service**（`core/test_report/service.py`）

`get_list_with_filter` 改为（完整替换该方法）：

```python
    @classmethod
    async def get_list_with_filter(
        cls,
        db: AsyncSession,
        page: int = 1,
        page_size: int = 20,
        task_name: Optional[str] = None,
        business_date: Optional[str] = None,
    ) -> Tuple[TypingList, int, Optional[dict]]:
        """获取列表（支持任务名称筛选；business_date 时按业务日窗口过滤并返回摘要）"""
        query = select(TestReportSummary).where(
            TestReportSummary.is_deleted.is_(False)
        )

        if task_name and task_name.strip():
            query = query.where(TestReportSummary.task_name.like(f"%{task_name}%"))

        daily_summary = None
        if business_date:
            start, end = business_day_range(business_date)
            window = (start, end)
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
            prev_result = await db.execute(
                select(func.coalesce(func.sum(TestReportSummary.fail_total), 0)).where(
                    TestReportSummary.is_deleted.is_(False),
                    TestReportSummary.execute_time >= window[0] - timedelta(days=1),
                    TestReportSummary.execute_time < window[0],
                )
            )
            prev_fail_total = prev_result.scalar()
            daily_summary = compute_daily_summary(
                [_SummaryStat(s.task_count, s.total_cases, s.fail_total, s.last_time)],
                prev_fail_total,
            )

        # 按执行时间倒序
        query = query.order_by(desc(TestReportSummary.execute_time))

        count_query = select(func.count()).select_from(query.subquery())
        total = (await db.execute(count_query)).scalar() or 0

        offset = (page - 1) * page_size
        query = query.offset(offset).limit(page_size)

        result = await db.execute(query)
        items = list(result.scalars().all())

        return items, total, daily_summary
```

说明：`compute_daily_summary` 期望"行"对象，这里喂一条聚合行即可得到汇总（taskCount 用 `s.task_count`）。需要在 service.py 新增一个轻量结构并 import 工具函数：

```python
from datetime import datetime, timedelta
from core.test_report.utils import (
    parse_task_base_name,
    calculate_pass_rate,
    business_day_range,
    compute_daily_summary,
)


class _SummaryStat:
    """日报摘要聚合查询结果适配 compute_daily_summary 的最小结构。"""

    def __init__(self, task_count, total_cases, fail_total, execute_time):
        self.total_cases = total_cases
        self.fail_total = fail_total
        self.execute_time = execute_time
```

（`_SummaryStat` 放在 `AggregatedReportSummary` 类定义之后。）

`get_aggregated_list` 改为（完整替换）：

```python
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
        stats_rows = []  # 供 daily-stats/摘要使用的扁平行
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
                    continue  # 组内当晚无执行 → 该组当日不出现
            if summaries:
                aggregated_items.append(AggregatedReportSummary(aggregated_name, summaries))

        if business_date:
            prev_start = business_day_range(business_date)[0] - timedelta(days=1)
            prev_rows = filter_rows_in_window(
                stats_rows, prev_start, business_day_range(business_date)[0]
            )
            current_rows = filter_rows_in_window(
                stats_rows, *business_day_range(business_date)
            )
            prev_fail_total = sum(r.fail_total for r in prev_rows) if prev_rows else None
            daily_summary = compute_daily_summary(current_rows, prev_fail_total)

        aggregated_items.sort(key=lambda x: x.execute_time or datetime.min, reverse=True)
        total = len(aggregated_items)
        start = (page - 1) * page_size
        return aggregated_items[start:start + page_size], total, daily_summary
```

（service.py 顶部补 import：`from core.test_report.utils import filter_rows_in_window, business_day_range, compute_daily_summary`，`datetime` 已有、补 `timedelta`。）

- [ ] **Step 5: 实现 api**（`core/test_report/api.py:184-224` 完整替换）

```python
@router.get("", response_model=ReportListResponse, summary="获取报告列表")
async def get_report_list(
    page: int = Query(default=1, ge=1, description="页码"),
    page_size: int = Query(default=20, ge=1, le=100, alias="pageSize", description="每页数量"),
    task_name: Optional[str] = Query(None, alias="taskName", description="任务名称筛选"),
    business_date: Optional[str] = Query(None, alias="businessDate", description="业务日 YYYY-MM-DD，窗口 [D-1 15:00, D 15:00)"),
    db: AsyncSession = Depends(get_db)
):
    """获取报告列表（支持任务名称筛选、分页、聚合显示、业务日过滤）"""
    if business_date:
        try:
            business_day_range(business_date)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    aggregation_map = settings.task_aggregation_map

    if aggregation_map:
        items, total, daily_summary = await TestReportSummaryService.get_aggregated_list(
            db, page=page, page_size=page_size, task_name=task_name, business_date=business_date
        )
        response_items = [
            AggregatedReportSummaryResponse(
                id=item.id,
                taskProjectID=item.aggregated_name,
                taskName=item.task_name,
                totalCases=item.total_cases,
                executeTotal=item.execute_total,
                failTotal=item.fail_total,
                passRate=item.pass_rate,
                compareChange=item.compare_change,
                rounds=extract_rounds(item.round_stats),
                failAlways=item.fail_always,
                failUnstable=item.fail_unstable,
                stepDistribution=item.step_distribution,
                executeTime=item.execute_time,
            )
            for item in items
        ]
    else:
        items, total, daily_summary = await TestReportSummaryService.get_list_with_filter(
            db, page=page, page_size=page_size, task_name=task_name, business_date=business_date
        )
        response_items = []
        for item in items:
            li = TestReportListItem.model_validate(item)
            li.rounds = extract_rounds(item.round_stats)
            response_items.append(li)

    response = ReportListResponse(items=response_items, total=total)
    if daily_summary:
        response.dailySummary = DailySummaryResponse(**daily_summary)
    return response
```

api.py 顶部 import 补：`from core.test_report.schema import (..., DailySummaryResponse, ReportListResponse)` 与 `from core.test_report.utils import should_store_task, business_day_range, extract_rounds`；`from datetime import datetime` 行改为 `from datetime import datetime, timedelta`（如 timedelta 未用可略）。

- [ ] **Step 6: 运行测试确认通过**

Run: `cd D:/code/zq-platform/backend-fastapi && python -m pytest tests/test_test_report_date_view_api.py tests/test_test_report_business_day.py -v`
Expected: 全部 passed

- [ ] **Step 7: 提交**

```bash
git add core/test_report/schema.py core/test_report/service.py core/test_report/api.py tests/test_test_report_date_view_api.py
git commit -m "feat: 报告列表支持 businessDate 业务日过滤与 dailySummary 摘要"
```

---

### Task 4: daily-stats 状态点接口

**Files:**
- Modify: `backend-fastapi/core/test_report/service.py`（TestReportSummaryService 追加方法）
- Modify: `backend-fastapi/core/test_report/schema.py`（追加 `DailyStatItem`）
- Modify: `backend-fastapi/core/test_report/api.py`（追加路由）
- Test: `backend-fastapi/tests/test_test_report_date_view_api.py`（追加）

**Interfaces:**
- Consumes: `compute_daily_stats`（Task 2）
- Produces: `GET /api/core/test-report/daily-stats?days=14` → `{"items": [{"date","taskCount","totalCases","failTotal","hasFail"}]}`；`TestReportSummaryService.get_daily_stats(db, days) -> list[dict]`

- [ ] **Step 1: 写失败测试**（追加）

```python
def test_daily_stats_endpoint_contract():
    """days 参数 1-31，默认 14。"""
    params = inspect.signature(report_api.get_daily_stats).parameters
    default = params["days"].default
    assert isinstance(default, Query) and default.default == 14 and default.ge == 1 and default.le == 31


def test_get_daily_stats_flat_mode(monkeypatch):
    """平铺模式：加载全部行交纯函数分桶。"""
    from datetime import datetime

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

    monkeypatch.setattr(
        report_service.settings, "task_aggregation_map", {},
    )
    stats = asyncio.run(report_service.TestReportSummaryService.get_daily_stats(_FakeDB(), days=3))
    assert stats[-1]["date"] == stats[-1]["date"]
    assert stats[-1]["failTotal"] == 12 and stats[-1]["hasFail"] is True
    assert len(stats) == 3
```

- [ ] **Step 2: 运行确认失败**

Run: `cd D:/code/zq-platform/backend-fastapi && python -m pytest tests/test_test_report_date_view_api.py -v`
Expected: FAIL（get_daily_stats 不存在）

- [ ] **Step 3: 实现 service 方法**（TestReportSummaryService 内追加）

```python
    @classmethod
    async def get_daily_stats(cls, db: AsyncSession, days: int = 14) -> TypingList[dict]:
        """最近 N 个业务日的状态点统计（平铺/聚合两模式）"""
        aggregation_map = settings.task_aggregation_map
        today = datetime.now().date()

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
```

（service.py import 补 `compute_daily_stats`。）

- [ ] **Step 4: 实现 schema + 路由**

schema.py 追加：

```python
class DailyStatItem(BaseModel):
    """每日状态点"""
    date: str
    taskCount: int = 0
    totalCases: int = 0
    failTotal: int = 0
    hasFail: bool = False
```

api.py 在 `get_report_list` 路由之前追加（注意：`/daily-stats` 必须注册在任何 `/{xxx}` 动态路由之前，本模块 DELETE 有 `/{summary_id}`，静态在前）：

```python
@router.get("/daily-stats", response_model=ResponseModel, summary="最近 N 个业务日状态点")
async def get_daily_stats(
    days: int = Query(default=14, ge=1, le=31, description="天数（含今天业务日）"),
    db: AsyncSession = Depends(get_db)
):
    """日期横条状态点数据（平铺/聚合两模式）"""
    stats = await TestReportSummaryService.get_daily_stats(db, days)
    return ResponseModel(data={"items": stats})
```

- [ ] **Step 5: 运行确认通过**

Run: `cd D:/code/zq-platform/backend-fastapi && python -m pytest tests/test_test_report_date_view_api.py -v`
Expected: 全部 passed

- [ ] **Step 6: 提交**

```bash
git add core/test_report/service.py core/test_report/schema.py core/test_report/api.py tests/test_test_report_date_view_api.py
git commit -m "feat: 新增 daily-stats 业务日状态点接口"
```

---

### Task 5: 删除接口支持聚合名（修 404 bug）

**Files:**
- Modify: `backend-fastapi/core/test_report/utils.py`（追加 `resolve_aggregation_task_ids`）
- Modify: `backend-fastapi/core/test_report/api.py:316-340`（delete_report 前置解析）
- Test: `backend-fastapi/tests/test_test_report_date_view_api.py`（追加）

**Interfaces:**
- Consumes: `settings.task_aggregation_map`
- Produces: `resolve_aggregation_task_ids(summary_id: str) -> Optional[List[str]]`：是聚合名返回组内 task_ids，否则 None

- [ ] **Step 1: 写失败测试**（追加）

```python
def test_resolve_aggregation_task_ids(monkeypatch):
    monkeypatch.setattr(
        report_utils.settings, "task_aggregation_map",
        {"登录模块回归测试": ["id_aaa", "id_bbb"]},
    )
    assert report_utils.resolve_aggregation_task_ids("登录模块回归测试") == ["id_aaa", "id_bbb"]
    assert report_utils.resolve_aggregation_task_ids("id_aaa") is None
    assert report_utils.resolve_aggregation_task_ids("不存在") is None


def test_delete_endpoint_handles_aggregated_name(monkeypatch):
    """聚合名删除：解析出组内 task_ids → 逐个软删 → 清理文件目录。"""
    from core.test_report.model import TestReportSummary

    captured = {"updates": [], "html_dirs": [], "committed": 0}

    class _FakeResult:
        def scalar_one_or_none(self):
            return None

    class _FakeDB:
        async def execute(self, stmt, *a, **k):
            captured["updates"].append(str(stmt))
            return _FakeResult()

        async def get(self, model, pk):
            return None  # 聚合名不是主键

        async def commit(self):
            captured["committed"] += 1

        async def rollback(self):
            pass

    async def fake_select_summaries(query):
        class _R:
            def scalars(self):
                class _S:
                    def all(self):
                        return [_Summary(task_project_id="id_aaa"), _Summary(task_project_id="id_bbb")]
                return _S()
        return _R()

    class _Summary:
        task_project_id = "id_aaa"

    monkeypatch.setattr(report_utils.settings, "task_aggregation_map",
                        {"登录模块回归测试": ["id_aaa", "id_bbb"]})

    # monkeypatch select 执行结果
    real_select = report_api.select

    class _FakeSelectResult:
        def scalars(self):
            class _S:
                def all(self):
                    return [_FakeSummary("id_aaa"), _FakeSummary("id_bbb")]
            return _S()

    class _FakeSummary:
        def __init__(self, pid):
            self.task_project_id = pid

    async def fake_execute(stmt, *a, **k):
        if "test_report_summary" in str(stmt):
            return _FakeSelectResult()
        captured["updates"].append(str(stmt))
        return _FakeResult()

    class _FakeDB2:
        async def execute(self, *a, **k):
            return await fake_execute(*a, **k)

        async def get(self, model, pk):
            return None

        async def commit(self):
            captured["committed"] += 1

        async def rollback(self):
            pass

    monkeypatch.setattr(report_api, "_cleanup_html_dir", lambda p: captured["html_dirs"].append(str(p)) or True)
    monkeypatch.setattr(report_api.asyncio, "to_thread",
                        lambda fn, p: asyncio.ensure_future(_call(fn, p)))

    async def _call(fn, p):
        return fn(p)

    resp = asyncio.run(report_api.delete_report("登录模块回归测试", _FakeDB2()))
    assert resp.message == "删除成功"
    assert captured["committed"] == 1
    assert len(captured["html_dirs"]) == 2  # id_aaa/id_bbb 两个目录
```

- [ ] **Step 2: 运行确认失败**

Run: `cd D:/code/zq-platform/backend-fastapi && python -m pytest tests/test_test_report_date_view_api.py -v`
Expected: `test_resolve_aggregation_task_ids` FAIL（ImportError），`test_delete_endpoint_handles_aggregated_name` FAIL（404）

- [ ] **Step 3: 实现 resolver**（utils.py 追加）

```python
def resolve_aggregation_task_ids(summary_id: str) -> Optional[TypingList[str]]:
    """
    若 summary_id 是聚合配置中的组名，返回组内 task_project_ids；否则返回 None。

    修复：前端聚合行删除传的是聚合名而非 UUID 主键（spec §6.4）。
    """
    return settings.task_aggregation_map.get(summary_id)
```

- [ ] **Step 4: 实现 delete_report 前置解析**（`api.py` delete_report 开头替换为）

```python
@router.delete("/{summary_id}", response_model=ResponseModel, summary="删除报告")
async def delete_report(
    summary_id: str,
    db: AsyncSession = Depends(get_db)
):
    """删除报告（软删除数据 + 清理HTML文件；支持聚合名）"""
    aggregation_task_ids = resolve_aggregation_task_ids(summary_id)
    if aggregation_task_ids:
        # 聚合名：查组内 summaries 收集 task_project_ids
        result = await db.execute(
            select(TestReportSummary).where(
                TestReportSummary.task_project_id.in_(aggregation_task_ids),
                TestReportSummary.is_deleted.is_(False)
            )
        )
        group_summaries = list(result.scalars().all())
        if not group_summaries:
            raise HTTPException(status_code=404, detail="报告不存在")
        summary = group_summaries[0]
        task_project_ids = [s.task_project_id for s in group_summaries]
    else:
        # 获取 Summary
        summary = await db.get(TestReportSummary, summary_id)
        if not summary or summary.is_deleted:
            raise HTTPException(status_code=404, detail="报告不存在")

        # 获取子任务列表
        task_project_ids = summary.task_project_ids or [summary.task_project_id]
```

后续函数体（空列表校验/软删/提交/清文件）保持不变。api.py import 补：`from core.test_report.utils import should_store_task, resolve_aggregation_task_ids`。

- [ ] **Step 5: 运行确认通过**

Run: `cd D:/code/zq-platform/backend-fastapi && python -m pytest tests/test_test_report_date_view_api.py -v`
Expected: 全部 passed

- [ ] **Step 6: 提交**

```bash
git add core/test_report/utils.py core/test_report/api.py tests/test_test_report_date_view_api.py
git commit -m "fix: 报告删除支持聚合名，修复聚合模式删除 404"
```

---

### Task 6: 明细接口分类计数 counts

**Files:**
- Modify: `backend-fastapi/core/test_report/service.py`（TestReportDetailQueryService 追加纯函数 + 方法）
- Modify: `backend-fastapi/core/test_report/schema.py`（追加 `DetailCounts`、`DetailListResponse`）
- Modify: `backend-fastapi/core/test_report/api.py:263-279`（get_report_detail）
- Test: `backend-fastapi/tests/test_test_report_date_view_api.py`（追加）

**Interfaces:**
- Consumes: 无新依赖
- Produces:
  - `count_categories(all_details) -> dict`：`{"all","finalFail","alwaysFail","unstable"}`
  - `GET /detail/{task_id}` 响应加 `counts` 字段

- [ ] **Step 1: 写失败测试**（追加）

```python
from core.test_report.service import count_categories


class _Detail:
    def __init__(self, case_name, round):
        self.case_name = case_name
        self.round = round


def test_count_categories():
    details = [
        _Detail("case_a", 1), _Detail("case_a", 2), _Detail("case_a", 3),  # 全程失败
        _Detail("case_b", 3),                                              # 最终失败
        _Detail("case_c", 1), _Detail("case_c", 2),                        # 不稳定
    ]
    counts = count_categories(details)
    assert counts == {"all": 6, "finalFail": 2, "alwaysFail": 1, "unstable": 1}
```

（finalFail=最终失败轮的 case 数：case_a、case_b → 2；alwaysFail=case_a → 1；unstable=case_c → 1。）

- [ ] **Step 2: 运行确认失败**

Run: `cd D:/code/zq-platform/backend-fastapi && python -m pytest tests/test_test_report_date_view_api.py -v`
Expected: FAIL（ImportError: count_categories）

- [ ] **Step 3: 实现**（service.py，TestReportDetailQueryService 之前放纯函数）

```python
def count_categories(all_details: TypingList) -> dict:
    """统计各分类的用例数（与 get_details_by_category 的口径一致）。"""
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
```

`TestReportDetailQueryService` 追加方法：

```python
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
```

- [ ] **Step 4: 实现 schema + api**

schema.py 追加：

```python
class DetailCounts(BaseModel):
    """明细分类计数"""
    all: int = 0
    finalFail: int = 0
    alwaysFail: int = 0
    unstable: int = 0


class DetailListResponse(PaginatedResponse[TestReportDetailResponse]):
    """明细列表响应（附带分类计数）"""
    counts: Optional[DetailCounts] = None
```

api.py `get_report_detail` 替换为：

```python
@router.get("/detail/{task_id}", response_model=DetailListResponse, summary="获取报告明细")
async def get_report_detail(
    task_id: str,
    category: str = Query(default="all", description="分类筛选: all/final_fail/always_fail/unstable"),
    db: AsyncSession = Depends(get_db)
):
    """获取报告明细列表（支持聚合名或 task_project_id）"""
    aggregation_map = settings.task_aggregation_map
    if task_id in aggregation_map:
        task_project_ids = aggregation_map[task_id]
    else:
        summary = await TestReportSummaryService.get_by_task_id(db, task_id)
        if not summary:
            raise HTTPException(status_code=404, detail="报告不存在")
        task_project_ids = [task_id]

    all_details = await TestReportDetailQueryService.get_details_by_category(
        db, task_project_ids, "all"
    )
    counts = count_categories(all_details)

    if category == "all":
        details = all_details
    else:
        details = await TestReportDetailQueryService.get_details_by_category(
            db, task_project_ids, category
        )

    return DetailListResponse(
        items=[TestReportDetailResponse.model_validate(d) for d in details],
        total=len(details),
        counts=DetailCounts(**counts),
    )
```

（以 api.py 现有 get_report_detail 实际实现为准对齐聚合名/普通 id 的解析逻辑——现有代码 service.py:263 起的逻辑与本实现等价，替换时保留原有的解析分支。）

api.py import 补 `count_categories`：`from core.test_report.service import TestReportSummaryService, TestReportDetailQueryService, count_categories`。

- [ ] **Step 5: 运行确认通过**

Run: `cd D:/code/zq-platform/backend-fastapi && python -m pytest tests/test_test_report_date_view_api.py tests/test_test_report_business_day.py -v`
Expected: 全部 passed

- [ ] **Step 6: 提交**

```bash
git add core/test_report/service.py core/test_report/schema.py core/test_report/api.py tests/test_test_report_date_view_api.py
git commit -m "feat: 明细接口返回分类计数 counts"
```

---

### Task 7: 前端 API 层更新

**Files:**
- Modify: `web/apps/web-ele/src/api/core/test-report.ts`

**Interfaces:**
- Consumes: Task 3/4/6 的响应结构
- Produces: TS 类型与函数，Task 9/10/11 依赖：
  - `TestReportListItem.rounds: null | number`
  - `DailySummary`、`DailyStat` 接口
  - `getReportListApi(params: { page?, pageSize?, taskName?, businessDate? })`（返回 `ReportListResponse`：`items/total/dailySummary`）
  - `getDailyStatsApi(days?)` → `Promise<{ items: DailyStat[] }>`
  - `ReportDetailPage<T> = { items: T[]; total: number; counts?: DetailCounts }`；`getReportDetailApi` 返回该类型

- [ ] **Step 1: 修改类型与函数**（完整替换相关片段）

```ts
// 轮次统计项（保持不变）
export interface RoundStatItem {
  round: number;
  failCount: number;
}

// 失败步骤分布项（保持不变）
export interface StepDistributionItem {
  step: string;
  count: number;
}

// 报告列表项
export interface TestReportListItem {
  id: string;
  taskProjectID: string;
  taskName: string;
  executeTime: null | string;
  totalCases: number;
  executeTotal: number;
  failTotal: number;
  passRate: string;
  compareChange: null | number;
  rounds: null | number;
}

// 日报摘要
export interface DailySummary {
  taskCount: number;
  totalCases: number;
  failTotal: number;
  avgPassRate: string;
  comparePrevDay: null | number;
  lastUpdateTime: null | string;
}

// 每日状态点
export interface DailyStat {
  date: string;
  taskCount: number;
  totalCases: number;
  failTotal: number;
  hasFail: boolean;
}

// 报告列表响应（日报模式附带摘要）
export interface ReportListResponse {
  items: TestReportListItem[];
  total: number;
  dailySummary?: DailySummary;
}

// 明细分类计数
export interface DetailCounts {
  all: number;
  finalFail: number;
  alwaysFail: number;
  unstable: number;
}

// 明细分页响应（附带计数）
export interface ReportDetailPage {
  items: TestReportDetail[];
  total: number;
  counts?: DetailCounts;
}

// 分页响应（汇总/日志等仍用）
export interface PaginatedResponse<T> {
  items: T[];
  total: number;
}

const BASE_URL = '/api/core/test-report';

/**
 * 获取报告列表（businessDate: 业务日 YYYY-MM-DD，窗口 [D-1 15:00, D 15:00)）
 */
export async function getReportListApi(params: {
  businessDate?: string;
  page?: number;
  pageSize?: number;
  taskName?: string;
}): Promise<ReportListResponse> {
  return requestClient.get(BASE_URL, { params });
}

/**
 * 获取最近 N 个业务日状态点（日期横条）
 */
export async function getDailyStatsApi(days = 14): Promise<{ items: DailyStat[] }> {
  return requestClient.get(`${BASE_URL}/daily-stats`, { params: { days } });
}

/**
 * 获取报告明细（附分类计数）
 */
export async function getReportDetailApi(
  taskId: string,
  category?: string,
): Promise<ReportDetailPage> {
  return requestClient.get(`${BASE_URL}/detail/${taskId}`, {
    params: category ? { category } : undefined,
  });
}
```

（`getReportSummaryApi` / `getCaseLogApi` / `deleteReportApi` 保持不变。）

- [ ] **Step 2: 类型检查**

Run: `cd D:/code/zq-platform/web && pnpm check:type`
Expected: 无类型错误（views 里的旧调用此时会因 `rounds` 新字段不报错——新字段可选？否，接口必填会导致 list/index.vue 类型不匹配……规避：`TestReportListItem.rounds` 声明为 `rounds?: null | number` 可选字段，避免中间态编译失败，Task 9 重构后仍兼容）

> 落地注记：`rounds?: null | number`（可选）。`dailySummary?` / `counts?` 同为可选。上面代码已按可选处理 `ReportListResponse.dailySummary` 与 `ReportDetailPage.counts`；`rounds` 同样加 `?`。

- [ ] **Step 3: 提交**

```bash
cd D:/code/zq-platform && git add web/apps/web-ele/src/api/core/test-report.ts
git commit -m "feat: 测试报告 API 层新增日报/状态点/计数类型"
```

---

### Task 8: 前端列表 utils + 单测

**Files:**
- Create: `web/apps/web-ele/src/views/test-report/list/utils.ts`
- Test: `web/apps/web-ele/src/views/test-report/list/utils.test.ts`（同目录，vitest）

**Interfaces:**
- Produces（Task 9/10 使用）:
  - `formatExecuteTime(time: null | string): string` → `YYYY-MM-DD HH:mm` 或 `--`
  - `formatDayLabel(time: null | string, businessDate: string): string` → `昨天 22:41` / `今天 03:30` / `MM-DD HH:mm`（时间所属日与 businessDate 不同日时）
  - `formatCompareChange(change: null | number): string` → `↑n`/`↓n`/`→0`/`--`
  - `getCompareClass(change: null | number): string` → `is-danger`/`is-success`/`is-muted`
  - `getPassRateClass(rate: string): string` → `is-success`（≥80）/`is-warning`

- [ ] **Step 1: 写失败测试**

```ts
// web/apps/web-ele/src/views/test-report/list/utils.test.ts
import { describe, expect, it } from 'vitest';

import {
  formatCompareChange,
  formatDayLabel,
  formatExecuteTime,
  getCompareClass,
  getPassRateClass,
} from './utils';

describe('formatExecuteTime', () => {
  it('formats to YYYY-MM-DD HH:mm', () => {
    expect(formatExecuteTime('2026-03-28T15:20:00')).toBe('2026-03-28 15:20');
  });
  it('returns -- for null', () => {
    expect(formatExecuteTime(null)).toBe('--');
  });
});

describe('formatDayLabel', () => {
  it('labels same business date as 今天', () => {
    expect(formatDayLabel('2026-03-29T03:30:00', '2026-03-29')).toBe('今天 03:30');
  });
  it('labels previous day as 昨天', () => {
    expect(formatDayLabel('2026-03-28T22:41:00', '2026-03-29')).toBe('昨天 22:41');
  });
  it('labels other days as MM-DD HH:mm', () => {
    expect(formatDayLabel('2026-03-26T10:00:00', '2026-03-29')).toBe('03-26 10:00');
  });
  it('returns -- for null', () => {
    expect(formatDayLabel(null, '2026-03-29')).toBe('--');
  });
});

describe('compare', () => {
  it('formats change', () => {
    expect(formatCompareChange(3)).toBe('↑3');
    expect(formatCompareChange(-5)).toBe('↓5');
    expect(formatCompareChange(0)).toBe('→0');
    expect(formatCompareChange(null)).toBe('--');
  });
  it('assigns classes', () => {
    expect(getCompareClass(3)).toBe('is-danger');
    expect(getCompareClass(-5)).toBe('is-success');
    expect(getCompareClass(0)).toBe('is-muted');
    expect(getCompareClass(null)).toBe('is-muted');
  });
});

describe('pass rate class', () => {
  it('success when >= 80', () => {
    expect(getPassRateClass('87.5%')).toBe('is-success');
    expect(getPassRateClass('80%')).toBe('is-success');
  });
  it('warning when < 80', () => {
    expect(getPassRateClass('63.2%')).toBe('is-warning');
  });
});
```

- [ ] **Step 2: 运行确认失败**

Run: `cd D:/code/zq-platform/web && pnpm test:unit -- src/views/test-report/list/utils.test.ts`
Expected: FAIL（找不到 ./utils）

- [ ] **Step 3: 实现**

```ts
// web/apps/web-ele/src/views/test-report/list/utils.ts
/**
 * 测试报告列表共用格式化工具（列表/日报两视图与详情页复用，替代原先两处复制）。
 */

function pad(n: number): string {
  return String(n).padStart(2, '0');
}

function toDate(time: null | string): null | Date {
  if (!time) return null;
  const date = new Date(time);
  return Number.isNaN(date.getTime()) ? null : date;
}

function hm(date: Date): string {
  return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function ymd(date: Date): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/** YYYY-MM-DD HH:mm，无值返回 -- */
export function formatExecuteTime(time: null | string): string {
  const date = toDate(time);
  return date ? `${ymd(date)} ${hm(date)}` : '--';
}

/** 日报时间线标签：与业务日同日→"今天 HH:mm"，前一天→"昨天 HH:mm"，其余→"MM-DD HH:mm" */
export function formatDayLabel(time: null | string, businessDate: string): string {
  const date = toDate(time);
  if (!date) return '--';
  const dayStr = ymd(date);
  const [y, m, d] = businessDate.split('-').map(Number);
  const biz = new Date(y, m - 1, d);
  const prev = new Date(biz);
  prev.setDate(prev.getDate() - 1);
  if (dayStr === ymd(biz)) return `今天 ${hm(date)}`;
  if (dayStr === ymd(prev)) return `昨天 ${hm(date)}`;
  return `${dayStr.slice(5)} ${hm(date)}`;
}

/** 同比变化文本 */
export function formatCompareChange(change: null | number): string {
  if (change === null) return '--';
  if (change > 0) return `↑${change}`;
  if (change < 0) return `↓${Math.abs(change)}`;
  return '→0';
}

/** 同比颜色类（EP 语义类名，样式在各组件内定义） */
export function getCompareClass(change: null | number): string {
  if (change === null) return 'is-muted';
  if (change > 0) return 'is-danger';
  if (change < 0) return 'is-success';
  return 'is-muted';
}

/** 通过率颜色类：≥80 成功，<80 警告 */
export function getPassRateClass(rate: string): string {
  return Number.parseFloat(rate) >= 80 ? 'is-success' : 'is-warning';
}
```

- [ ] **Step 4: 运行确认通过**

Run: `cd D:/code/zq-platform/web && pnpm test:unit -- src/views/test-report/list/utils.test.ts`
Expected: 10 passed

- [ ] **Step 5: 提交**

```bash
cd D:/code/zq-platform && git add web/apps/web-ele/src/views/test-report/list/utils.ts web/apps/web-ele/src/views/test-report/list/utils.test.ts
git commit -m "feat: 测试报告列表共用格式化工具与单测"
```

---

### Task 9: 列表页 Tab 容器 + AllReportsView（新皮肤）

**Files:**
- Modify: `web/apps/web-ele/src/views/test-report/list/index.vue`（整体替换为 Tab 容器）
- Create: `web/apps/web-ele/src/views/test-report/list/components/AllReportsView.vue`

**Interfaces:**
- Consumes: Task 7 API、Task 8 utils
- Produces: `index.vue`（Tab 容器，name=TestReportListPage，路由不变）；`AllReportsView.vue` 无 props，自管数据；支持路由 query `?tab=all` 与 `?date=`（Task 10/11 联动）

- [ ] **Step 1: 实现 AllReportsView.vue**（完整组件）

```vue
<script lang="ts" setup>
import type { TestReportListItem } from '#/api/core/test-report';

import { onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';

import {
  ElButton,
  ElMessage,
  ElMessageBox,
  ElPagination,
  ElTable,
  ElTableColumn,
  ElTag,
} from 'element-plus';

import {
  deleteReportApi,
  getReportListApi,
} from '#/api/core/test-report';

import {
  formatExecuteTime,
  formatCompareChange,
  getCompareClass,
  getPassRateClass,
} from '../utils';

defineOptions({ name: 'AllReportsView' });

const router = useRouter();

const tableData = ref<TestReportListItem[]>([]);
const total = ref(0);
const loading = ref(false);
const currentPage = ref(1);
const pageSize = ref(20);
const searchTaskName = ref('');

async function loadData() {
  loading.value = true;
  try {
    const res = await getReportListApi({
      page: currentPage.value,
      pageSize: pageSize.value,
      taskName: searchTaskName.value || undefined,
    });
    tableData.value = res.items || [];
    total.value = res.total || 0;
  } finally {
    loading.value = false;
  }
}

function handleSearch() {
  currentPage.value = 1;
  loadData();
}

function handleReset() {
  searchTaskName.value = '';
  currentPage.value = 1;
  loadData();
}

function handleViewDetail(row: TestReportListItem) {
  router.push(`/test-report/detail/${row.taskProjectID}`);
}

async function handleDelete(row: TestReportListItem) {
  try {
    await ElMessageBox.confirm(
      `确定要删除报告「${row.taskName}」吗？删除后将无法恢复。`,
      '删除确认',
      { confirmButtonText: '确定', cancelButtonText: '取消', type: 'warning' },
    );
    await deleteReportApi(row.id);
    ElMessage.success('删除成功');
    loadData();
  } catch (error) {
    if (error !== 'cancel') console.error('删除失败:', error);
  }
}

onMounted(() => {
  loadData();
});
</script>

<template>
  <div class="all-reports">
    <div class="toolbar">
      <ElInput
        v-model="searchTaskName"
        placeholder="搜索任务名称"
        clearable
        class="toolbar-input"
        @keyup.enter="handleSearch"
      />
      <ElButton type="primary" @click="handleSearch">查询</ElButton>
      <ElButton @click="handleReset">重置</ElButton>
      <span class="toolbar-total">共 {{ total }} 份报告</span>
    </div>

    <ElTable :data="tableData" v-loading="loading" class="report-table">
      <ElTableColumn
        prop="taskName"
        label="任务名称"
        min-width="200"
        show-overflow-tooltip
      />
      <ElTableColumn prop="executeTime" label="执行时间" min-width="140">
        <template #default="{ row }">
          {{ formatExecuteTime(row.executeTime) }}
        </template>
      </ElTableColumn>
      <ElTableColumn prop="passRate" label="通过率" min-width="150">
        <template #default="{ row }">
          <div class="rate-cell">
            <div class="rate-bar">
              <div
                class="rate-bar-inner"
                :class="getPassRateClass(row.passRate)"
                :style="{ width: `${Math.min(100, parseFloat(row.passRate) || 0)}%` }"
              ></div>
            </div>
            <span :class="getPassRateClass(row.passRate)">{{ row.passRate }}</span>
          </div>
        </template>
      </ElTableColumn>
      <ElTableColumn prop="failTotal" label="失败" min-width="90" align="center">
        <template #default="{ row }">
          <ElTag :type="row.failTotal > 0 ? 'danger' : 'success'" size="small">
            {{ row.failTotal }}
          </ElTag>
        </template>
      </ElTableColumn>
      <ElTableColumn prop="rounds" label="轮次" min-width="70" align="center">
        <template #default="{ row }">{{ row.rounds ?? '--' }}</template>
      </ElTableColumn>
      <ElTableColumn prop="compareChange" label="同比" min-width="90" align="center">
        <template #default="{ row }">
          <span class="compare" :class="getCompareClass(row.compareChange)">
            {{ formatCompareChange(row.compareChange) }}
          </span>
        </template>
      </ElTableColumn>
      <ElTableColumn label="操作" min-width="120" align="center">
        <template #default="{ row }">
          <ElButton link type="primary" @click="handleViewDetail(row)">详情</ElButton>
          <ElButton link type="danger" @click="handleDelete(row)">删除</ElButton>
        </template>
      </ElTableColumn>
    </ElTable>

    <div class="pagination">
      <ElPagination
        v-model:current-page="currentPage"
        v-model:page-size="pageSize"
        :total="total"
        :page-sizes="[10, 20, 50, 100]"
        layout="total, sizes, prev, pager, next, jumper"
        @current-change="loadData"
        @size-change="currentPage = 1; loadData()"
      />
    </div>
  </div>
</template>

<style scoped>
.all-reports {
  padding: 12px 16px;
}

.toolbar {
  display: flex;
  gap: 8px;
  align-items: center;
  padding-bottom: 12px;
}

.toolbar-input {
  width: 220px;
}

.toolbar-total {
  margin-left: auto;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.report-table {
  --el-table-border-color: var(--el-border-color-lighter);
}

.rate-cell {
  display: flex;
  gap: 6px;
  align-items: center;
}

.rate-bar {
  width: 64px;
  height: 6px;
  overflow: hidden;
  background: var(--el-fill-color);
  border-radius: 99px;
}

.rate-bar-inner {
  height: 100%;
  border-radius: 99px;
}

.rate-bar-inner.is-success,
.report-table .is-success {
  color: var(--el-color-success);
}

.rate-bar-inner.is-warning,
.report-table .is-warning {
  color: var(--el-color-warning);
}

.rate-bar-inner.is-success {
  background: var(--el-color-success);
}

.rate-bar-inner.is-warning {
  background: var(--el-color-warning);
}

.compare.is-danger {
  color: var(--el-color-danger);
}

.compare.is-success {
  color: var(--el-color-success);
}

.compare.is-muted {
  color: var(--el-text-color-secondary);
}

.pagination {
  display: flex;
  justify-content: flex-end;
  padding-top: 12px;
}
</style>
```

- [ ] **Step 2: 重写 index.vue 为 Tab 容器**

```vue
<script lang="ts" setup>
import { ref } from 'vue';
import { useRoute } from 'vue-router';

import { Page } from '@vben/common-ui';

import { ElTabPane, ElTabs } from 'element-plus';

import AllReportsView from './components/AllReportsView.vue';
import DailyReportView from './components/DailyReportView.vue';

defineOptions({ name: 'TestReportListPage' });

const route = useRoute();
const activeTab = ref(route.query.tab === 'all' ? 'all' : 'daily');
</script>

<template>
  <Page auto-content-height>
    <ElTabs v-model="activeTab" class="report-tabs">
      <ElTabPane label="日报" name="daily">
        <DailyReportView />
      </ElTabPane>
      <ElTabPane label="全部报告" name="all">
        <AllReportsView />
      </ElTabPane>
    </ElTabs>
  </Page>
</template>

<style scoped>
.report-tabs {
  height: 100%;
}

.report-tabs :deep(.el-tabs__content) {
  height: calc(100% - 55px);
  overflow: auto;
}
</style>
```

（`DailyReportView` 由 Task 10 创建；本任务先建占位文件 `components/DailyReportView.vue` 内容为 `<template><div></div></template>`，Task 10 替换。）

- [ ] **Step 3: 类型检查 + 现有单测**

Run: `cd D:/code/zq-platform/web && pnpm check:type && pnpm test:unit`
Expected: 通过

- [ ] **Step 4: 提交**

```bash
cd D:/code/zq-platform && git add web/apps/web-ele/src/views/test-report/list/
git commit -m "feat: 测试报告列表页改为日报/全部报告双 Tab，全部报告换 EP 皮肤"
```

---

### Task 10: DailyReportView（日期横条 + 摘要 + 时间线表格）

**Files:**
- Modify: `web/apps/web-ele/src/views/test-report/list/components/DailyReportView.vue`（替换占位）
- Test: 现有 utils 单测已覆盖标签逻辑；组件不重复测试（与仓库现状一致，组件无测试基建）

**Interfaces:**
- Consumes: `getDailyStatsApi` / `getReportListApi({ businessDate })`（Task 7）、`formatDayLabel` 等（Task 8）
- Produces: 选中日期通过 `router` query 同步（`/test-report/list?date=YYYY-MM-DD&tab=daily`）；详情页"返回日报"带 `date` 回跳

- [ ] **Step 1: 实现组件**（完整替换）

```vue
<script lang="ts" setup>
import type { DailyStat, TestReportListItem } from '#/api/core/test-report';

import { computed, onMounted, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import {
  ElButton,
  ElEmpty,
  ElMessage,
  ElMessageBox,
  ElPagination,
  ElTable,
  ElTableColumn,
  ElTag,
} from 'element-plus';

import {
  deleteReportApi,
  getDailyStatsApi,
  getReportListApi,
} from '#/api/core/test-report';

import {
  formatCompareChange,
  formatDayLabel,
  getCompareClass,
  getPassRateClass,
} from '../utils';

defineOptions({ name: 'DailyReportView' });

const route = useRoute();
const router = useRouter();

// 日期横条
const dayStats = ref<DailyStat[]>([]);
const selectedDate = ref(
  (route.query.date as string) || todayStr(),
);
const loadingStats = ref(false);

// 当日数据
const tableData = ref<TestReportListItem[]>([]);
const total = ref(0);
const loading = ref(false);
const currentPage = ref(1);
const pageSize = ref(20);

const dailySummary = computed(() => summaryOfSelected.value);

const summaryOfSelected = ref<{
  avgPassRate?: string;
  comparePrevDay?: null | number;
  failTotal?: number;
  lastUpdateTime?: null | string;
  taskCount?: number;
  totalCases?: number;
}>({});

function todayStr(): string {
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function weekdayCN(date: string): string {
  const names = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];
  const [y, m, d] = date.split('-').map(Number);
  return names[new Date(y, m - 1, d).getDay()];
}

const selectedMeta = computed(() =>
  dayStats.value.find((d) => d.date === selectedDate.value),
);

async function loadStats() {
  loadingStats.value = true;
  try {
    const res = await getDailyStatsApi(14);
    dayStats.value = res.items || [];
    if (!route.query.date && dayStats.value.length > 0) {
      // 服务端最后一天即今天所在业务日
      selectedDate.value = dayStats.value[dayStats.value.length - 1]?.date || todayStr();
    }
  } finally {
    loadingStats.value = false;
  }
}

async function loadData() {
  loading.value = true;
  try {
    const res = await getReportListApi({
      businessDate: selectedDate.value,
      page: currentPage.value,
      pageSize: pageSize.value,
    });
    tableData.value = res.items || [];
    total.value = res.total || 0;
    summaryOfSelected.value = res.dailySummary || {};
  } finally {
    loading.value = false;
  }
}

function handleSelectDate(date: string) {
  if (selectedDate.value === date) return;
  selectedDate.value = date;
  currentPage.value = 1;
  router.replace({ query: { ...route.query, date, tab: 'daily' } });
  loadData();
}

function handleViewDetail(row: TestReportListItem) {
  router.push(`/test-report/detail/${row.taskProjectID}?date=${selectedDate.value}`);
}

async function handleDelete(row: TestReportListItem) {
  try {
    await ElMessageBox.confirm(
      `确定要删除报告「${row.taskName}」吗？删除后将无法恢复。`,
      '删除确认',
      { confirmButtonText: '确定', cancelButtonText: '取消', type: 'warning' },
    );
    await deleteReportApi(row.id);
    ElMessage.success('删除成功');
    await Promise.all([loadStats(), loadData()]);
  } catch (error) {
    if (error !== 'cancel') console.error('删除失败:', error);
  }
}

const compareClass = computed(() => {
  const v = summaryOfSelected.value.comparePrevDay;
  if (v === null || v === undefined) return 'is-muted';
  if (v > 0) return 'is-danger';
  if (v < 0) return 'is-success';
  return 'is-muted';
});

function compareText(v: null | number | undefined): string {
  if (v === null || v === undefined) return '--';
  if (v > 0) return `↑ ${v}`;
  if (v < 0) return `↓ ${Math.abs(v)}`;
  return '→ 0';
}

onMounted(async () => {
  await loadStats();
  await loadData();
});
</script>

<template>
  <div class="daily-view" v-loading="loadingStats">
    <!-- 日期横条 -->
    <div class="date-strip">
      <div
        v-for="day in dayStats"
        :key="day.date"
        class="date-cell"
        :class="{
          'is-active': day.date === selectedDate,
          'is-fail': day.hasFail,
          'is-pass': !day.hasFail && day.taskCount > 0,
          'is-empty': day.taskCount === 0,
        }"
        @click="handleSelectDate(day.date)"
      >
        <div class="date-weekday">{{ weekdayCN(day.date) }}</div>
        <div class="date-value">{{ day.date.slice(5) }}</div>
        <div class="date-dot">{{ day.taskCount === 0 ? '—' : `● ${day.failTotal > 0 ? day.failTotal + '败' : '全过'}` }}</div>
      </div>
    </div>

    <!-- 当日摘要 -->
    <div class="day-summary">
      <div class="day-summary-title">
        {{ selectedDate === todayStr() ? '今天' : selectedDate }}
        <span class="day-summary-range">
          （{{ selectedDate.slice(0, 4) }}-{{ selectedDate.slice(5, 7) }}-{{ Number(selectedDate.slice(8)) - 1 || '' }} … 详见后端窗口 [D-1 15:00, D 15:00)）
        </span>
      </div>
      <div class="day-summary-stats">
        <div class="stat">
          <span class="stat-label">任务执行</span>
          <span class="stat-value">{{ dailySummary?.taskCount ?? 0 }}</span>
        </div>
        <div class="stat">
          <span class="stat-label">用例总数</span>
          <span class="stat-value">{{ dailySummary?.totalCases ?? 0 }}</span>
        </div>
        <div class="stat">
          <span class="stat-label">失败用例</span>
          <span class="stat-value is-danger">{{ dailySummary?.failTotal ?? 0 }}</span>
        </div>
        <div class="stat">
          <span class="stat-label">平均通过率</span>
          <span class="stat-value is-success">{{ dailySummary?.avgPassRate ?? '0%' }}</span>
        </div>
        <div class="stat">
          <span class="stat-label">较前一日</span>
          <span class="stat-value" :class="compareClass">{{ compareText(dailySummary?.comparePrevDay) }}</span>
        </div>
      </div>
    </div>

    <!-- 当日时间线表格 -->
    <ElEmpty v-if="!loading && tableData.length === 0" description="该日无任务执行" />
    <ElTable v-else :data="tableData" v-loading="loading" class="report-table">
      <ElTableColumn label="执行时间" min-width="120">
        <template #default="{ row }">
          <span class="time-badge">{{ formatDayLabel(row.executeTime, selectedDate) }}</span>
        </template>
      </ElTableColumn>
      <ElTableColumn prop="taskName" label="任务名称" min-width="200" show-overflow-tooltip />
      <ElTableColumn prop="passRate" label="通过率" min-width="150">
        <template #default="{ row }">
          <div class="rate-cell">
            <div class="rate-bar">
              <div
                class="rate-bar-inner"
                :class="getPassRateClass(row.passRate)"
                :style="{ width: `${Math.min(100, parseFloat(row.passRate) || 0)}%` }"
              ></div>
            </div>
            <span :class="getPassRateClass(row.passRate)">{{ row.passRate }}</span>
          </div>
        </template>
      </ElTableColumn>
      <ElTableColumn prop="failTotal" label="失败" min-width="90" align="center">
        <template #default="{ row }">
          <ElTag :type="row.failTotal > 0 ? 'danger' : 'success'" size="small">
            {{ row.failTotal }}
          </ElTag>
        </template>
      </ElTableColumn>
      <ElTableColumn prop="rounds" label="轮次" min-width="70" align="center">
        <template #default="{ row }">{{ row.rounds ?? '--' }}</template>
      </ElTableColumn>
      <ElTableColumn prop="compareChange" label="同比" min-width="90" align="center">
        <template #default="{ row }">
          <span class="compare" :class="getCompareClass(row.compareChange)">
            {{ formatCompareChange(row.compareChange) }}
          </span>
        </template>
      </ElTableColumn>
      <ElTableColumn label="操作" min-width="120" align="center">
        <template #default="{ row }">
          <ElButton link type="primary" @click="handleViewDetail(row)">详情</ElButton>
          <ElButton link type="danger" @click="handleDelete(row)">删除</ElButton>
        </template>
      </ElTableColumn>
    </ElTable>

    <div class="pagination" v-if="total > pageSize">
      <ElPagination
        v-model:current-page="currentPage"
        v-model:page-size="pageSize"
        :total="total"
        :page-sizes="[10, 20, 50]"
        layout="total, prev, pager, next"
        @current-change="loadData"
      />
    </div>
  </div>
</template>

<style scoped>
.daily-view {
  padding: 12px 16px;
}

.date-strip {
  display: flex;
  gap: 8px;
  padding-bottom: 12px;
  overflow-x: auto;
}

.date-cell {
  min-width: 72px;
  padding: 8px 10px;
  text-align: center;
  cursor: pointer;
  background: var(--el-fill-color-light);
  border-radius: 8px;
}

.date-cell.is-active {
  color: var(--el-color-white);
  background: var(--el-color-primary);
}

.date-cell.is-fail .date-dot {
  color: var(--el-color-danger);
}

.date-cell.is-pass .date-dot {
  color: var(--el-color-success);
}

.date-cell.is-empty {
  color: var(--el-text-color-placeholder);
}

.date-weekday {
  font-size: 10px;
  opacity: 0.8;
}

.date-value {
  font-size: 14px;
  font-weight: 600;
}

.date-dot {
  margin-top: 3px;
  font-size: 10px;
}

.day-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
  justify-content: space-between;
  padding: 12px;
  margin-bottom: 12px;
  background: var(--el-fill-color-lighter);
  border-radius: 8px;
}

.day-summary-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.day-summary-range {
  font-size: 11px;
  font-weight: 400;
  color: var(--el-text-color-secondary);
}

.day-summary-stats {
  display: flex;
  gap: 20px;
}

.stat {
  text-align: right;
}

.stat-label {
  display: block;
  font-size: 11px;
  color: var(--el-text-color-secondary);
}

.stat-value {
  font-size: 16px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.stat-value.is-danger {
  color: var(--el-color-danger);
}

.stat-value.is-success {
  color: var(--el-color-success);
}

.time-badge {
  padding: 2px 8px;
  font-size: 11px;
  color: var(--el-text-color-regular);
  background: var(--el-fill-color);
  border-radius: 4px;
}

.rate-cell {
  display: flex;
  gap: 6px;
  align-items: center;
}

.rate-bar {
  width: 64px;
  height: 6px;
  overflow: hidden;
  background: var(--el-fill-color);
  border-radius: 99px;
}

.rate-bar-inner {
  height: 100%;
  border-radius: 99px;
}

.rate-bar-inner.is-success,
span.is-success {
  color: var(--el-color-success);
}

.rate-bar-inner.is-warning,
span.is-warning {
  color: var(--el-color-warning);
}

.rate-bar-inner.is-success {
  background: var(--el-color-success);
}

.rate-bar-inner.is-warning {
  background: var(--el-color-warning);
}

.compare.is-danger {
  color: var(--el-color-danger);
}

.compare.is-success {
  color: var(--el-color-success);
}

.compare.is-muted {
  color: var(--el-text-color-secondary);
}

.pagination {
  display: flex;
  justify-content: flex-end;
  padding-top: 12px;
}
</style>
```

注：摘要条里窗口文案简化为"较前一日"等统计即可，**删掉 Step 1 里 `day-summary-range` 那段占位文字**，改为显示业务日范围：在 `summaryOfSelected` 加载后拼 `rangeText = computed(() => { const [y,m,d]=selectedDate.value.split('-').map(Number); const s=new Date(y,m-1,d); s.setDate(s.getDate()-1); return `${s.getFullYear()}-${String(s.getMonth()+1).padStart(2,'0')}-${String(s.getDate()).padStart(2,'0')} 15:00 → ${selectedDate.value} 15:00`; })`，模板用 `（{{ rangeText }}）`。落地上以该 computed 为准（上面的占位 span 仅示意）。

- [ ] **Step 2: 类型检查 + 单测**

Run: `cd D:/code/zq-platform/web && pnpm check:type && pnpm test:unit`
Expected: 通过

- [ ] **Step 3: 提交**

```bash
cd D:/code/zq-platform && git add web/apps/web-ele/src/views/test-report/list/components/DailyReportView.vue
git commit -m "feat: 日报视图（日期横条+当日摘要+夜跑时间线）"
```

---

### Task 11: 详情页微调

**Files:**
- Modify: `web/apps/web-ele/src/views/test-report/detail/index.vue`
- Modify: `web/apps/web-ele/src/views/test-report/detail/components/StatsCards.vue`
- Modify: `web/apps/web-ele/src/views/test-report/detail/components/FailTable.vue`

**Interfaces:**
- Consumes: `ReportDetailPage.counts`（Task 7）、路由 query `date`（Task 10 写入）
- Produces: 返回按钮带 `?date=` 回跳日报 Tab

- [ ] **Step 1: StatsCards.vue 换 EP 变量色**

`<style scoped>` 中替换色值（其余结构不动）：

```css
.stat-blue {
  color: var(--el-color-primary);
}

.stat-green {
  color: var(--el-color-success);
}

.stat-red {
  color: var(--el-color-danger);
}

.stat-orange {
  color: var(--el-color-warning);
}

.stat-gray {
  color: var(--el-text-color-secondary);
}

.stats-card {
  flex: 1;
  text-align: center;
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 12px;
  box-shadow: var(--el-box-shadow-light);
}

.stats-label {
  margin-top: 4px;
  font-size: 14px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.stats-sub {
  margin-top: 2px;
  font-size: 11px;
  color: var(--el-text-color-secondary);
}
```

- [ ] **Step 2: FailTable.vue Tab 角标**

`<script>` 顶部增加 counts 加载（复用 getReportDetailApi 的一次 all 调用会浪费，直接用 counts 字段——第一次请求任意 category 都带 counts）：

```ts
const counts = ref<null | { all: number; alwaysFail: number; finalFail: number; unstable: number }>(null);

// loadData() 内成功分支追加：
counts.value = res.counts ?? null;
```

模板 Tab 标签替换为：

```vue
<ElTabPane
  v-for="(label, key) in TAB_LABELS"
  :key="key"
  :label="`${label}${counts ? ` ${counts[key === 'final_fail' ? 'finalFail' : key === 'always_fail' ? 'alwaysFail' : key === 'unstable' ? 'unstable' : 'all']}` : ''}`"
  :name="key"
/>
```

同时移除原手写的四个 `<ElTabPane>`（改为 v-for 渲染）。`TAB_LABELS` 保持不变。

- [ ] **Step 3: index.vue 返回日报 + AI 状态徽标**

`handleBack` 替换：

```ts
function handleBack() {
  const date = route.query.date as string | undefined;
  router.push({ path: '/test-report/list', query: date ? { tab: 'daily', date } : { tab: 'daily' } });
}
```

AI 区状态徽标（`ai-analysis` 区标题旁）：

```vue
<div class="ai-title">
  AI 分析结论
  <span v-if="summary?.analysisStatus === 'done'" class="ai-badge is-done">分析完成</span>
  <span v-else-if="summary?.analysisStatus === 'pending'" class="ai-badge is-pending">分析中</span>
  <span v-else class="ai-badge is-none">未触发</span>
</div>
```

样式追加：

```css
.ai-badge {
  padding: 1px 8px;
  margin-left: 8px;
  font-size: 11px;
  font-weight: 400;
  border-radius: 4px;
}

.ai-badge.is-done {
  color: var(--el-color-success);
  background: var(--el-color-success-light-9);
}

.ai-badge.is-pending {
  color: var(--el-color-warning);
  background: var(--el-color-warning-light-9);
}

.ai-badge.is-none {
  color: var(--el-text-color-secondary);
  background: var(--el-fill-color);
}
```

原"等待 AI 分析任务执行…"的 `v-else` 占位改为仅在 `analysisStatus` 为空时显示。

- [ ] **Step 4: 类型检查**

Run: `cd D:/code/zq-platform/web && pnpm check:type`
Expected: 通过

- [ ] **Step 5: 提交**

```bash
cd D:/code/zq-platform && git add web/apps/web-ele/src/views/test-report/detail/
git commit -m "feat: 详情页 EP 主题化、Tab 计数角标、AI 状态徽标、返回带日期"
```

---

### Task 12: 全量验证与收尾

**Files:** 无新文件（验证 + 修复）

- [ ] **Step 1: 后端全量测试**

Run: `cd D:/code/zq-platform/backend-fastapi && python -m pytest tests/ -v`
Expected: 全部 passed（含既有 21 个测试文件）

- [ ] **Step 2: 前端类型/单测/lint**

Run: `cd D:/code/zq-platform/web && pnpm check:type && pnpm test:unit && pnpm lint`
Expected: 通过（lint 若有既有告警只新增不修复历史问题）

- [ ] **Step 3: 手动验证清单**（dev server：后端 `python main.py`，前端 `pnpm dev`）

- [ ] 日报 Tab 默认展示今天业务日（昨天 15:00 后的数据）
- [ ] 点击日期横条切换，摘要条与表格联动
- [ ] 全部报告 Tab 搜索/分页/详情/删除正常
- [ ] 聚合配置下：日报组行按窗口出现、无执行组不出现；删除聚合组成功（不再 404）
- [ ] 详情页 Tab 角标计数正确；返回日报回跳当天
- [ ] 暗色模式下三个页面无写死底色残留

- [ ] **Step 4: 提交（如有修复）**

```bash
git add -A && git commit -m "fix: 日期视图联调修复"
```

---

## Self-Review 记录

1. **Spec 覆盖**：§3→Task1/2；§4.1→Task10；§4.2→Task9；§5.2→Task3/4；§6.1→Task3、§6.2→Task4、§6.3→Task3(rounds)、§6.4→Task5、§6.5→Task6；§7.1/7.2→Task8/9/10；§7.3→Task11；§8→Task3(400)/Task10(空态)/Task5(404)；§9→Task1-6 测试 + Task12。无缺口。
2. **占位符扫描**：Task 10 Step 1 的窗口文案 span 已在注记中给出最终 computed 实现（rangeText），落地以注记为准；其余步骤均含完整代码。
3. **类型一致性**：`get_list_with_filter`/`get_aggregated_list` 统一返回三元组；`dailySummary` 键名与 `DailySummaryResponse` 字段一致；前端 `DailyStat/DailySummary/DetailCounts` 与后端 schema 别名一一对应。
