# 测试报告汇总重做 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 测试报告汇总改为「上报触发、异步重算、读时兜底」，用例数与执行数按 HTML 文件数统计，去掉每 5 分钟的分析任务，全部通过的执行可见并新增成功总数。

**Architecture:** 上传日志改成「一个 HTML 文件一行」，是所有统计的唯一原始来源；新增纯计算模块 `stats.py` 负责口径，`summary_refresh.py` 负责单任务重算（Postgres 事务级咨询锁保证多进程安全）与读时校验，`refresh_queue.py` 是每个进程一个的异步队列（静默期合并、单飞补算、退避重试）。汇总仍然落库，清理任务在原始记录清空后把汇总冻结。

**Tech Stack:** Python 3.12、FastAPI 0.121、SQLAlchemy 2.0.23（async）、Pydantic 2.12、PostgreSQL（`pg_advisory_xact_lock`）、alembic 1.13、pytest 9 + pytest-asyncio（auto）；前端 Vue 3 + Element Plus + TypeScript。

**设计文档：** `docs/superpowers/specs/2026-12-06-test-report-summary-redesign-design.md`（已确认）。本计划覆盖其第 3～17 节；第 11 节是设计文档未覆盖、制定计划时发现的补充项，已单独标注。

## Global Constraints

- **不执行 `git commit` / `git push`。** 所有改动留在工作区，由用户决定何时提交。本计划每个任务以「检查点」结束，代替提交步骤。
- **测试绝不连真实数据库或 Redis。** 需要会话的测试用内存 sqlite 夹具 `report_db`；凡是改动到会自己使用 `AsyncSessionLocal` 的模块，测试里把该模块手里的工厂换成内存库，并把 `app.database.AsyncSessionLocal` 换成直接报错的替身（Task 9、Task 10 有现成写法）。
- **不新增任何 Python / npm 依赖。**
- **后端命令一律在 `backend-fastapi/` 目录下执行**，用 `python -m pytest -q -p no:cacheprovider <文件>`、`python -m ruff check <文件>`。
- **模型类名以 `Test` 开头**（`TestReportSummary` 等），直接 import 进测试模块会被 pytest 当成测试类收集并告警；测试里一律 `from core.test_report import model as report_model` 后用别名引用。
- **测试数据先落库再调被测函数**：`add_*` 造完数据后 `await seed(db)`。被测代码走回滚路径时，会把还挂在会话里的测试数据一起撤销。
- **口径固定值**（设计文档第 4 节）：`total_cases` = 第 1 轮上传的 HTML 文件数；`execute_total` = 所有轮次上传的 HTML 文件数；最后一轮 = 上传日志与失败记录里出现过的最大轮次；用例去重键是 `case_name`；没有任何上传记录时两者都取失败用例数（去重）；`pass_rate` = 用例总数 − 最终失败。
- **配置项默认值**：`TEST_REPORT_REFRESH_DEBOUNCE_SECONDS = 2`、`TEST_REPORT_REFRESH_MAX_RETRIES = 5`、`TEST_REPORT_READ_REPAIR_THRESHOLD_SECONDS = 10`、`TEST_REPORT_UPLOAD_LOG_CLEANUP_DAYS = 30`。
- **迁移标识**：新迁移 `revision = 'c3e5a7f9b1d2'`，`down_revision = 'b2d4e6f8a0c1'`（当前唯一 head），迁移后仍必须只有一个 head。新唯一索引名 `idx_task_round_block_file`，删除的旧索引名 `idx_task_round_block`，`upload_time` 索引名 `ix_test_report_upload_log_upload_time`。
- **保持不动**：`ai_analysis` / `analysis_status`（新建汇总沿用列默认值 `pending`，更新时不改）；`/daily-stats` 不做读时校验；聚合配置 `TASK_AGGREGATION_CONFIG` 的格式与 `should_store_task` 行为；详情页以外的页面。
- **旧调度任务**：`code = test_report_analyze` 的记录在各环境的任务表里由重置脚本删除（有则删、无则跳过），代码、种子数据、配置项里不再有任何残留。
- **前端命令在 `web/` 目录下执行**：`pnpm check:type`、`pnpm exec eslint <文件>`。`passTotal` 是必填字段 `number`。

## 文件结构

| 操作 | 路径（相对 `backend-fastapi/`，另注明者除外） | 职责 | 所在任务 |
|------|------|------|------|
| 修改 | `core/test_report/model.py` | 上传日志加 `task_name`、唯一键换成四列；汇总加 `last_event_time`、`raw_purged_at`、只读属性 `pass_total` | 1、8 |
| 新建 | `alembic/versions/c3e5a7f9b1d2_test_report_summary_refresh.py` | 结构迁移 | 1 |
| 新建 | `core/test_report/stats.py` | 纯计算：原始数据装载结构、口径计算、落后判断 | 3 |
| 新建 | `core/test_report/summary_refresh.py` | 单任务重算、读时校验 | 4、5 |
| 新建 | `core/test_report/refresh_queue.py` | 每进程一个的刷新队列与应用启停入口 | 6 |
| 修改 | `core/test_report/service.py` | 列表与详情接入读时校验；删除 `analyze_summary`；分类口径对齐 | 5、8、9、11 |
| 修改 | `core/test_report/api.py` | 上传日志按文件留痕、`taskName`、入队触发、`passTotal`、分类口径 | 7、8、11 |
| 修改 | `core/test_report/schema.py` | 响应新增 `passTotal` | 8 |
| 修改 | `core/test_report/scheduler.py` | 删除分析任务；清理任务扩展上传日志与冻结 | 9 |
| 修改 | `app/config.py`、`env/example.env` | 4 个新配置项，删除 `ANALYZE_TIMEOUT_MINUTES` | 2 |
| 修改 | `main.py` | 应用启动 / 关闭时启停刷新队列 | 6 |
| 修改 | `scripts/init_scheduler_jobs.py`、`db_init.json` | 移除旧分析任务的种子 | 9 |
| 新建 | `scripts/reset_test_report.py` | 一次性重置脚本（幂等） | 10 |
| 修改 | `tests/conftest.py`，新建 `tests/report_test_support.py` | 测试夹具与造数辅助 | 4 |
| 新建 | `tests/test_test_report_*.py` 共 11 个文件 | 每个任务对应的单测 | 1～11 |
| 修改 | `web/apps/web-ele/src/api/core/test-report.ts` | 类型新增 `passTotal` | 12 |
| 修改 | `web/apps/web-ele/src/views/test-report/detail/components/StatsCards.vue` | 新增「成功总数」卡片 | 12 |

## 制定计划时的几个决定

1. **静默期的实现**：任务取出后先等待，但**真正开始计算之前才出队**。这样静默期内到达的同任务上报被即将进行的这次计算吸收；而计算进行中到达的上报会让任务重新入队，算完后补算一次（单飞）。
2. **重试等待不阻塞队头**：重试中的任务带着「最早可重试时刻」留在队列里，消费者跳过它先处理别的到期任务。
3. **`passTotal` 用模型上的只读属性**（`TestReportSummary.pass_total`，Python property，不是列）。「先 `model_validate` 再赋值」行不通——必填字段在校验阶段就取不到值。
4. **种子数据同时移除旧任务的执行日志**：`db_init.json` 里除 1 条任务记录外，还有 932 条 `job_code = test_report_analyze` 的执行日志，一并移除（共 24,271 行，纯删除）。
5. **补充项（Task 11）**：详情页的「本轮失败 / 不稳定」分类原来从失败记录推「最后一轮」，重跑后全部通过的执行会显示成「本轮失败 15、不稳定 0」，与新的汇总（失败 0、不稳定 15）矛盾。设计文档未覆盖，本计划补上。
6. **`api.py` 导入块里两个改动前就存在的未使用导入**（`PaginatedResponse`、`count_categories`）在 Task 7 顺手移除，否则该文件的 ruff 校验过不了。`tests/test_test_report_date_view_api.py` 里还有一个同类问题，不在本次范围，不动。

## 验证情况

后端部分的全部代码与命令，已在仓库之外的临时副本里按下面的任务顺序完整执行过一遍：新增 87 个用例，全量 `260 passed`，迁移后 `alembic heads` 为单 head。前端部分（Task 12）改动很小，在执行时用类型检查和 lint 验证。

---

### Task 1: 模型与数据库迁移

**Files:**
- Modify: `backend-fastapi/core/test_report/model.py`
- Create: `backend-fastapi/alembic/versions/c3e5a7f9b1d2_test_report_summary_refresh.py`
- Test: `backend-fastapi/tests/test_test_report_migration.py`

**Interfaces:**
- Consumes: 无（首个任务）。
- Produces:
  - `TestReportSummary` 新增列 `last_event_time: DateTime NULL`、`raw_purged_at: DateTime NULL`
  - `TestReportUploadLog` 新增列 `task_name: String(100) NULL`、`upload_time` 索引；唯一索引 `idx_task_round_block_file (task_project_id, round, testcase_block_id, file_name)`
  - 迁移 `revision = 'c3e5a7f9b1d2'`（后续 Task 10 的脚本断言依赖「head 是它」）

- [ ] **Step 1: 写失败的测试**

新建 `backend-fastapi/tests/test_test_report_migration.py`：

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_migration.py
@Desc: 汇总重做的迁移内容（打桩 alembic.op 记录调用，不连数据库）
"""
import importlib.util
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

# 模型类名以 Test 开头，直接 import 进测试模块会被 pytest 当成测试类收集，统一用模块别名引用
from core.test_report import model as report_model

BACKEND_DIR = Path(__file__).resolve().parents[1]
MIGRATION_FILE = BACKEND_DIR / "alembic" / "versions" / "c3e5a7f9b1d2_test_report_summary_refresh.py"


class FakeOp:
    """记录 alembic.op 上的调用"""

    def __init__(self):
        self.calls = []

    def f(self, name):
        # 迁移用 op.f() 包裹约定命名的索引名，这里原样返回、不计入调用
        return name

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.calls.append((name, args, kwargs))

        return record


def load_migration():
    spec = importlib.util.spec_from_file_location("test_report_summary_refresh_migration", MIGRATION_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.op = FakeOp()
    return module


def summarize(calls):
    """把 op 调用压成可断言的摘要：列对象只看名字、长度、是否可空"""
    summary = []
    for name, args, kwargs in calls:
        args = list(args)
        if name == "add_column":
            column = args[1]
            args[1] = (column.name, getattr(column.type, "length", None), column.nullable)
        summary.append((name, *args, kwargs))
    return summary


def test_upgrade_changes_upload_log_and_summary():
    migration = load_migration()

    migration.upgrade()

    assert summarize(migration.op.calls) == [
        ("drop_index", "idx_task_round_block", {"table_name": "test_report_upload_log"}),
        ("create_index", "idx_task_round_block_file", "test_report_upload_log",
         ["task_project_id", "round", "testcase_block_id", "file_name"], {"unique": True}),
        ("add_column", "test_report_upload_log", ("task_name", 100, True), {}),
        ("create_index", "ix_test_report_upload_log_upload_time", "test_report_upload_log",
         ["upload_time"], {"unique": False}),
        ("add_column", "test_report_summary", ("last_event_time", None, True), {}),
        ("add_column", "test_report_summary", ("raw_purged_at", None, True), {}),
    ]


def test_downgrade_restores_previous_structure():
    migration = load_migration()

    migration.downgrade()

    assert summarize(migration.op.calls) == [
        ("drop_column", "test_report_summary", "raw_purged_at", {}),
        ("drop_column", "test_report_summary", "last_event_time", {}),
        ("drop_index", "ix_test_report_upload_log_upload_time", {"table_name": "test_report_upload_log"}),
        ("drop_column", "test_report_upload_log", "task_name", {}),
        ("drop_index", "idx_task_round_block_file", {"table_name": "test_report_upload_log"}),
        ("create_index", "idx_task_round_block", "test_report_upload_log",
         ["task_project_id", "round", "testcase_block_id"], {"unique": True}),
    ]


def test_migration_follows_current_head_and_leaves_single_head(monkeypatch):
    monkeypatch.chdir(BACKEND_DIR)
    script = ScriptDirectory.from_config(Config(str(BACKEND_DIR / "alembic.ini")))
    migration = load_migration()

    assert migration.down_revision == "b2d4e6f8a0c1"
    assert script.get_heads() == [migration.revision]


def test_models_match_the_migrated_structure():
    upload_log = report_model.TestReportUploadLog.__table__

    unique_indexes = [index for index in upload_log.indexes if index.unique]
    assert [index.name for index in unique_indexes] == ["idx_task_round_block_file"]
    assert [column.name for column in unique_indexes[0].columns] == [
        "task_project_id", "round", "testcase_block_id", "file_name",
    ]
    assert "upload_time" in {
        column.name for index in upload_log.indexes for column in index.columns
    }
    assert upload_log.columns["task_name"].nullable is True
    assert upload_log.columns["task_name"].type.length == 100

    summary_columns = report_model.TestReportSummary.__table__.columns
    assert {"last_event_time", "raw_purged_at"} <= set(summary_columns.keys())
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_migration.py -q -p no:cacheprovider`

Expected: `4 failed`（迁移文件还不存在，模型也还是旧结构）。

- [ ] **Step 3: 改模型**

`backend-fastapi/core/test_report/model.py`，两处修改。

第一处，`TestReportSummary` 的两条注释写明新口径：

```python
# 旧
    total_cases = Column(Integer, nullable=False, comment="用例总数（从UploadLog统计）")
    execute_total = Column(Integer, nullable=False, default=0, comment="执行总数")  # 新增
# 新
    total_cases = Column(Integer, nullable=False, comment="用例总数（第1轮上传的HTML文件数）")
    execute_total = Column(Integer, nullable=False, default=0, comment="执行总数（所有轮次上传的HTML文件数）")  # 新增
```

第二处，从 `TestReportSummary` 的 `execute_time` 一行起，到文件末尾（整个 `TestReportUploadLog` 类）替换为：

```python
    execute_time = Column(DateTime, nullable=True, index=True, comment="执行时间")
    last_report_time = Column(DateTime, nullable=True, index=True, comment="最后上报时间")
    last_event_time = Column(DateTime, nullable=True, comment="最近一次重算时原始数据的最新时间，读时校验用")  # 新增
    raw_purged_at = Column(DateTime, nullable=True, comment="原始记录被清理的时间，非空后汇总冻结不再重算")  # 新增


class TestReportUploadLog(BaseModel):
    """测试报告上传日志表（一行 = 一个 HTML 文件 = 一条用例的一次执行）"""
    __tablename__ = "test_report_upload_log"

    task_project_id = Column(String(21), nullable=False, index=True, comment="任务项目ID")
    round = Column(Integer, nullable=False, comment="执行轮次")
    testcase_block_id = Column(String(200), nullable=False, comment="用例块ID")
    file_name = Column(String(100), nullable=False, comment="文件名")
    file_url = Column(String(500), nullable=False, comment="文件访问URL")
    upload_time = Column(DateTime, nullable=False, server_default=func.now(), index=True, comment="上传时间")
    task_name = Column(String(100), nullable=True, comment="任务名称（上报时可选携带）")  # 新增

    __table_args__ = (
        Index('idx_task_round_block_file', 'task_project_id', 'round', 'testcase_block_id', 'file_name', unique=True),
    )
```

- [ ] **Step 4: 新建迁移文件**

新建 `backend-fastapi/alembic/versions/c3e5a7f9b1d2_test_report_summary_refresh.py`：

```python
"""test report summary refresh: file-level upload log, summary refresh columns

Revision ID: c3e5a7f9b1d2
Revises: b2d4e6f8a0c1
Create Date: 2026-12-06

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c3e5a7f9b1d2'
down_revision: Union[str, None] = 'b2d4e6f8a0c1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 上传日志：一行 = 一个 HTML 文件 = 一条用例的一次执行。
    # 旧唯一键（任务 + 轮次 + block）比新的严，存量数据一定满足新的唯一键
    op.drop_index('idx_task_round_block', table_name='test_report_upload_log')
    op.create_index(
        'idx_task_round_block_file', 'test_report_upload_log',
        ['task_project_id', 'round', 'testcase_block_id', 'file_name'], unique=True,
    )
    op.add_column(
        'test_report_upload_log',
        sa.Column('task_name', sa.String(length=100), nullable=True, comment='任务名称（上报时可选携带）'),
    )
    # 清理任务按上传时间删除上传日志
    op.create_index(
        op.f('ix_test_report_upload_log_upload_time'), 'test_report_upload_log',
        ['upload_time'], unique=False,
    )

    # 汇总：读时校验与冻结
    op.add_column(
        'test_report_summary',
        sa.Column('last_event_time', sa.DateTime(), nullable=True, comment='最近一次重算时原始数据的最新时间，读时校验用'),
    )
    op.add_column(
        'test_report_summary',
        sa.Column('raw_purged_at', sa.DateTime(), nullable=True, comment='原始记录被清理的时间，非空后汇总冻结不再重算'),
    )


def downgrade() -> None:
    # 注意：回滚要求同一 block 下只剩一个文件，否则旧的三列唯一索引建不起来
    op.drop_column('test_report_summary', 'raw_purged_at')
    op.drop_column('test_report_summary', 'last_event_time')
    op.drop_index(op.f('ix_test_report_upload_log_upload_time'), table_name='test_report_upload_log')
    op.drop_column('test_report_upload_log', 'task_name')
    op.drop_index('idx_task_round_block_file', table_name='test_report_upload_log')
    op.create_index(
        'idx_task_round_block', 'test_report_upload_log',
        ['task_project_id', 'round', 'testcase_block_id'], unique=True,
    )
```

- [ ] **Step 5: 运行测试，确认通过**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_migration.py -q -p no:cacheprovider`

Expected: `4 passed`

- [ ] **Step 6: 离线核对迁移（不连数据库）**

Run: `cd backend-fastapi && python -m alembic upgrade b2d4e6f8a0c1:c3e5a7f9b1d2 --sql 2>/dev/null`

Expected（`--sql` 是离线模式，只打印 SQL，不建立任何数据库连接）：

```sql
DROP INDEX idx_task_round_block;

CREATE UNIQUE INDEX idx_task_round_block_file ON test_report_upload_log (task_project_id, round, testcase_block_id, file_name);

ALTER TABLE test_report_upload_log ADD COLUMN task_name VARCHAR(100);

CREATE INDEX ix_test_report_upload_log_upload_time ON test_report_upload_log (upload_time);

ALTER TABLE test_report_summary ADD COLUMN last_event_time TIMESTAMP WITHOUT TIME ZONE;

ALTER TABLE test_report_summary ADD COLUMN raw_purged_at TIMESTAMP WITHOUT TIME ZONE;
```

Run: `cd backend-fastapi && python -m alembic heads 2>/dev/null`

Expected: `c3e5a7f9b1d2 (head)`（有且只有一个 head）

- [ ] **Step 7: 检查点**

`git status` 应显示：修改 `core/test_report/model.py`，新增迁移文件与测试文件。不提交。

---

### Task 2: 配置项

**Files:**
- Modify: `backend-fastapi/app/config.py`、`backend-fastapi/env/example.env`
- Test: `backend-fastapi/tests/test_test_report_rework_contract.py`（本任务新建，Task 9 会追加内容）

**Interfaces:**
- Produces: `settings.TEST_REPORT_UPLOAD_LOG_CLEANUP_DAYS`、`settings.TEST_REPORT_REFRESH_DEBOUNCE_SECONDS`、`settings.TEST_REPORT_REFRESH_MAX_RETRIES`、`settings.TEST_REPORT_READ_REPAIR_THRESHOLD_SECONDS`（Task 5、6、9 读取）；`settings.ANALYZE_TIMEOUT_MINUTES` 不复存在。

- [ ] **Step 1: 写失败的测试**

新建 `backend-fastapi/tests/test_test_report_rework_contract.py`：

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_rework_contract.py
@Desc: 汇总重做的配置与清理项契约：新配置项有默认值，旧的 5 分钟分析任务不再存在
"""
from app.config import settings


def test_refresh_settings_have_defaults():
    assert settings.TEST_REPORT_REFRESH_DEBOUNCE_SECONDS == 2
    assert settings.TEST_REPORT_REFRESH_MAX_RETRIES == 5
    assert settings.TEST_REPORT_READ_REPAIR_THRESHOLD_SECONDS == 10
    assert settings.TEST_REPORT_UPLOAD_LOG_CLEANUP_DAYS == 30


def test_analyze_timeout_setting_is_removed():
    """5 分钟分析任务已去掉，超时阈值配置随之删除"""
    assert not hasattr(settings, "ANALYZE_TIMEOUT_MINUTES")
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_rework_contract.py -q -p no:cacheprovider`

Expected: `2 failed`（`Settings` 没有新属性；`ANALYZE_TIMEOUT_MINUTES` 还在）。

- [ ] **Step 3: 修改 `app/config.py`**

删除这三行（连同空行）：

```python
    # 测试报告配置
    ANALYZE_TIMEOUT_MINUTES: int = 30  # 超时自动分析时间（分钟）

```

保留紧随其后的 `# 测试报告外部访问地址` 与 `TEST_REPORT_EXTERNAL_BASE_URL`。然后在存储配置段末尾追加四项：

```python
    # 测试报告 HTML 存储配置
    TEST_REPORT_HTML_PATH: str = "/data/test_reports"  # HTML 文件存储路径
    TEST_REPORT_HTML_CLEANUP_DAYS: int = 15  # HTML 文件保留天数
    TEST_REPORT_DETAIL_CLEANUP_DAYS: int = 30  # 明细记录保留天数
    TEST_REPORT_UPLOAD_LOG_CLEANUP_DAYS: int = 30  # 上传日志保留天数
    TEST_REPORT_REFRESH_DEBOUNCE_SECONDS: float = 2  # 汇总刷新队列的静默期（秒）
    TEST_REPORT_REFRESH_MAX_RETRIES: int = 5  # 汇总重算失败后的最大重试次数
    TEST_REPORT_READ_REPAIR_THRESHOLD_SECONDS: float = 10  # 读时校验：汇总落后原始数据超过多少秒就同步重算
```

- [ ] **Step 4: 修改 `env/example.env`**

删除「测试报告配置」段落里的这两行：

```bash
# 超时自动分析时间（分钟）
ANALYZE_TIMEOUT_MINUTES=30
```

然后在「测试报告存储配置」段落的 `TEST_REPORT_DETAIL_CLEANUP_DAYS=30` 之后追加：

```bash
# 上传日志保留天数（与明细一致）
TEST_REPORT_UPLOAD_LOG_CLEANUP_DAYS=30
# 汇总刷新队列的静默期（秒）：取出任务后先等这么久，连续上传的文件合成一次计算
TEST_REPORT_REFRESH_DEBOUNCE_SECONDS=2
# 汇总重算失败后的最大重试次数（间隔从 5 秒起逐次加倍）
TEST_REPORT_REFRESH_MAX_RETRIES=5
# 读时校验：汇总落后原始数据超过多少秒时，打开页面同步重算
TEST_REPORT_READ_REPAIR_THRESHOLD_SECONDS=10
```

- [ ] **Step 5: 运行测试，确认通过**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_rework_contract.py -q -p no:cacheprovider`

Expected: `2 passed`

- [ ] **Step 6: 检查点**

不提交。

---

### Task 3: 统计口径（纯计算）

**Files:**
- Create: `backend-fastapi/core/test_report/stats.py`
- Test: `backend-fastapi/tests/test_test_report_stats.py`

**Interfaces:**
- Consumes: `core.test_report.utils.calculate_pass_rate(total: int, fail: int) -> str`（已有）。
- Produces:
  - `FailRecord(case_name: str, round: int, fail_step: str, task_name=None, fail_time=None, create_time=None)`（frozen dataclass）
  - `RawStats(upload_round_counts: dict, first_upload_time=None, last_upload_time=None, upload_task_name=None, fail_records: list)`，只读属性 `has_data -> bool`、`first_fail_time -> Optional[datetime]`、`last_event_time -> Optional[datetime]`
  - `compute_summary(raw: RawStats) -> dict`，键：`total_cases`、`execute_total`、`fail_total`、`pass_rate`、`round_stats`、`fail_always`、`fail_unstable`、`step_distribution`
  - `is_stale(last_event_time, raw_latest_time, threshold_seconds: float) -> bool`

- [ ] **Step 1: 写失败的测试**

新建 `backend-fastapi/tests/test_test_report_stats.py`：

```python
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
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_stats.py -q -p no:cacheprovider`

Expected: 收集阶段报错 `ModuleNotFoundError: No module named 'core.test_report.stats'`。

- [ ] **Step 3: 实现 `stats.py`**

新建 `backend-fastapi/core/test_report/stats.py`：

```python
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
```

- [ ] **Step 4: 运行测试，确认通过**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_stats.py -q -p no:cacheprovider`

Expected: `14 passed`

- [ ] **Step 5: 检查点**

Run: `cd backend-fastapi && python -m ruff check core/test_report/stats.py tests/test_test_report_stats.py`

Expected: `All checks passed!`。不提交。

---

### Task 4: 单任务重算

**Files:**
- Create: `backend-fastapi/tests/report_test_support.py`、`backend-fastapi/core/test_report/summary_refresh.py`
- Modify: `backend-fastapi/tests/conftest.py`
- Test: `backend-fastapi/tests/test_test_report_summary_refresh.py`

**Interfaces:**
- Consumes: `tests/upgrade_queue_test_support.py` 里的 `SqliteSession`（内存 sqlite 会话的异步外观适配器，升级队列修复时引入，已在工作区）；Task 1 的模型列；Task 3 的 `RawStats` / `FailRecord` / `compute_summary`；已有的 `core.test_report.utils.parse_task_base_name`。
- Produces:
  - 夹具 `report_db`（内存 sqlite，含 `core_scheduler_job` 与三张报告表）、`report_lock`（把 `acquire_task_lock` 打桩成记录调用，返回调用列表）
  - 造数辅助：`T0`、`add_upload(db, task_id, round_no, file_name, block_id="blk-1", upload_time=T0, task_name=None, is_deleted=False)`、`add_fail(db, task_id, case_name, round_no, step="步骤A", fail_time=T0, create_time=None, task_name="登录回归", is_deleted=False)`、`add_summary(db, task_id, task_name="登录回归", **overrides)`、`async seed(db)`、`read_summary(db, task_id)`、`read_upload_logs(db, task_id)`
  - `acquire_task_lock(db, task_id) -> None`
  - `get_summary_any(db, task_id) -> Optional[TestReportSummary]`（含已软删除的行）
  - `load_raw_stats(db, task_id) -> RawStats`
  - `resolve_task_name(raw, existing, task_id) -> str`
  - `refresh_summary(db, task_id) -> str`，返回 `"created"` / `"updated"`，或跳过原因 `"frozen"` / `"deleted"` / `"empty"`

- [ ] **Step 1: 写夹具、造数辅助与失败的测试**

新建 `backend-fastapi/tests/report_test_support.py`（文件名不要以 `test_` 开头，否则会被 pytest 当成测试模块收集）：

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试报告单测公共夹具：内存 sqlite（标准库驱动）承载报告相关表，不连真实 DB。
"""
from datetime import datetime

from sqlalchemy import select

from core.test_report.model import TestReportDetail, TestReportSummary, TestReportUploadLog
from tests.upgrade_queue_test_support import SqliteSession

# 基准时间：业务日 2026-12-06 的窗口内
T0 = datetime(2026, 12, 5, 20, 0, 0)


class ReportSession(SqliteSession):
    """接口对齐报告逻辑用到的 AsyncSession 子集，并记录回滚与原地刷新"""

    def __init__(self, session):
        super().__init__(session)
        self.rollbacks = 0
        self.refreshed_ids = []

    async def rollback(self):
        self.rollbacks += 1
        self._session.rollback()

    async def refresh(self, obj):
        self.refreshed_ids.append(obj.id)
        self._session.refresh(obj)


def add_upload(db, task_id, round_no, file_name, block_id="blk-1", upload_time=T0, task_name=None, is_deleted=False):
    db.add(TestReportUploadLog(
        task_project_id=task_id,
        round=round_no,
        testcase_block_id=block_id,
        file_name=file_name,
        file_url=f"http://host/{task_id}/{round_no}/{block_id}/{file_name}",
        upload_time=upload_time,
        task_name=task_name,
        is_deleted=is_deleted,
    ))


def add_fail(
    db, task_id, case_name, round_no, step="步骤A", fail_time=T0, create_time=None, task_name="登录回归",
    is_deleted=False,
):
    db.add(TestReportDetail(
        task_project_id=task_id,
        task_name=task_name,
        case_name=case_name,
        case_fail_step=step,
        case_fail_log="log",
        fail_reason="reason",
        round=round_no,
        testcase_block_id="blk-1",
        fail_time=fail_time,
        sys_create_datetime=create_time or fail_time,
        is_deleted=is_deleted,
    ))


def add_summary(db, task_id, task_name="登录回归", **overrides):
    values = dict(
        task_project_id=task_id,
        task_name=task_name,
        task_base_name="登录回归",
        total_cases=0,
        execute_total=0,
        fail_total=0,
        pass_rate="0%",
    )
    db.add(TestReportSummary(**{**values, **overrides}))


async def seed(db):
    """把造好的数据落库：被测代码走回滚路径时，不会把测试数据一起撤销"""
    await db.commit()


def read_summary(db, task_id):
    """读回汇总行；同步会话提交后会过期重载，拿到的是落库结果"""
    rows = db.read(select(TestReportSummary).where(TestReportSummary.task_project_id == task_id))
    return rows[0][0] if rows else None


def read_upload_logs(db, task_id):
    """读回一个任务未删除的上传日志行，按文件名排序"""
    rows = db.read(
        select(TestReportUploadLog)
        .where(TestReportUploadLog.task_project_id == task_id, TestReportUploadLog.is_deleted.is_(False))
        .order_by(TestReportUploadLog.file_name)
    )
    return [row[0] for row in rows]
```

修改 `backend-fastapi/tests/conftest.py`。导入段：

```python
# 旧
from core.env_machine.model import EnvMachine
from core.env_machine.upgrade_model import WorkerUpgradeConfig, WorkerUpgradeQueue
from tests.upgrade_queue_test_support import SqliteSession
# 新
from core.env_machine.model import EnvMachine
from core.env_machine.upgrade_model import WorkerUpgradeConfig, WorkerUpgradeQueue
from core.scheduler.model import SchedulerJob
from core.test_report import summary_refresh
from core.test_report.model import TestReportDetail, TestReportSummary, TestReportUploadLog
from tests.report_test_support import ReportSession
from tests.upgrade_queue_test_support import SqliteSession
```

文件末尾（现有 `queue_db` 夹具之后）追加两个夹具：

```python


@pytest.fixture
def report_db():
    """内存 sqlite（标准库驱动）承载测试报告与调度任务表，查询过滤按真实 SQL 生效"""
    engine = create_engine("sqlite://")
    SchedulerJob.__table__.create(engine)
    TestReportDetail.__table__.create(engine)
    TestReportSummary.__table__.create(engine)
    TestReportUploadLog.__table__.create(engine)
    with sessionmaker(bind=engine)() as session:
        yield ReportSession(session)


@pytest.fixture
def report_lock(monkeypatch):
    """单测里没有 pg_advisory_xact_lock：打桩成记录调用"""
    calls = []

    async def fake_acquire_task_lock(db, task_id):
        calls.append(task_id)

    monkeypatch.setattr(summary_refresh, "acquire_task_lock", fake_acquire_task_lock)
    return calls
```

新建 `backend-fastapi/tests/test_test_report_summary_refresh.py`：

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_summary_refresh.py
@Desc: 单任务重算（refresh_summary）单测
"""
from datetime import timedelta

from sqlalchemy import func, select

from core.test_report import model as report_model
from core.test_report.summary_refresh import load_raw_stats, refresh_summary
from tests.report_test_support import T0, add_fail, add_summary, add_upload, read_summary, seed

TASK = "task-001"
FAILED = [f"case-{i}" for i in range(15)]


def add_main_example(db, task_id=TASK):
    """196 条用例：第 1 轮 15 条失败，第 2 轮重跑这 15 条、6 条仍失败"""
    for i in range(196):
        add_upload(db, task_id, 1, f"case-{i}.html", upload_time=T0 + timedelta(seconds=i))
    for i in range(15):
        add_upload(db, task_id, 2, f"case-{i}.html", upload_time=T0 + timedelta(minutes=30, seconds=i))
    for i, name in enumerate(FAILED):
        add_fail(db, task_id, name, 1, fail_time=T0 + timedelta(seconds=200 + i))
    for i, name in enumerate(FAILED[:6]):
        add_fail(db, task_id, name, 2, fail_time=T0 + timedelta(minutes=30, seconds=200 + i))


class TestRefreshSummary:
    async def test_creates_summary_from_uploads_and_failures(self, report_db, report_lock):
        add_main_example(report_db)
        await seed(report_db)

        result = await refresh_summary(report_db, TASK)

        assert result == "created"
        assert report_lock == [TASK]
        summary = read_summary(report_db, TASK)
        assert (summary.total_cases, summary.execute_total, summary.fail_total) == (196, 211, 6)
        assert (summary.fail_always, summary.fail_unstable) == (6, 9)
        assert summary.pass_rate == "96.9%"
        assert summary.round_stats == [{"round": 1, "fail_count": 15}, {"round": 2, "fail_count": 6}]
        assert summary.execute_time == T0  # 这次执行最早的 HTML 上传时间
        assert summary.task_name == "登录回归"  # 上传没带任务名，取失败记录里的
        assert summary.last_event_time == T0 + timedelta(minutes=30, seconds=205)
        assert summary.analysis_status == "pending"

    async def test_later_round_updates_the_same_row(self, report_db, report_lock):
        add_upload(report_db, TASK, 1, "a.html", upload_time=T0)
        add_fail(report_db, TASK, "a", 1, fail_time=T0 + timedelta(seconds=5))
        await seed(report_db)
        assert await refresh_summary(report_db, TASK) == "created"
        assert read_summary(report_db, TASK).fail_total == 1

        # 第 2 轮重跑通过：汇总要跟着更新，而不是停在第一次的结果
        add_upload(report_db, TASK, 2, "a.html", upload_time=T0 + timedelta(minutes=1))
        await seed(report_db)

        assert await refresh_summary(report_db, TASK) == "updated"

        count = report_db.read(select(func.count()).select_from(report_model.TestReportSummary))[0][0]
        assert count == 1
        summary = read_summary(report_db, TASK)
        assert (summary.total_cases, summary.execute_total, summary.fail_total) == (1, 2, 0)
        assert summary.fail_unstable == 1
        assert summary.last_event_time == T0 + timedelta(minutes=1)

    async def test_all_pass_run_uses_task_name_from_upload(self, report_db, report_lock):
        for i in range(196):
            add_upload(
                report_db, TASK, 1, f"case-{i}.html",
                upload_time=T0 + timedelta(seconds=i), task_name="登录回归",
            )
        await seed(report_db)

        assert await refresh_summary(report_db, TASK) == "created"

        summary = read_summary(report_db, TASK)
        assert (summary.total_cases, summary.fail_total) == (196, 0)
        assert summary.task_name == "登录回归"
        assert summary.task_base_name == "登录回归"
        assert summary.round_stats == [{"round": 1, "fail_count": 0}]

    async def test_all_pass_run_without_task_name_shows_task_id(self, report_db, report_lock):
        """全部通过、上报没带 taskName：没有别的名称来源，列表里显示任务 ID"""
        add_upload(report_db, TASK, 1, "a.html", upload_time=T0)
        await seed(report_db)

        await refresh_summary(report_db, TASK)

        summary = read_summary(report_db, TASK)
        assert summary.task_name == TASK
        assert summary.compare_change is None  # 任务 ID 每次都是新的，找不到上一次执行

    async def test_task_name_falls_back_to_fail_records(self, report_db, report_lock):
        add_upload(report_db, TASK, 1, "a.html", upload_time=T0)
        add_fail(report_db, TASK, "a", 1, task_name="登录回归_2026-12-05", fail_time=T0 + timedelta(seconds=5))
        await seed(report_db)

        await refresh_summary(report_db, TASK)

        summary = read_summary(report_db, TASK)
        assert summary.task_name == "登录回归_2026-12-05"
        assert summary.task_base_name == "登录回归"

    async def test_without_uploads_uses_failed_cases_and_fail_time(self, report_db, report_lock):
        add_fail(report_db, TASK, "a", 1, fail_time=T0 + timedelta(seconds=5))
        add_fail(report_db, TASK, "b", 1, fail_time=T0 + timedelta(seconds=3))
        await seed(report_db)

        await refresh_summary(report_db, TASK)

        summary = read_summary(report_db, TASK)
        assert (summary.total_cases, summary.execute_total, summary.fail_total) == (2, 2, 2)
        assert summary.execute_time == T0 + timedelta(seconds=3)

    async def test_skips_frozen_summary_even_with_late_upload(self, report_db, report_lock):
        add_summary(report_db, TASK, total_cases=99, fail_total=99, raw_purged_at=T0)
        add_upload(report_db, TASK, 1, "late.html", upload_time=T0 + timedelta(days=40))  # 迟到的上报
        await seed(report_db)

        assert await refresh_summary(report_db, TASK) == "frozen"

        assert report_db.rollbacks == 1
        summary = read_summary(report_db, TASK)
        assert (summary.total_cases, summary.fail_total) == (99, 99)

    async def test_skips_deleted_report_even_with_new_upload(self, report_db, report_lock):
        add_summary(report_db, TASK, total_cases=99, is_deleted=True)
        add_upload(report_db, TASK, 1, "a.html", upload_time=T0 + timedelta(days=1))
        await seed(report_db)

        assert await refresh_summary(report_db, TASK) == "deleted"

        assert report_db.rollbacks == 1
        assert read_summary(report_db, TASK).is_deleted is True

    async def test_skips_when_task_has_no_raw_data(self, report_db, report_lock):
        assert await refresh_summary(report_db, TASK) == "empty"

        assert report_db.rollbacks == 1
        assert read_summary(report_db, TASK) is None

    async def test_compare_change_uses_previous_run_of_same_base_name(self, report_db, report_lock):
        add_summary(report_db, "task-prev", execute_time=T0 - timedelta(days=1), fail_total=10)
        add_summary(report_db, "task-later", execute_time=T0 + timedelta(days=1), fail_total=1)
        add_summary(report_db, "task-deleted", execute_time=T0 - timedelta(days=2), fail_total=3, is_deleted=True)
        add_summary(report_db, "task-other", task_name="支付回归", task_base_name="支付回归",
                    execute_time=T0 - timedelta(days=1), fail_total=100)
        add_upload(report_db, TASK, 1, "a.html", upload_time=T0, task_name="登录回归_2026-12-05")
        add_fail(report_db, TASK, "a", 1, task_name="登录回归_2026-12-05", fail_time=T0 + timedelta(seconds=5))
        await seed(report_db)

        await refresh_summary(report_db, TASK)

        summary = read_summary(report_db, TASK)
        assert summary.last_fail_total == 10
        assert summary.compare_change == 1 - 10


class TestLoadRawStats:
    async def test_loads_upload_counts_times_name_and_fail_records(self, report_db):
        add_upload(report_db, TASK, 1, "a.html", upload_time=T0, task_name="登录回归")
        add_upload(report_db, TASK, 1, "b.html", block_id="blk-2", upload_time=T0 + timedelta(seconds=10))
        add_upload(report_db, TASK, 2, "a.html", upload_time=T0 + timedelta(minutes=1))
        add_upload(report_db, TASK, 2, "gone.html", upload_time=T0 + timedelta(minutes=2), is_deleted=True)
        add_fail(report_db, TASK, "a", 1, step="步骤A", create_time=T0 + timedelta(seconds=20))
        add_fail(report_db, TASK, "a", 2, step="步骤B", create_time=T0 + timedelta(minutes=1, seconds=20))
        await seed(report_db)

        raw = await load_raw_stats(report_db, TASK)

        assert raw.upload_round_counts == {1: 2, 2: 1}
        assert raw.first_upload_time == T0
        assert raw.last_upload_time == T0 + timedelta(minutes=1)
        assert raw.upload_task_name == "登录回归"
        assert [(r.case_name, r.round, r.fail_step) for r in raw.fail_records] == [
            ("a", 1, "步骤A"), ("a", 2, "步骤B"),
        ]
        assert raw.last_event_time == T0 + timedelta(minutes=1, seconds=20)

    async def test_excludes_soft_deleted_fail_records(self, report_db):
        add_fail(report_db, TASK, "a", 1, is_deleted=True)
        await seed(report_db)

        raw = await load_raw_stats(report_db, TASK)

        assert raw.has_data is False
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_summary_refresh.py -q -p no:cacheprovider`

Expected: 加载 `conftest` 时就报 `ImportError: cannot import name 'summary_refresh' from 'core.test_report'`（模块还不存在；此时整个 `tests/` 目录都无法收集，属预期，下一步即恢复）。

- [ ] **Step 3: 实现 `summary_refresh.py`**

新建 `backend-fastapi/core/test_report/summary_refresh.py`（本任务只写到单任务重算，Task 5 会在文件末尾追加读时校验的三个函数）：

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试报告汇总刷新 - 单任务重算与读时校验
"""
from datetime import datetime
from typing import Optional

from sqlalchemy import desc, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from core.test_report.model import TestReportDetail, TestReportSummary, TestReportUploadLog
from core.test_report.stats import FailRecord, RawStats, compute_summary
from core.test_report.utils import parse_task_base_name
from utils.logging_config import get_logger

logger = get_logger("test_report.service")


async def acquire_task_lock(db: AsyncSession, task_id: str) -> None:
    """
    获取该任务的事务级咨询锁，事务提交或回滚时自动释放。

    多进程下同一任务的文件可能落在不同进程上，锁保证同一任务一次只有一个进程在重算；
    后拿到锁的一定在先拿到锁的提交之后才读数据，最后写入的就是最新状态。
    """
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:task_id))"), {"task_id": task_id})


async def get_summary_any(db: AsyncSession, task_id: str) -> Optional[TestReportSummary]:
    """按任务 ID 取汇总行，已软删除的也算（重算时要识别「报告已删除」）"""
    result = await db.execute(
        select(TestReportSummary).where(TestReportSummary.task_project_id == task_id)
    )
    return result.scalar_one_or_none()


async def load_raw_stats(db: AsyncSession, task_id: str) -> RawStats:
    """读取一个任务的原始数据：上传日志按轮次计数、失败明细逐条"""
    upload_filters = (
        TestReportUploadLog.task_project_id == task_id,
        TestReportUploadLog.is_deleted.is_(False),
    )
    round_result = await db.execute(
        select(TestReportUploadLog.round, func.count())
        .where(*upload_filters)
        .group_by(TestReportUploadLog.round)
    )
    upload_round_counts = {round_no: count for round_no, count in round_result.all()}

    time_result = await db.execute(
        select(
            func.min(TestReportUploadLog.upload_time),
            func.max(TestReportUploadLog.upload_time),
        ).where(*upload_filters)
    )
    first_upload_time, last_upload_time = time_result.one()

    # 上传日志里第一个非空的任务名称
    name_result = await db.execute(
        select(TestReportUploadLog.task_name)
        .where(*upload_filters, TestReportUploadLog.task_name != "")
        .order_by(TestReportUploadLog.upload_time.asc())
        .limit(1)
    )
    upload_task_name = name_result.scalar_one_or_none()

    fail_result = await db.execute(
        select(
            TestReportDetail.case_name,
            TestReportDetail.round,
            TestReportDetail.case_fail_step,
            TestReportDetail.task_name,
            TestReportDetail.fail_time,
            TestReportDetail.sys_create_datetime,
        )
        .where(
            TestReportDetail.task_project_id == task_id,
            TestReportDetail.is_deleted.is_(False),
        )
        .order_by(TestReportDetail.round, TestReportDetail.sys_create_datetime)
    )
    fail_records = [FailRecord(*row) for row in fail_result.all()]

    return RawStats(
        upload_round_counts=upload_round_counts,
        first_upload_time=first_upload_time,
        last_upload_time=last_upload_time,
        upload_task_name=upload_task_name,
        fail_records=fail_records,
    )


def resolve_task_name(raw: RawStats, existing: Optional[TestReportSummary], task_id: str) -> str:
    """
    任务名称：上传日志或失败记录里第一个非空的名称。

    都没有时沿用已有汇总的名称；再没有就用任务 ID 顶替
    （全部通过、上报又没带 taskName 的执行，在列表里显示任务 ID）。
    """
    for name in (raw.upload_task_name, *(record.task_name for record in raw.fail_records)):
        if name:
            return name
    if existing is not None and existing.task_name:
        return existing.task_name
    return task_id


async def refresh_summary(db: AsyncSession, task_id: str) -> str:
    """
    按最新原始数据重算一个任务的汇总，一个事务内完成并提交。

    返回本次结果：updated / created，或跳过原因 frozen / deleted / empty。
    """
    await acquire_task_lock(db, task_id)

    existing = await get_summary_any(db, task_id)
    if existing is not None and existing.is_deleted:
        await db.rollback()
        logger.info(f"测试报告汇总跳过重算（报告已删除）: task_project_id={task_id}")
        return "deleted"
    if existing is not None and existing.raw_purged_at is not None:
        await db.rollback()
        logger.info(f"测试报告汇总跳过重算（原始记录已清理，汇总冻结）: task_project_id={task_id}")
        return "frozen"

    raw = await load_raw_stats(db, task_id)
    if not raw.has_data:
        await db.rollback()
        logger.info(f"测试报告汇总跳过重算（没有原始数据）: task_project_id={task_id}")
        return "empty"

    stats = compute_summary(raw)
    task_name = resolve_task_name(raw, existing, task_id)
    task_base_name = parse_task_base_name(task_name)
    execute_time = raw.first_upload_time or raw.first_fail_time

    # 同比：同一任务基础名称、执行时间早于本次的最近一条汇总
    previous_result = await db.execute(
        select(TestReportSummary).where(
            TestReportSummary.task_base_name == task_base_name,
            TestReportSummary.task_project_id != task_id,
            TestReportSummary.execute_time < execute_time,
            TestReportSummary.is_deleted.is_(False),
        ).order_by(desc(TestReportSummary.execute_time)).limit(1)
    )
    previous = previous_result.scalar_one_or_none()
    last_fail_total = previous.fail_total if previous is not None else None
    compare_change = stats["fail_total"] - last_fail_total if previous is not None else None

    now = datetime.now()
    if existing is not None:
        for key, value in stats.items():
            setattr(existing, key, value)
        existing.task_name = task_name
        existing.task_base_name = task_base_name
        existing.execute_time = execute_time
        existing.compare_change = compare_change
        existing.last_fail_total = last_fail_total
        existing.last_event_time = raw.last_event_time
        existing.last_report_time = now
        await db.commit()
        return "updated"

    db.add(TestReportSummary(
        task_project_id=task_id,
        task_name=task_name,
        task_base_name=task_base_name,
        execute_time=execute_time,
        compare_change=compare_change,
        last_fail_total=last_fail_total,
        last_event_time=raw.last_event_time,
        last_report_time=now,
        analysis_status="pending",
        **stats,
    ))
    await db.commit()
    return "created"
```

说明：`ai_analysis` / `analysis_status` 本次不动——新建时显式给 `pending`（与原 `analyze_summary` 建行时一致），更新时不碰这两个字段。

- [ ] **Step 4: 运行测试，确认通过**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_summary_refresh.py -q -p no:cacheprovider`

Expected: `12 passed`

- [ ] **Step 5: 检查点**

Run: `cd backend-fastapi && python -m ruff check core/test_report/summary_refresh.py tests/report_test_support.py tests/test_test_report_summary_refresh.py tests/conftest.py`

Expected: `All checks passed!`。不提交。

---

### Task 5: 读时校验并接入列表与详情

**Files:**
- Modify: `backend-fastapi/core/test_report/summary_refresh.py`（文件末尾追加三个函数，改三行 import）
- Modify: `backend-fastapi/core/test_report/service.py`（`get_list_with_filter`、`get_aggregated_list`、`get_aggregated_summary`）
- Test: `backend-fastapi/tests/test_test_report_read_repair.py`

**Interfaces:**
- Consumes: Task 4 的 `refresh_summary`、`acquire_task_lock`（经 `report_lock` 打桩）；Task 3 的 `is_stale`；Task 2 的 `settings.TEST_REPORT_READ_REPAIR_THRESHOLD_SECONDS`。
- Produces:
  - `get_raw_latest_times(db, task_ids) -> dict`（任务 ID → 原始数据最新时间；没有原始数据的不在结果里）
  - `find_stale_task_ids(db, summaries) -> List[str]`（顺序与传入一致；已冻结的行不算落后）
  - `ensure_fresh(db, summaries) -> List[str]`（同步重算落后行并原地 `refresh`，返回重算过的任务 ID；重算出错只记日志并回滚）

- [ ] **Step 1: 写失败的测试**

新建 `backend-fastapi/tests/test_test_report_read_repair.py`：

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_read_repair.py
@Desc: 读时校验单测：落后的汇总行在列表 / 详情返回前同步重算
"""
from datetime import date, timedelta

import pytest

from core.test_report import service as report_service
from core.test_report import summary_refresh
from core.test_report.summary_refresh import (
    ensure_fresh,
    find_stale_task_ids,
    get_raw_latest_times,
)
from tests.report_test_support import T0, add_fail, add_summary, add_upload, read_summary, seed

AGGREGATION_ENV = '{"登录模块回归测试": ["t1", "t2"]}'


@pytest.fixture
def threshold(monkeypatch):
    """读时校验的落后阈值固定为 10 秒（默认值）"""
    monkeypatch.setattr(summary_refresh.settings, "TEST_REPORT_READ_REPAIR_THRESHOLD_SECONDS", 10)


class TestGetRawLatestTimes:
    async def test_merges_latest_upload_and_fail_time_per_task(self, report_db):
        add_upload(report_db, "t1", 1, "a.html", upload_time=T0)
        add_fail(report_db, "t1", "a", 1, create_time=T0 + timedelta(seconds=30))
        add_upload(report_db, "t2", 1, "b.html", upload_time=T0 + timedelta(minutes=5))
        add_fail(report_db, "t2", "b", 1, create_time=T0 + timedelta(minutes=2))
        add_upload(report_db, "t3", 1, "gone.html", upload_time=T0, is_deleted=True)  # 软删除的不算
        await seed(report_db)

        latest = await get_raw_latest_times(report_db, ["t1", "t2", "t3", "t4"])

        assert latest == {"t1": T0 + timedelta(seconds=30), "t2": T0 + timedelta(minutes=5)}

    async def test_empty_ids_means_no_query(self, report_db):
        assert await get_raw_latest_times(report_db, []) == {}

        assert report_db.queries == 0


class TestFindStaleTaskIds:
    async def test_returns_only_stale_ids_in_input_order(self, report_db, threshold):
        add_upload(report_db, "fresh", 1, "a.html", upload_time=T0 + timedelta(seconds=5))
        add_summary(report_db, "fresh", last_event_time=T0)  # 落后 5 秒：没超过阈值
        add_upload(report_db, "stale", 1, "a.html", upload_time=T0 + timedelta(seconds=60))
        add_summary(report_db, "stale", last_event_time=T0)
        add_upload(report_db, "never", 1, "a.html", upload_time=T0)
        add_summary(report_db, "never")  # 从未重算过
        add_summary(report_db, "purged", last_event_time=None)  # 没有原始数据
        await seed(report_db)

        stale = await find_stale_task_ids(
            report_db, [read_summary(report_db, task_id) for task_id in ["fresh", "stale", "never", "purged"]]
        )

        assert stale == ["stale", "never"]


class TestEnsureFresh:
    async def test_lag_within_threshold_does_not_recompute(self, report_db, report_lock, threshold):
        add_upload(report_db, "t1", 1, "a.html", upload_time=T0 + timedelta(seconds=5))
        add_summary(report_db, "t1", last_event_time=T0, total_cases=7)
        await seed(report_db)

        repaired = await ensure_fresh(report_db, [read_summary(report_db, "t1")])

        assert repaired == []
        assert report_lock == []  # 没落后：不拿锁、不写库
        assert read_summary(report_db, "t1").total_cases == 7

    async def test_lag_beyond_threshold_is_recomputed_in_place(self, report_db, report_lock, threshold):
        add_upload(report_db, "t1", 1, "a.html", upload_time=T0)
        add_upload(report_db, "t1", 1, "b.html", upload_time=T0 + timedelta(seconds=60))  # 队列还没算的新上传
        add_summary(report_db, "t1", last_event_time=T0, total_cases=1)
        await seed(report_db)
        row = read_summary(report_db, "t1")

        repaired = await ensure_fresh(report_db, [row])

        assert repaired == ["t1"]
        assert (row.total_cases, row.last_event_time) == (2, T0 + timedelta(seconds=60))
        assert report_db.refreshed_ids == [row.id]

    async def test_row_without_raw_data_is_left_alone(self, report_db, report_lock, threshold):
        """原始记录已清理、但还没被清理任务扫到冻结的行：不算落后"""
        add_summary(report_db, "t1", last_event_time=None, total_cases=7)
        await seed(report_db)

        assert await ensure_fresh(report_db, [read_summary(report_db, "t1")]) == []

        assert report_lock == []

    async def test_frozen_row_with_late_upload_is_left_alone(self, report_db, report_lock, threshold):
        add_upload(report_db, "t1", 1, "late.html", upload_time=T0 + timedelta(days=40))
        add_summary(report_db, "t1", last_event_time=T0, raw_purged_at=T0 + timedelta(days=31), total_cases=7)
        await seed(report_db)

        assert await ensure_fresh(report_db, [read_summary(report_db, "t1")]) == []

        assert report_lock == []
        assert read_summary(report_db, "t1").total_cases == 7

    async def test_refresh_error_is_swallowed_and_session_rolled_back(
        self, report_db, report_lock, threshold, monkeypatch
    ):
        add_upload(report_db, "t1", 1, "a.html", upload_time=T0)
        add_summary(report_db, "t1", last_event_time=None, total_cases=7)
        await seed(report_db)

        async def boom(db, task_id):
            raise RuntimeError("数据库抖动")

        monkeypatch.setattr(summary_refresh, "refresh_summary", boom)
        row = read_summary(report_db, "t1")

        assert await ensure_fresh(report_db, [row]) == []

        assert report_db.rollbacks == 1
        assert row.task_project_id == "t1"  # 事务已回滚，会话还能继续用
        assert report_db.refreshed_ids == []


class TestListReadRepair:
    async def test_flat_list_repairs_only_rows_on_the_page(self, report_db, report_lock, threshold, monkeypatch):
        monkeypatch.setattr(report_service.settings, "TASK_AGGREGATION_CONFIG", "")
        for index, task_id in enumerate(["t1", "t2"]):
            add_upload(report_db, task_id, 1, "c.html", upload_time=T0 + timedelta(hours=index))
            add_upload(report_db, task_id, 1, "d.html", upload_time=T0 + timedelta(hours=index, minutes=1))
            add_summary(report_db, task_id, last_event_time=T0, total_cases=1,
                        execute_time=T0 + timedelta(hours=index))
        await seed(report_db)

        items, total, _ = await report_service.TestReportSummaryService.get_list_with_filter(
            report_db, page=1, page_size=1, task_name=None, business_date=None
        )

        assert total == 2
        assert [item.task_project_id for item in items] == ["t2"]  # 按执行时间倒序
        assert items[0].total_cases == 2  # 当页的行已重算
        assert report_lock == ["t2"]  # 不在当页的 t1 没动

    async def test_daily_stats_does_not_repair(self, report_db, report_lock, monkeypatch):
        """日期状态点接口不做读时校验，依赖队列"""
        monkeypatch.setattr(report_service.settings, "TASK_AGGREGATION_CONFIG", "")
        add_upload(report_db, "t1", 1, "a.html", upload_time=T0)
        add_summary(report_db, "t1", last_event_time=None, total_cases=0, fail_total=0, execute_time=T0)
        await seed(report_db)

        stats = await report_service.TestReportSummaryService.get_daily_stats(
            report_db, days=3, today=date(2026, 12, 6)
        )

        assert report_lock == []
        assert stats[-1]["totalCases"] == 0  # 仍是旧值


class TestAggregatedReadRepair:
    async def test_aggregated_list_repairs_only_rows_in_window(
        self, report_db, report_lock, threshold, monkeypatch
    ):
        monkeypatch.setattr(report_service.settings, "TASK_AGGREGATION_CONFIG", AGGREGATION_ENV)
        add_upload(report_db, "t1", 1, "a.html", upload_time=T0)
        add_upload(report_db, "t1", 1, "b.html", upload_time=T0 + timedelta(minutes=1))
        add_summary(report_db, "t1", last_event_time=T0, total_cases=1, execute_time=T0)
        # t2 在窗口外：不参与展示，也不重算
        add_upload(report_db, "t2", 1, "a.html", upload_time=T0 - timedelta(days=5))
        add_upload(report_db, "t2", 1, "b.html", upload_time=T0 - timedelta(days=5) + timedelta(minutes=1))
        add_summary(report_db, "t2", last_event_time=T0 - timedelta(days=5), total_cases=1,
                    execute_time=T0 - timedelta(days=5))
        await seed(report_db)

        items, total, _ = await report_service.TestReportSummaryService.get_aggregated_list(
            report_db, page=1, page_size=20, task_name=None, business_date="2026-12-06"
        )

        assert total == 1
        assert items[0].total_cases == 2
        assert report_lock == ["t1"]

    async def test_summary_detail_repairs_every_row_of_the_group(self, report_db, report_lock, threshold, monkeypatch):
        monkeypatch.setattr(report_service.settings, "TASK_AGGREGATION_CONFIG", AGGREGATION_ENV)
        for task_id in ["t1", "t2"]:
            add_upload(report_db, task_id, 1, "a.html", upload_time=T0)
            add_upload(report_db, task_id, 1, "b.html", upload_time=T0 + timedelta(minutes=1))
            add_summary(report_db, task_id, last_event_time=T0, total_cases=1)
        await seed(report_db)

        summary = await report_service.TestReportSummaryService.get_aggregated_summary(
            report_db, "登录模块回归测试"
        )

        assert summary.total_cases == 4
        assert sorted(report_lock) == ["t1", "t2"]

    async def test_summary_detail_of_single_task_is_repaired(self, report_db, report_lock, threshold, monkeypatch):
        monkeypatch.setattr(report_service.settings, "TASK_AGGREGATION_CONFIG", AGGREGATION_ENV)
        add_upload(report_db, "t1", 1, "a.html", upload_time=T0)
        add_upload(report_db, "t1", 1, "b.html", upload_time=T0 + timedelta(minutes=1))
        add_summary(report_db, "t1", last_event_time=T0, total_cases=1)
        await seed(report_db)

        summary = await report_service.TestReportSummaryService.get_aggregated_summary(report_db, "t1")

        assert summary.total_cases == 2
        assert report_lock == ["t1"]
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_read_repair.py -q -p no:cacheprovider`

Expected: 收集阶段报错 `ImportError: cannot import name 'ensure_fresh' from 'core.test_report.summary_refresh'`。

- [ ] **Step 3: `summary_refresh.py` 追加读时校验**

三行 import 改为：

```python
# 旧
from typing import Optional
# 新
from typing import List, Optional
```

```python
# 旧
from core.test_report.model import TestReportDetail, TestReportSummary, TestReportUploadLog
from core.test_report.stats import FailRecord, RawStats, compute_summary
# 新（在 model 导入之前加一行 settings）
from app.config import settings
from core.test_report.model import TestReportDetail, TestReportSummary, TestReportUploadLog
from core.test_report.stats import FailRecord, RawStats, compute_summary, is_stale
```

文件末尾（`refresh_summary` 的 `return "created"` 之后）追加：

```python


async def get_raw_latest_times(db: AsyncSession, task_ids) -> dict:
    """每个任务原始数据（未删除的上传日志 + 失败明细）的最新时间；没有原始数据的不在结果里"""
    task_ids = list(task_ids)
    if not task_ids:
        return {}

    latest_by_model = []
    for model, time_column in (
        (TestReportUploadLog, TestReportUploadLog.upload_time),
        (TestReportDetail, TestReportDetail.sys_create_datetime),
    ):
        latest_by_model.append(
            select(model.task_project_id, func.max(time_column))
            .where(model.task_project_id.in_(task_ids), model.is_deleted.is_(False))
            .group_by(model.task_project_id)
        )
    result = await db.execute(latest_by_model[0].union_all(latest_by_model[1]))

    latest_times = {}
    for task_id, latest_time in result.all():
        if task_id not in latest_times or latest_time > latest_times[task_id]:
            latest_times[task_id] = latest_time
    return latest_times


async def find_stale_task_ids(db: AsyncSession, summaries) -> List[str]:
    """从汇总行里找出落后于原始数据的任务 ID（顺序与传入一致）"""
    summaries = list(summaries)
    latest_times = await get_raw_latest_times(db, [s.task_project_id for s in summaries])
    threshold_seconds = settings.TEST_REPORT_READ_REPAIR_THRESHOLD_SECONDS
    return [
        s.task_project_id for s in summaries
        if s.raw_purged_at is None  # 已冻结的行不会再重算
        and is_stale(s.last_event_time, latest_times.get(s.task_project_id), threshold_seconds)
    ]


async def ensure_fresh(db: AsyncSession, summaries) -> List[str]:
    """
    读时校验：把落后于原始数据的汇总行同步重算一遍并原地刷新，返回重算过的任务 ID。

    重算出错只记日志并回滚，接口照常返回现有数据。没有落后的行时不产生任何写操作。
    """
    summaries = list(summaries)
    stale_ids = await find_stale_task_ids(db, summaries)
    if not stale_ids:
        return []

    repaired = []
    for task_id in stale_ids:
        try:
            await refresh_summary(db, task_id)
        except Exception as e:
            await db.rollback()
            logger.error(f"读时校验重算失败，返回现有数据: task_project_id={task_id}, error={e}", exc_info=True)
            continue
        repaired.append(task_id)

    for summary in summaries:
        if summary.task_project_id in repaired:
            await db.refresh(summary)
    return repaired
```

- [ ] **Step 4: 运行测试**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_read_repair.py -q -p no:cacheprovider`

Expected: `9 passed, 4 failed`——`TestEnsureFresh`、`TestGetRawLatestTimes`、`TestFindStaleTaskIds` 通过；`TestListReadRepair` / `TestAggregatedReadRepair` 里 4 个「应当重算」的用例失败（列表和详情还没接入读时校验），`test_daily_stats_does_not_repair` 通过。

- [ ] **Step 5: `service.py` 接入读时校验**

`backend-fastapi/core/test_report/service.py`，四处修改。

导入：

```python
# 旧
from core.test_report.schema import FailReportCreate
from core.test_report.utils import (
# 新
from core.test_report.schema import FailReportCreate
from core.test_report.summary_refresh import ensure_fresh
from core.test_report.utils import (
```

`get_list_with_filter` 末尾：

```python
# 旧
        result = await db.execute(query)
        items = list(result.scalars().all())

        return items, total, daily_summary
# 新
        result = await db.execute(query)
        items = list(result.scalars().all())

        # 读时校验：当页里落后于原始数据的行先同步重算，再返回
        await ensure_fresh(db, items)

        return items, total, daily_summary
```

`get_aggregated_list` 的 `for aggregated_name, sub_task_ids in aggregation_map.items():` 循环体：

```python
# 旧
            summaries = list(result.scalars().all())
            stats_rows.extend(summaries)

            if business_date:
                start, end = business_day_range(business_date)
                summaries = filter_rows_in_window(summaries, start, end)
                if not summaries:
                    continue  # 组内当晚无执行 → 该组当日不出现（spec §5.2）
            if summaries:
                aggregated_items.append(AggregatedReportSummary(aggregated_name, summaries))
# 新
            summaries = list(result.scalars().all())
            stats_rows.extend(summaries)

            shown = summaries
            if business_date:
                start, end = business_day_range(business_date)
                shown = filter_rows_in_window(summaries, start, end)
                if not shown:
                    continue  # 组内当晚无执行 → 该组当日不出现（spec §5.2）
            # 读时校验：只看参与展示的子任务行（按业务日查询时即窗口内的）
            await ensure_fresh(db, shown)
            aggregated_items.append(AggregatedReportSummary(aggregated_name, shown))
```

注意 `stats_rows` 仍然收全部子任务行——日报摘要的「较前一日」要用到窗口外的行，不要顺手改成只收窗口内的。

`get_aggregated_summary`：

```python
# 旧
            summaries = list(result.scalars().all())
            if summaries:
                return AggregatedReportSummary(name, summaries)
            return None
        return await cls.get_by_task_id(db, name)
# 新
            summaries = list(result.scalars().all())
            if not summaries:
                return None
            await ensure_fresh(db, summaries)
            return AggregatedReportSummary(name, summaries)
        summary = await cls.get_by_task_id(db, name)
        if summary is not None:
            await ensure_fresh(db, [summary])
        return summary
```

- [ ] **Step 6: 运行测试，确认通过**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_read_repair.py -q -p no:cacheprovider`

Expected: `13 passed`

- [ ] **Step 7: 检查点**

Run: `cd backend-fastapi && python -m pytest -q -p no:cacheprovider 2>&1 | tail -1`

Expected: `218 passed`（基线 173 + Task 1～5 新增 45）。不提交。

---

### Task 6: 刷新队列与应用启停

**Files:**
- Create: `backend-fastapi/core/test_report/refresh_queue.py`
- Modify: `backend-fastapi/main.py`（`lifespan`）
- Test: `backend-fastapi/tests/test_test_report_refresh_queue.py`

**Interfaces:**
- Consumes: Task 4 的 `refresh_summary(db, task_id)`；Task 2 的两个队列配置项；已有的 `utils.background_tasks.spawn_background_task(coro, name=)`。
- Produces:
  - `retry_delay(attempts: int, base_seconds: float = 5) -> float`（5、10、20、40、80）
  - `refresh_with_new_session(task_id: str) -> None`（队列默认的重算入口，自开会话）
  - `SummaryRefreshQueue(refresh=None, debounce_seconds=None, max_retries=None, retry_base_seconds=5, sleep=asyncio.sleep, clock=time.monotonic)`，公开成员：`debounce_seconds`、`max_retries`、`pending_task_ids`、`is_idle`、`request(task_id)`、`start()`、`async stop()`
  - 模块级单例 `summary_refresh_queue`（Task 7 的上报接口调用它的 `request`）

- [ ] **Step 1: 写失败的测试**

新建 `backend-fastapi/tests/test_test_report_refresh_queue.py`：

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_refresh_queue.py
@Desc: 汇总刷新队列单测（静默期合并、单飞补算、重试与放弃、启停）
"""
import asyncio
from pathlib import Path

from app.config import settings
from core.test_report.refresh_queue import (
    SummaryRefreshQueue,
    retry_delay,
    summary_refresh_queue,
)

MAIN_PY = Path(__file__).resolve().parents[1] / "main.py"


class InstantSleep:
    """静默期睡眠立即返回，只记录睡了多少秒"""

    def __init__(self):
        self.sleeps = []

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        await asyncio.sleep(0)


class GatedSleep:
    """睡眠时挂起、等测试放行：模拟静默期内又来了上报"""

    def __init__(self):
        self.sleeps = []
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.entered.set()
        await self.release.wait()


def make_queue(refresh, max_retries=2, retry_base_seconds=5, sleep=None):
    """静默期固定 2 秒（默认值）；重试基数可调小，避免测试真等 5 秒"""
    time = InstantSleep()
    queue = SummaryRefreshQueue(
        refresh=refresh,
        debounce_seconds=2,
        max_retries=max_retries,
        retry_base_seconds=retry_base_seconds,
        sleep=sleep or time.sleep,
    )
    return queue, time


async def wait_until(condition):
    for _ in range(1000):
        if condition():
            return
        await asyncio.sleep(0.001)
    raise AssertionError("条件在预期时间内没有满足")


async def wait_idle(queue):
    await wait_until(lambda: queue.is_idle)


async def test_requests_arriving_during_debounce_are_merged():
    """取出任务后先等静默期：这期间同任务的连续上报合成一次计算"""
    calls = []

    async def refresh(task_id):
        calls.append(task_id)

    gate = GatedSleep()
    queue, _ = make_queue(refresh, sleep=gate.sleep)
    queue.start()
    try:
        queue.request("t1")
        await gate.entered.wait()  # 消费者已取出 t1，正处在静默期
        queue.request("t1")
        queue.request("t1")  # 静默期内又来了两个文件
        gate.release.set()
        await wait_idle(queue)
    finally:
        await queue.stop()

    assert calls == ["t1"]
    assert gate.sleeps == [2]


async def test_request_during_compute_triggers_one_follow_up():
    """计算进行中又来了上报：只补算一次"""
    calls = []
    entered = asyncio.Event()
    release = asyncio.Event()

    async def refresh(task_id):
        calls.append(task_id)
        if len(calls) == 1:
            entered.set()
            await release.wait()

    queue, _ = make_queue(refresh)
    queue.start()
    try:
        queue.request("t1")
        await entered.wait()  # 第一次计算进行中
        queue.request("t1")
        queue.request("t1")
        release.set()
        await wait_idle(queue)
    finally:
        await queue.stop()

    assert calls == ["t1", "t1"]


async def test_failure_retries_then_succeeds():
    calls = []

    async def refresh(task_id):
        calls.append(task_id)
        if len(calls) <= 2:
            raise RuntimeError("数据库抖动")

    queue, time = make_queue(refresh, max_retries=3, retry_base_seconds=0.02)
    queue.start()
    try:
        queue.request("t1")
        await wait_idle(queue)
    finally:
        await queue.stop()

    assert calls == ["t1", "t1", "t1"]
    assert time.sleeps == [2, 2, 2]  # 每次尝试前都先过静默期


def test_retry_delay_doubles_from_five_seconds():
    """重试间隔 5 秒起逐次加倍"""
    assert [retry_delay(attempts) for attempts in range(5)] == [5, 10, 20, 40, 80]


async def test_gives_up_after_max_retries():
    calls = []

    async def refresh(task_id):
        calls.append(task_id)
        raise RuntimeError("一直失败")

    queue, _ = make_queue(refresh, max_retries=2, retry_base_seconds=0.02)
    queue.start()
    try:
        queue.request("t1")
        await wait_idle(queue)
    finally:
        await queue.stop()

    assert calls == ["t1", "t1", "t1"]  # 首次 + 2 次重试
    assert queue.pending_task_ids == []


async def test_retry_wait_does_not_block_other_tasks():
    calls = []

    async def refresh(task_id):
        calls.append(task_id)
        if task_id == "broken":
            raise RuntimeError("这个任务的数据有问题")

    queue, _ = make_queue(refresh, max_retries=1, retry_base_seconds=0.2)
    queue.start()
    try:
        queue.request("broken")
        await wait_until(lambda: calls == ["broken"])  # broken 第一次失败，进入重试等待
        queue.request("healthy")
        await wait_idle(queue)
    finally:
        await queue.stop()

    assert calls == ["broken", "healthy", "broken"]  # healthy 没有陪着重试等待


async def test_requests_before_start_are_computed_once_started():
    calls = []

    async def refresh(task_id):
        calls.append(task_id)

    queue, _ = make_queue(refresh)
    queue.request("t1")  # 消费者还没启动（应用启动早期）
    assert queue.pending_task_ids == ["t1"]

    queue.start()
    try:
        await wait_idle(queue)
    finally:
        await queue.stop()

    assert calls == ["t1"]


async def test_stop_cancels_worker_and_later_requests_do_not_compute():
    calls = []

    async def refresh(task_id):
        calls.append(task_id)
        if len(calls) == 1:
            await asyncio.sleep(60)  # 第一次一直算不完

    time = InstantSleep()
    queue = SummaryRefreshQueue(refresh=refresh, debounce_seconds=0, max_retries=2, sleep=time.sleep)
    queue.start()
    queue.request("t1")
    await wait_until(lambda: calls == ["t1"])

    await queue.stop()
    queue.request("t2")
    await asyncio.sleep(0.01)

    assert calls == ["t1"]  # 停止后入队不再触发计算
    assert queue.pending_task_ids == ["t2"]  # 但任务留着，重新启动后补算

    queue.start()
    queue.request("t3")
    await wait_until(lambda: "t3" in calls)
    await queue.stop()

    assert calls == ["t1", "t2", "t3"]


async def test_request_ignores_empty_id_and_never_raises(monkeypatch):
    calls = []

    async def refresh(task_id):
        calls.append(task_id)

    queue, _ = make_queue(refresh)

    queue.request("")
    queue.request(None)
    assert queue.pending_task_ids == []

    class BrokenEvent:
        def set(self):
            raise RuntimeError("事件循环已关闭")

    monkeypatch.setattr(queue, "_wake", BrokenEvent())
    queue.request("t1")  # 内部出错也不抛到接口层

    assert queue.pending_task_ids == ["t1"]


def test_singleton_uses_default_settings():
    assert isinstance(summary_refresh_queue, SummaryRefreshQueue)
    assert summary_refresh_queue.debounce_seconds == settings.TEST_REPORT_REFRESH_DEBOUNCE_SECONDS
    assert summary_refresh_queue.max_retries == settings.TEST_REPORT_REFRESH_MAX_RETRIES


def test_lifespan_starts_and_stops_the_queue():
    """消费者随应用启动（所有 worker）并在关闭时停止"""
    source = MAIN_PY.read_text(encoding="utf-8")

    assert "summary_refresh_queue.start()" in source
    assert "await summary_refresh_queue.stop()" in source
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_refresh_queue.py -q -p no:cacheprovider`

Expected: 收集阶段报错 `ModuleNotFoundError: No module named 'core.test_report.refresh_queue'`。

- [ ] **Step 3: 实现 `refresh_queue.py`**

新建 `backend-fastapi/core/test_report/refresh_queue.py`：

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试报告汇总刷新队列 - 上报触发、异步、不阻塞上传

每个服务进程一个消费者：静默期合并连续上报、单飞补算、失败退避重试。
进程重启时队列里等待的任务会丢，由读时校验（summary_refresh.ensure_fresh）兜底。
"""
import asyncio
import time
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional

from app.config import settings
from app.database import AsyncSessionLocal
from core.test_report.summary_refresh import refresh_summary
from utils.background_tasks import spawn_background_task
from utils.logging_config import get_logger

logger = get_logger("test_report.refresh")

# 重试间隔的起点，逐次加倍
RETRY_BASE_SECONDS = 5


def retry_delay(attempts: int, base_seconds: float = RETRY_BASE_SECONDS) -> float:
    """第 attempts 次失败后的重试等待秒数：5、10、20、40、80"""
    return base_seconds * (2 ** attempts)


async def refresh_with_new_session(task_id: str) -> None:
    """队列默认使用的重算入口：每次重算用独立会话，不占用上传请求的会话"""
    async with AsyncSessionLocal() as db:
        await refresh_summary(db, task_id)


@dataclass
class _Pending:
    attempts: int = 0        # 已重试次数
    not_before: float = 0.0  # 早于这个时刻（monotonic）不处理，重试等待用


class SummaryRefreshQueue:
    """每进程一个的汇总刷新队列"""

    def __init__(
        self,
        refresh: Optional[Callable[[str], Awaitable[None]]] = None,
        debounce_seconds: Optional[float] = None,
        max_retries: Optional[int] = None,
        retry_base_seconds: float = RETRY_BASE_SECONDS,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._refresh = refresh if refresh is not None else refresh_with_new_session
        self.debounce_seconds = (
            debounce_seconds if debounce_seconds is not None
            else settings.TEST_REPORT_REFRESH_DEBOUNCE_SECONDS
        )
        self.max_retries = (
            max_retries if max_retries is not None
            else settings.TEST_REPORT_REFRESH_MAX_RETRIES
        )
        self._retry_base_seconds = retry_base_seconds
        self._sleep = sleep
        self._clock = clock
        self._pending: dict = {}  # task_id → _Pending，保持入队先后
        self._wake: Optional[asyncio.Event] = None
        self._worker: Optional[asyncio.Task] = None
        self._running = False
        self._active: Optional[str] = None  # 正在静默期或计算中的任务

    @property
    def pending_task_ids(self) -> list:
        """队列里的任务 ID（含正在静默期或计算中的）"""
        task_ids = list(self._pending)
        if self._active is not None and self._active not in self._pending:
            task_ids.append(self._active)
        return task_ids

    @property
    def is_idle(self) -> bool:
        return self._active is None and not self._pending

    def request(self, task_id: str) -> None:
        """入队：只动内存集合，不抛异常到接口层"""
        try:
            if not task_id:
                return
            self._pending.setdefault(task_id, _Pending())
            if self._wake is not None:
                self._wake.set()
        except Exception as e:
            logger.error(f"测试报告汇总刷新入队失败: task_project_id={task_id}, error={e}")

    def start(self) -> None:
        """随应用启动调用（每个 worker 各一次）；重复调用无效果"""
        if self._worker is not None:
            return
        self._wake = asyncio.Event()
        self._running = True
        self._worker = spawn_background_task(self._run(), name="test-report-refresh-queue")

    async def stop(self) -> None:
        """应用关闭时调用：停止消费者；还在等待的任务丢弃，由读时校验兜底"""
        self._running = False
        worker, self._worker = self._worker, None
        if worker is None:
            return
        worker.cancel()
        try:
            await worker
        except asyncio.CancelledError:
            pass

    async def _run(self) -> None:
        while self._running:
            task_id = self._peek_due()
            if task_id is None:
                await self._wait_for_work()
                continue
            self._active = task_id
            attempts = self._pending[task_id].attempts
            try:
                # 静默期：取出后先等一会儿再算，这期间同任务的新上报并进这一次计算
                if self.debounce_seconds > 0:
                    await self._sleep(self.debounce_seconds)
                # 真正开始算之前才出队：计算期间再来的上报会重新入队，算完后补算一次
                self._pending.pop(task_id, None)
                await self._refresh(task_id)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self._schedule_retry(task_id, attempts, e)
            finally:
                self._active = None

    def _peek_due(self) -> Optional[str]:
        """最早一条到期任务的 ID；都在等重试间隔时返回 None"""
        now = self._clock()
        for task_id, pending in self._pending.items():
            if pending.not_before <= now:
                return task_id
        return None

    async def _wait_for_work(self) -> None:
        """等新任务入队；有任务在等重试间隔时，最多等到它到期"""
        self._wake.clear()
        due_times = [pending.not_before for pending in self._pending.values()]
        delay = max(min(due_times) - self._clock(), 0) if due_times else None
        if not delay:
            await self._wake.wait()
            return
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=delay)
        except asyncio.TimeoutError:
            pass  # 重试到期

    def _schedule_retry(self, task_id: str, attempts: int, error: Exception) -> None:
        """重算失败：按 5 秒起逐次加倍的间隔重新排队，超过最大次数放弃（交给读时校验兜底）"""
        if attempts >= self.max_retries:
            logger.error(
                f"测试报告汇总重算失败，已放弃（已重试 {attempts} 次）: task_project_id={task_id}, error={error}"
            )
            return
        delay = retry_delay(attempts, self._retry_base_seconds)
        # 计算期间如果有新上报把它重新入队了，保留那条（立即到期），不覆盖成延后重试
        self._pending.setdefault(task_id, _Pending(attempts + 1, self._clock() + delay))
        logger.error(
            f"测试报告汇总重算失败，{delay:g} 秒后重试（第 {attempts + 1}/{self.max_retries} 次）: "
            f"task_project_id={task_id}, error={error}"
        )


# 每个进程一个；上报接口入队，应用启动时 start()、关闭时 stop()
summary_refresh_queue = SummaryRefreshQueue()
```

- [ ] **Step 4: 运行测试**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_refresh_queue.py -q -p no:cacheprovider`

Expected: `10 passed, 1 failed`——只有 `test_lifespan_starts_and_stops_the_queue` 失败（`main.py` 还没接入）。

- [ ] **Step 5: `main.py` 启停队列**

`backend-fastapi/main.py` 的 `lifespan`，两处修改。

启动段，「测试报告模块启动初始化」块之后：

```python
# 旧
    html_path.mkdir(parents=True, exist_ok=True)
    # ========== 测试报告模块启动初始化结束 ==========
# 新
    html_path.mkdir(parents=True, exist_ok=True)
    # ========== 测试报告模块启动初始化结束 ==========

    # ========== 测试报告汇总刷新队列（所有实例，上报触发重算） ==========
    # 每个进程一个消费者；多进程部署时各进程各自消费自己的上报
    from core.test_report.refresh_queue import summary_refresh_queue
    summary_refresh_queue.start()
    # ========== 测试报告汇总刷新队列结束 ==========
```

关闭段（`yield` 之后）：

```python
# 旧
    # 关闭时停止调度器（未持租约的实例为空操作）
    await scheduler_service.shutdown()
# 新
    # 停止测试报告汇总刷新队列（还在等待的任务丢弃，由读时校验兜底）
    await summary_refresh_queue.stop()
    # 关闭时停止调度器（未持租约的实例为空操作）
    await scheduler_service.shutdown()
```

- [ ] **Step 6: 运行测试，确认通过**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_refresh_queue.py -q -p no:cacheprovider`

Expected: `11 passed in 0.4s` 左右（涉及时序的用例合计不到半秒；连跑三次结果应一致）。

- [ ] **Step 7: 检查点**

Run: `cd backend-fastapi && python -m pytest -q -p no:cacheprovider 2>&1 | tail -1`

Expected: `229 passed`。不提交。

---

### Task 7: 上报接口（上传日志按文件留痕、`taskName`、触发入队）

**Files:**
- Modify: `backend-fastapi/core/test_report/api.py`
- Test: `backend-fastapi/tests/test_test_report_upload_api.py`

**Interfaces:**
- Consumes: Task 1 的 `TestReportUploadLog.task_name` 与四列唯一键；Task 6 的 `summary_refresh_queue.request(task_id)`。
- Produces:
  - `save_upload_log(db, task_project_id, round, testcase_block_id, file_name, url, task_name=None) -> None`
  - `_normalize_task_name(task_name: Optional[str]) -> Optional[str]`（截断到 `MAX_TASK_NAME_LENGTH = 100`）
  - `POST /test-report/upload` 新增可选表单字段 `taskName`；两个上报接口提交成功后都会调用 `summary_refresh_queue.request(task_project_id)`

- [ ] **Step 1: 写失败的测试**

新建 `backend-fastapi/tests/test_test_report_upload_api.py`：

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@File: test_test_report_upload_api.py
@Desc: 上报接口单测：上传日志按 HTML 文件留痕、taskName 可选、上报后触发汇总刷新
"""
import pytest

from core.test_report import api as report_api
from core.test_report.schema import FailReportCreate
from tests.report_test_support import T0, add_upload, read_upload_logs, seed


class FakeUploadFile:
    def __init__(self, filename):
        self.filename = filename

    async def read(self, size=-1):
        return b"<html>report</html>"


class EmptyResult:
    """查询不到任何行时的结果对象"""

    def scalar_one_or_none(self):
        return None


class RecordingQueue:
    """替身队列：只记录入队的任务 ID"""

    def __init__(self):
        self.requested = []

    def request(self, task_id):
        self.requested.append(task_id)


@pytest.fixture
def upload_env(tmp_path, monkeypatch):
    """HTML 落到临时目录；不带聚合过滤；刷新队列换成记录器"""
    monkeypatch.setattr(report_api.settings, "TASK_AGGREGATION_CONFIG", "")
    monkeypatch.setattr(report_api.settings, "TEST_REPORT_HTML_PATH", str(tmp_path))
    queue = RecordingQueue()
    monkeypatch.setattr(report_api, "summary_refresh_queue", queue)
    return queue


async def upload(db, file_name="a.html", **overrides):
    # 直接调用端点函数时 Form 默认值不会被解析，所有参数都显式传
    params = dict(
        taskProjectID="t-1", round=1, testcaseBlockID="blk-1", taskName=None,
        file=FakeUploadFile(file_name), db=db,
    )
    params.update(overrides)
    return await report_api.upload_html(**params)


class TestUploadLog:
    async def test_each_html_file_in_same_block_gets_its_own_row(self, report_db, upload_env):
        """同一个 block 目录下分批上传多个 HTML：各留一行，互不覆盖"""
        await upload(report_db, "a.html")
        await upload(report_db, "b.html", taskName="登录回归")
        await upload(report_db, "c.html", taskName="登录回归")

        logs = read_upload_logs(report_db, "t-1")
        assert [(log.round, log.testcase_block_id, log.file_name) for log in logs] == [
            (1, "blk-1", "a.html"), (1, "blk-1", "b.html"), (1, "blk-1", "c.html"),
        ]

    async def test_reuploading_same_file_updates_instead_of_adding(self, report_db, upload_env, monkeypatch):
        await upload(report_db, "a.html")

        monkeypatch.setattr(report_api.settings, "TEST_REPORT_EXTERNAL_BASE_URL", "http://host-b")
        await upload(report_db, "a.html", taskName="登录回归")

        logs = read_upload_logs(report_db, "t-1")
        assert len(logs) == 1
        assert logs[0].file_url == "http://host-b/test-reports-html/t-1/1/blk-1/a.html"
        assert logs[0].task_name == "登录回归"  # 后补的 taskName 会写上

    async def test_task_name_is_optional_and_truncated_to_100(self, report_db, upload_env):
        await upload(report_db, "a.html")
        await upload(report_db, "b.html", taskName="名" * 150)

        logs = {log.file_name: log for log in read_upload_logs(report_db, "t-1")}
        assert logs["a.html"].task_name is None
        assert logs["b.html"].task_name == "名" * 100

    async def test_unique_key_conflict_falls_back_to_updating_existing_row(self, report_db, upload_env):
        """并发重复上传撞唯一键：回滚后改成更新已存在的那一行，不新增也不报错"""
        add_upload(report_db, "t-1", 1, "a.html")  # 另一个请求已经提交了同一个文件
        await seed(report_db)
        real_execute = report_db.execute
        state = {"blind": True}

        async def execute_once_blind(stmt):
            # 第一次查上传日志时假装没查到（那时对方还没提交）
            if state["blind"] and "FROM test_report_upload_log" in str(stmt):
                state["blind"] = False
                return EmptyResult()
            return await real_execute(stmt)

        report_db.execute = execute_once_blind

        response = await upload(report_db, "a.html")

        assert response.message == "上传成功"
        logs = read_upload_logs(report_db, "t-1")
        assert len(logs) == 1
        assert logs[0].file_url == response.data["url"]


class TestRefreshTrigger:
    async def test_upload_requests_summary_refresh(self, report_db, upload_env):
        await upload(report_db, "a.html")

        assert upload_env.requested == ["t-1"]

    async def test_fail_report_requests_summary_refresh(self, report_db, upload_env):
        response = await report_api.report_fail(
            FailReportCreate(
                taskProjectID="t-2", taskName="登录回归", caseName="用例A", caseFailStep="步骤A",
                caseFailLog="log", failReason="reason", round=1, testcaseBlockID="blk-1",
                logUrl=None, failTime=T0,
            ),
            db=report_db,
        )

        assert response.message == "上报成功"
        assert upload_env.requested == ["t-2"]

    async def test_filtered_out_task_is_neither_stored_nor_queued(self, report_db, monkeypatch, tmp_path):
        """聚合配置过滤掉的任务：不落库、不入队"""
        monkeypatch.setattr(report_api.settings, "TASK_AGGREGATION_CONFIG", '{"g": ["t-known"]}')
        monkeypatch.setattr(report_api.settings, "TEST_REPORT_HTML_PATH", str(tmp_path))
        queue = RecordingQueue()
        monkeypatch.setattr(report_api, "summary_refresh_queue", queue)

        response = await upload(report_db, "a.html", taskProjectID="t-other")

        assert response.message == "上传成功"
        assert read_upload_logs(report_db, "t-other") == []
        assert queue.requested == []
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_upload_api.py -q -p no:cacheprovider`

Expected: `1 failed, 6 errors`（`api` 模块还没有 `summary_refresh_queue` 属性，夹具与用例报 `AttributeError`）。

- [ ] **Step 3: 修改 `api.py`**

`backend-fastapi/core/test_report/api.py`，四处修改。

导入段——加一行 `summary_refresh_queue`，并移除两个未使用的导入（`PaginatedResponse`、`count_categories`，改动前就存在）：

```python
# 旧
from app.base_schema import PaginatedResponse, ResponseModel
# 新
from app.base_schema import ResponseModel
```

```python
# 旧
from core.test_report.service import (
    TestReportSummaryService,
    TestReportDetailQueryService,
    count_categories,
)
from core.test_report.model import TestReportDetail, TestReportUploadLog, TestReportSummary
from core.test_report.utils import (
# 新
from core.test_report.service import (
    TestReportSummaryService,
    TestReportDetailQueryService,
)
from core.test_report.model import TestReportDetail, TestReportUploadLog, TestReportSummary
from core.test_report.refresh_queue import summary_refresh_queue
from core.test_report.utils import (
```

`_cleanup_html_dir` 函数之后、`router = APIRouter(...)` 之前，插入两个辅助函数：

```python


# 上传日志里任务名称字段的最大长度
MAX_TASK_NAME_LENGTH = 100


def _normalize_task_name(task_name: Optional[str]) -> Optional[str]:
    """上报携带的任务名称：没带就是 None；超过 100 字符截断，不拒绝上传"""
    if not task_name:
        return None
    return task_name[:MAX_TASK_NAME_LENGTH]


async def save_upload_log(
    db: AsyncSession,
    task_project_id: str,
    round: int,
    testcase_block_id: str,
    file_name: str,
    url: str,
    task_name: Optional[str] = None,
) -> None:
    """写入或更新一行上传日志：一个 HTML 文件一行，同一个文件重复上传只更新地址和时间"""
    async def load_record() -> Optional[TestReportUploadLog]:
        result = await db.execute(
            select(TestReportUploadLog).where(
                TestReportUploadLog.task_project_id == task_project_id,
                TestReportUploadLog.round == round,
                TestReportUploadLog.testcase_block_id == testcase_block_id,
                TestReportUploadLog.file_name == file_name,
                TestReportUploadLog.is_deleted.is_(False),
            )
        )
        return result.scalar_one_or_none()

    def apply_update(record: TestReportUploadLog) -> None:
        record.file_url = url
        record.upload_time = datetime.now()
        if task_name:
            record.task_name = task_name

    record = await load_record()
    if record is not None:
        apply_update(record)
    else:
        db.add(TestReportUploadLog(
            task_project_id=task_project_id,
            round=round,
            testcase_block_id=testcase_block_id,
            file_name=file_name,
            file_url=url,
            task_name=task_name,
        ))

    try:
        await db.commit()
    except IntegrityError:
        # 并发重复上传撞唯一键：回滚后改成更新已存在的那一行
        await db.rollback()
        record = await load_record()
        if record is not None:
            apply_update(record)
            await db.commit()
```

`report_fail` 末尾：

```python
# 旧
    db.add(detail)
    await db.commit()

    return ResponseModel(message="上报成功")
# 新
    db.add(detail)
    await db.commit()

    # 触发汇总重算：只是入队（内存集合），不等待计算
    summary_refresh_queue.request(data.task_project_id)

    return ResponseModel(message="上报成功")
```

`upload_html`：签名加一个表单参数（放在 `testcaseBlockID` 之后、`file` 之前）：

```python
# 旧
    testcaseBlockID: str = Form(..., description="用例块ID"),
    file: UploadFile = File(..., description="HTML 文件"),
# 新
    testcaseBlockID: str = Form(..., description="用例块ID"),
    taskName: Optional[str] = Form(None, description="任务名称（可选，超过100字符截断）"),
    file: UploadFile = File(..., description="HTML 文件"),
```

函数体里，从注释 `# 记录上传日志（幂等处理）` 起到函数末尾的 `return ResponseModel(message="上传成功", data={"url": url})`（整段「查旧记录 / 更新或新增 / `IntegrityError` 重试」的代码）替换为：

```python
    # 记录上传日志：按「任务 + 轮次 + block + 文件名」判重
    await save_upload_log(
        db,
        task_project_id=taskProjectID,
        round=round,
        testcase_block_id=testcaseBlockID,
        file_name=safe_filename,
        url=url,
        task_name=_normalize_task_name(taskName),
    )

    # 触发汇总重算：只是入队（内存集合），不等待计算
    summary_refresh_queue.request(taskProjectID)

    return ResponseModel(message="上传成功", data={"url": url})
```

- [ ] **Step 4: 运行测试，确认通过**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_upload_api.py -q -p no:cacheprovider`

Expected: `7 passed`

- [ ] **Step 5: 检查点**

Run: `cd backend-fastapi && python -m ruff check core/test_report/api.py tests/test_test_report_upload_api.py && python -m pytest -q -p no:cacheprovider 2>&1 | tail -1`

Expected: `All checks passed!`，然后 `236 passed`。不提交。

---

### Task 8: 接口新增 `passTotal`（成功总数）

**Files:**
- Modify: `backend-fastapi/core/test_report/model.py`、`backend-fastapi/core/test_report/schema.py`、`backend-fastapi/core/test_report/service.py`（`AggregatedReportSummary`）、`backend-fastapi/core/test_report/api.py`（两处聚合响应构造）
- Test: `backend-fastapi/tests/test_test_report_pass_total.py`

**Interfaces:**
- Consumes: 无新依赖。
- Produces:
  - `TestReportSummary.pass_total -> int`（只读属性，`total_cases - fail_total`，不是列）
  - `TestReportSummaryResponse.pass_total`、`TestReportListItem.pass_total`（alias `passTotal`）、`AggregatedReportSummaryResponse.passTotal`
  - `AggregatedReportSummary.pass_total -> int`（组内各子任务的和）
  - 列表（平铺 / 聚合）与汇总详情的响应里都带 `passTotal`

- [ ] **Step 1: 写失败的测试**

新建 `backend-fastapi/tests/test_test_report_pass_total.py`：

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_pass_total.py
@Desc: 接口新增 passTotal（成功总数）：列表与汇总详情都带，聚合行取组内各子任务的和
"""
from datetime import datetime

from core.test_report import api as report_api
from core.test_report import model as report_model
from core.test_report import service as report_service
from core.test_report.schema import (
    AggregatedReportSummaryResponse,
    TestReportListItem,
    TestReportSummaryResponse,
)
from core.test_report.service import AggregatedReportSummary

AGGREGATION_ENV = '{"登录模块回归测试": ["t1", "t2"]}'


def make_summary(task_id, total_cases, fail_total):
    """196 条用例、6 条最终失败这类汇总行的最小字段集"""
    return report_model.TestReportSummary(
        id=task_id,  # 没落库的对象不会生成主键，校验响应模型需要它
        task_project_id=task_id,
        task_name="登录回归",
        total_cases=total_cases,
        execute_total=total_cases,
        fail_total=fail_total,
        pass_rate="96.9%",
        round_stats=[{"round": 1, "fail_count": fail_total}],
        execute_time=datetime(2026, 12, 5, 20, 0, 0),
    )


async def call_list_endpoint():
    return await report_api.get_report_list(
        page=1, page_size=20, task_name=None, business_date=None, db=None
    )


def test_summary_row_exposes_pass_total_without_storing_it():
    """成功总数 = 用例总数 − 最终失败，是模型上的只读属性，不是列"""
    assert make_summary("t1", 196, 6).pass_total == 190
    assert make_summary("t1", 196, 0).pass_total == 196
    assert "pass_total" not in report_model.TestReportSummary.__table__.columns


def test_response_models_expose_pass_total():
    """三个响应模型都有成功总数，序列化后的键是 passTotal"""
    assert TestReportListItem.model_fields["pass_total"].alias == "passTotal"
    assert TestReportSummaryResponse.model_fields["pass_total"].alias == "passTotal"
    assert "passTotal" in AggregatedReportSummaryResponse.model_fields


def test_list_item_serializes_pass_total():
    item = TestReportListItem(
        id="1", taskProjectID="t1", taskName="登录回归",
        totalCases=196, executeTotal=211, failTotal=6, passRate="96.9%", passTotal=190,
    )

    assert item.model_dump(by_alias=True)["passTotal"] == 190


async def test_flat_list_response_carries_pass_total(monkeypatch):
    monkeypatch.setattr(report_api.settings, "TASK_AGGREGATION_CONFIG", "")

    async def fake_list(db, page, page_size, task_name, business_date):
        return [make_summary("t1", 196, 6)], 1, None

    monkeypatch.setattr(report_service.TestReportSummaryService, "get_list_with_filter", fake_list)

    response = await call_list_endpoint()

    assert response.items[0].pass_total == 190
    assert response.model_dump(by_alias=True)["items"][0]["passTotal"] == 190


async def test_aggregated_list_response_sums_pass_total_of_sub_tasks(monkeypatch):
    monkeypatch.setattr(report_api.settings, "TASK_AGGREGATION_CONFIG", AGGREGATION_ENV)
    group = AggregatedReportSummary("登录模块回归测试", [make_summary("t1", 196, 6), make_summary("t2", 100, 10)])

    async def fake_aggregated_list(db, page, page_size, task_name, business_date):
        return [group], 1, None

    monkeypatch.setattr(report_service.TestReportSummaryService, "get_aggregated_list", fake_aggregated_list)

    response = await call_list_endpoint()

    assert response.items[0].passTotal == 190 + 90  # 196 − 6 + 100 − 10


async def test_summary_detail_of_single_task_carries_pass_total(monkeypatch):
    monkeypatch.setattr(report_api.settings, "TASK_AGGREGATION_CONFIG", "")

    async def fake_summary(db, name):
        return make_summary("t1", 196, 6)

    monkeypatch.setattr(report_service.TestReportSummaryService, "get_aggregated_summary", fake_summary)

    response = await report_api.get_report_summary("t1", db=None)

    assert response.pass_total == 190
    assert response.model_dump(by_alias=True)["passTotal"] == 190


async def test_summary_detail_of_group_sums_pass_total(monkeypatch):
    monkeypatch.setattr(report_api.settings, "TASK_AGGREGATION_CONFIG", AGGREGATION_ENV)
    group = AggregatedReportSummary("登录模块回归测试", [make_summary("t1", 196, 6), make_summary("t2", 100, 10)])

    async def fake_summary(db, name):
        return group

    monkeypatch.setattr(report_service.TestReportSummaryService, "get_aggregated_summary", fake_summary)

    response = await report_api.get_report_summary("登录模块回归测试", db=None)

    assert response.pass_total == 280
    assert response.model_dump(by_alias=True)["passTotal"] == 280
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_pass_total.py -q -p no:cacheprovider`

Expected: 7 个用例全部失败（模型没有 `pass_total`，响应模型没有 `passTotal`）。

- [ ] **Step 3: 实现**

`backend-fastapi/core/test_report/model.py`——`TestReportSummary` 在 `raw_purged_at` 那一行之后加只读属性（与下一个类之间保持两个空行）：

```python
    raw_purged_at = Column(DateTime, nullable=True, comment="原始记录被清理的时间，非空后汇总冻结不再重算")  # 新增

    @property
    def pass_total(self) -> int:
        """成功总数 = 用例总数 − 最终失败（接口计算，不落库）"""
        return self.total_cases - self.fail_total
```

`backend-fastapi/core/test_report/schema.py`——三个响应模型。

`TestReportSummaryResponse`：

```python
# 旧
    fail_total: int = Field(..., alias="failTotal")
    pass_rate: str = Field(..., alias="passRate")
    compare_change: Optional[int] = Field(None, alias="compareChange")
    last_fail_total: Optional[int] = Field(None, alias="lastFailTotal")
# 新
    fail_total: int = Field(..., alias="failTotal")
    pass_total: int = Field(..., alias="passTotal")  # 成功总数 = 用例总数 − 最终失败，接口计算
    pass_rate: str = Field(..., alias="passRate")
    compare_change: Optional[int] = Field(None, alias="compareChange")
    last_fail_total: Optional[int] = Field(None, alias="lastFailTotal")
```

`TestReportListItem`：

```python
# 旧
    fail_total: int = Field(..., alias="failTotal")
    pass_rate: str = Field(..., alias="passRate")
    compare_change: Optional[int] = Field(None, alias="compareChange")
    rounds: Optional[int] = Field(None, description="最大执行轮次")
# 新
    fail_total: int = Field(..., alias="failTotal")
    pass_total: int = Field(..., alias="passTotal")  # 成功总数 = 用例总数 − 最终失败，接口计算
    pass_rate: str = Field(..., alias="passRate")
    compare_change: Optional[int] = Field(None, alias="compareChange")
    rounds: Optional[int] = Field(None, description="最大执行轮次")
```

`AggregatedReportSummaryResponse`：

```python
# 旧
    totalCases: int
    executeTotal: int
    failTotal: int
    passRate: str
# 新
    totalCases: int
    executeTotal: int
    failTotal: int
    passTotal: int = 0  # 成功总数，组内各子任务的和
    passRate: str
```

`backend-fastapi/core/test_report/service.py`——`AggregatedReportSummary.__init__`：

```python
# 旧
        self.fail_total = sum(s.fail_total for s in summaries)
        self.pass_rate = self._calculate_pass_rate()
# 新
        self.fail_total = sum(s.fail_total for s in summaries)
        self.pass_total = sum(s.pass_total for s in summaries)
        self.pass_rate = self._calculate_pass_rate()
```

`backend-fastapi/core/test_report/api.py`——两处显式构造聚合响应的地方传值（平铺列表与单任务详情用 `model_validate(汇总行)`，会自动读到模型属性，不用改）：

```python
# 旧（get_report_list 聚合分支）
                failTotal=item.fail_total,
                passRate=item.pass_rate,
# 新
                failTotal=item.fail_total,
                passTotal=item.pass_total,
                passRate=item.pass_rate,
```

```python
# 旧（get_report_summary 聚合分支）
            fail_total=summary.fail_total,
            pass_rate=summary.pass_rate,
# 新
            fail_total=summary.fail_total,
            pass_total=summary.pass_total,
            pass_rate=summary.pass_rate,
```

- [ ] **Step 4: 运行测试，确认通过**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_pass_total.py -q -p no:cacheprovider`

Expected: `7 passed`

- [ ] **Step 5: 检查点**

Run: `cd backend-fastapi && python -m pytest -q -p no:cacheprovider 2>&1 | tail -1`

Expected: `243 passed`。不提交。

---

### Task 9: 清理任务扩展，删除旧的 5 分钟分析任务

**Files:**
- Modify: `backend-fastapi/core/test_report/scheduler.py`（整体重写）、`backend-fastapi/core/test_report/service.py`（删除 `analyze_summary`）、`backend-fastapi/scripts/init_scheduler_jobs.py`、`backend-fastapi/db_init.json`
- Test: `backend-fastapi/tests/test_test_report_cleanup.py`（新建）、`backend-fastapi/tests/test_test_report_rework_contract.py`（追加 3 个用例）

**Interfaces:**
- Consumes: Task 1 的 `raw_purged_at`；Task 2 的 `TEST_REPORT_UPLOAD_LOG_CLEANUP_DAYS`；已有的 `tests/upgrade_queue_test_support.SessionContext`（模仿 `async with AsyncSessionLocal() as db` 的上下文）。
- Produces: `cleanup_old_reports(job_code=None, **kwargs) -> dict`，键 `html_deleted`、`detail_deleted`、`upload_log_deleted`、`summary_frozen`。`TestReportSummaryService.analyze_summary` 与 `check_and_analyze_timeout_reports` 不复存在。

- [ ] **Step 1: 写失败的测试**

新建 `backend-fastapi/tests/test_test_report_cleanup.py`。清理任务自己使用 `AsyncSessionLocal`，所以夹具把它手里的工厂换成内存库，同时把真正的工厂换成直接报错的替身——**这一步不能省**，否则测试会连到真实数据库：

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_cleanup.py
@Desc: 清理任务单测：过期上传日志被删除、原始记录清空的汇总被冻结
"""
import os
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app import database as app_database
from core.test_report import scheduler as report_scheduler
from tests.report_test_support import add_fail, add_summary, read_summary, read_upload_logs, seed
from tests.upgrade_queue_test_support import SessionContext

OLD = datetime.now() - timedelta(days=31)
RECENT = datetime.now() - timedelta(days=1)


def _forbidden_session():
    raise AssertionError("测试不应连接真实数据库")


@pytest.fixture
def cleanup_env(report_db, monkeypatch, tmp_path):
    """清理任务用自己的会话工厂：换成内存库；真会话工厂换成直接报错，测试绝不连真实数据库"""
    monkeypatch.setattr(report_scheduler, "AsyncSessionLocal", lambda: SessionContext(report_db))
    monkeypatch.setattr(app_database, "AsyncSessionLocal", _forbidden_session)
    html_root = tmp_path / "html"
    monkeypatch.setattr(report_scheduler.settings, "TEST_REPORT_HTML_PATH", str(html_root))
    monkeypatch.setattr(report_scheduler.settings, "TEST_REPORT_HTML_CLEANUP_DAYS", 15)
    monkeypatch.setattr(report_scheduler.settings, "TEST_REPORT_DETAIL_CLEANUP_DAYS", 30)
    monkeypatch.setattr(report_scheduler.settings, "TEST_REPORT_UPLOAD_LOG_CLEANUP_DAYS", 30)
    return SimpleNamespace(db=report_db, html_root=html_root)


class TestCleanupOldReports:
    async def test_deletes_expired_upload_logs_by_upload_time(self, cleanup_env):
        from tests.report_test_support import add_upload

        add_upload(cleanup_env.db, "t1", 1, "old.html", upload_time=OLD)
        add_upload(cleanup_env.db, "t1", 1, "recent.html", upload_time=RECENT)
        await seed(cleanup_env.db)

        result = await report_scheduler.cleanup_old_reports()

        assert result["upload_log_deleted"] == 1
        assert [log.file_name for log in read_upload_logs(cleanup_env.db, "t1")] == ["recent.html"]

    async def test_freezes_summaries_whose_raw_rows_are_gone(self, cleanup_env):
        from tests.report_test_support import add_upload

        # 原始记录全部过期：删完后汇总冻结
        add_upload(cleanup_env.db, "purged", 1, "old.html", upload_time=OLD)
        add_fail(cleanup_env.db, "purged", "a", 1, fail_time=OLD, create_time=OLD)
        add_summary(cleanup_env.db, "purged", last_event_time=OLD)
        # 还有近期原始记录：不冻结
        add_upload(cleanup_env.db, "live", 1, "recent.html", upload_time=RECENT)
        add_summary(cleanup_env.db, "live", last_event_time=RECENT)
        # 已删除的报告：保持删除状态，不参与冻结
        add_summary(cleanup_env.db, "deleted", total_cases=5, is_deleted=True)
        await seed(cleanup_env.db)

        result = await report_scheduler.cleanup_old_reports()

        assert result["summary_frozen"] == 1
        assert read_summary(cleanup_env.db, "purged").raw_purged_at is not None
        assert read_summary(cleanup_env.db, "live").raw_purged_at is None
        assert read_summary(cleanup_env.db, "deleted").raw_purged_at is None

    async def test_returns_counts_for_each_kind(self, cleanup_env):
        add_fail(cleanup_env.db, "t1", "a", 1, fail_time=OLD, create_time=OLD)
        add_fail(cleanup_env.db, "t1", "b", 1, fail_time=RECENT, create_time=RECENT)
        await seed(cleanup_env.db)

        result = await report_scheduler.cleanup_old_reports()

        assert result == {"html_deleted": 0, "detail_deleted": 1, "upload_log_deleted": 0, "summary_frozen": 0}

    async def test_deletes_expired_html_files_and_empty_dirs(self, cleanup_env):
        block_dir = cleanup_env.html_root / "t1" / "1" / "blk-1"
        block_dir.mkdir(parents=True)
        old_file = block_dir / "old.html"
        old_file.write_text("report")
        old_timestamp = (datetime.now() - timedelta(days=16)).timestamp()
        os.utime(old_file, (old_timestamp, old_timestamp))

        result = await report_scheduler.cleanup_old_reports()

        assert result["html_deleted"] == 1
        assert not (cleanup_env.html_root / "t1").exists()  # 空目录一并清掉
```

把 `backend-fastapi/tests/test_test_report_rework_contract.py` 整体替换为（在 Task 2 的两个用例之后追加三个）：

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_rework_contract.py
@Desc: 汇总重做的配置与清理项契约：新配置项有默认值，旧的 5 分钟分析任务不再存在
"""
import importlib
import json
from pathlib import Path

from app.config import settings
from core.test_report import scheduler as report_scheduler
from core.test_report import service as report_service

BACKEND_DIR = Path(__file__).resolve().parents[1]
SCHEDULER_MODELS = ("core.scheduler.model.SchedulerJob", "core.scheduler.model.SchedulerLog")
ANALYZE_JOB_CODE = "test_report_analyze"


def test_refresh_settings_have_defaults():
    assert settings.TEST_REPORT_REFRESH_DEBOUNCE_SECONDS == 2
    assert settings.TEST_REPORT_REFRESH_MAX_RETRIES == 5
    assert settings.TEST_REPORT_READ_REPAIR_THRESHOLD_SECONDS == 10
    assert settings.TEST_REPORT_UPLOAD_LOG_CLEANUP_DAYS == 30


def test_analyze_timeout_setting_is_removed():
    """5 分钟分析任务已去掉，超时阈值配置随之删除"""
    assert not hasattr(settings, "ANALYZE_TIMEOUT_MINUTES")


def test_analyze_job_functions_are_removed():
    assert not hasattr(report_scheduler, "check_and_analyze_timeout_reports")
    assert not hasattr(report_service.TestReportSummaryService, "analyze_summary")


def test_seed_data_no_longer_defines_the_analyze_job():
    """任务留在种子数据里、函数却没了的话，调度器每次加载都会报「无法导入任务函数」"""
    seeds = json.loads((BACKEND_DIR / "db_init.json").read_text(encoding="utf-8"))
    scheduler_entries = [entry for entry in seeds if entry["model"] in SCHEDULER_MODELS]
    assert scheduler_entries  # 种子里确实有调度任务，下面的断言不是空转
    assert all(
        ANALYZE_JOB_CODE not in json.dumps(entry["fields"], ensure_ascii=False)
        for entry in scheduler_entries
    )

    init_script = (BACKEND_DIR / "scripts" / "init_scheduler_jobs.py").read_text(encoding="utf-8-sig")
    assert ANALYZE_JOB_CODE not in init_script
    assert "test_report_cleanup" in init_script  # 清理任务保留


def test_seeded_test_report_job_resolves_to_existing_function():
    module_path, _, function_name = "core.test_report.scheduler.cleanup_old_reports".rpartition(".")

    assert hasattr(importlib.import_module(module_path), function_name)
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_cleanup.py tests/test_test_report_rework_contract.py -q -p no:cacheprovider`

Expected: `6 failed, 3 passed`（清理任务 4 个全失败；契约测试里「函数已删除」「种子已移除」两个失败，设置相关的 3 个通过）。

- [ ] **Step 3: 重写 `scheduler.py`**

把 `backend-fastapi/core/test_report/scheduler.py` 整体替换为：

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
测试报告定时任务 - Test Report Scheduler

注意：本模块的函数由调度器任务表按 task_func 字符串动态导入执行
（种子数据见 db_init.json 与 scripts/init_scheduler_jobs.py），
不在代码中静态注册，因此在本仓库内 grep 不到调用点是正常的。

汇总不再由定时任务生成：上报时入队触发重算（core/test_report/refresh_queue.py），
打开页面时另有读时校验兜底（core/test_report/summary_refresh.py 的 ensure_fresh）。
"""
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, not_, select, update

from app.database import AsyncSessionLocal
from app.config import settings
from core.test_report.model import TestReportDetail, TestReportSummary, TestReportUploadLog
from utils.logging_config import get_logger

# 使用专门的 scheduler logger
logger = get_logger("scheduler.test_report")


async def cleanup_old_reports(job_code: str = None, **kwargs) -> dict:
    """
    清理过期的测试报告

    清理规则：
    1. HTML 文件：删除超过 TEST_REPORT_HTML_CLEANUP_DAYS 天的文件，并清理空目录
    2. 失败明细：删除超过 TEST_REPORT_DETAIL_CLEANUP_DAYS 天的记录
    3. 上传日志：删除超过 TEST_REPORT_UPLOAD_LOG_CLEANUP_DAYS 天的记录
    4. 汇总：不删除；原始记录（上传日志 + 失败明细）已全部清掉的任务写入 raw_purged_at（冻结，不再重算）

    Args:
        job_code: 任务编码（由调度器自动传入）
        **kwargs: 其他参数

    Returns:
        dict: 各类对象的清理数量
    """
    html_cleanup_days = settings.TEST_REPORT_HTML_CLEANUP_DAYS
    detail_cleanup_days = settings.TEST_REPORT_DETAIL_CLEANUP_DAYS
    upload_log_cleanup_days = settings.TEST_REPORT_UPLOAD_LOG_CLEANUP_DAYS
    html_path = Path(settings.TEST_REPORT_HTML_PATH)

    logger.info(
        f"[{job_code}] 开始清理过期测试报告，HTML保留天数: {html_cleanup_days}，"
        f"明细保留天数: {detail_cleanup_days}，上传日志保留天数: {upload_log_cleanup_days}"
    )

    # 1. 清理 HTML 文件
    html_deleted_count = 0
    html_error_count = 0
    cutoff_time = datetime.now() - timedelta(days=html_cleanup_days)

    if html_path.exists():
        try:
            for html_file in html_path.rglob("*.html"):
                try:
                    # 获取文件修改时间
                    file_mtime = datetime.fromtimestamp(html_file.stat().st_mtime)
                    if file_mtime < cutoff_time:
                        html_file.unlink()
                        html_deleted_count += 1
                        logger.debug(f"已删除过期 HTML 文件: {html_file}")
                except Exception as e:
                    html_error_count += 1
                    logger.warning(f"删除 HTML 文件失败 {html_file}: {e}")

            # 2. 清理空目录
            for dir_path in sorted(html_path.rglob("*"), key=lambda x: len(x.parts), reverse=True):
                if dir_path.is_dir():
                    try:
                        if not any(dir_path.iterdir()):  # 目录为空
                            dir_path.rmdir()
                            logger.debug(f"已删除空目录: {dir_path}")
                    except Exception as e:
                        logger.warning(f"删除空目录失败 {dir_path}: {e}")

        except Exception as e:
            logger.error(f"清理 HTML 文件目录失败: {e}")
    else:
        logger.warning(f"HTML 文件存储路径不存在: {html_path}")

    # 3. 清理数据库记录，并冻结原始记录已清空的汇总
    detail_deleted_count = 0
    upload_log_deleted_count = 0
    frozen_count = 0
    async with AsyncSessionLocal() as db:
        try:
            now = datetime.now()

            # 删除超过保留天数的明细记录（仅删除未软删除的记录）
            result = await db.execute(
                delete(TestReportDetail).where(
                    TestReportDetail.sys_create_datetime < now - timedelta(days=detail_cleanup_days),
                    TestReportDetail.is_deleted.is_(False)
                )
            )
            detail_deleted_count = result.rowcount

            # 删除超过保留天数的上传日志
            result = await db.execute(
                delete(TestReportUploadLog).where(
                    TestReportUploadLog.upload_time < now - timedelta(days=upload_log_cleanup_days),
                    TestReportUploadLog.is_deleted.is_(False)
                )
            )
            upload_log_deleted_count = result.rowcount

            # 冻结：未删除、尚未冻结、且已没有任何上传日志和失败明细的汇总
            live_upload_tasks = select(TestReportUploadLog.task_project_id).where(
                TestReportUploadLog.is_deleted.is_(False)
            )
            live_detail_tasks = select(TestReportDetail.task_project_id).where(
                TestReportDetail.is_deleted.is_(False)
            )
            result = await db.execute(
                update(TestReportSummary)
                .where(
                    TestReportSummary.raw_purged_at.is_(None),
                    TestReportSummary.is_deleted.is_(False),
                    not_(TestReportSummary.task_project_id.in_(live_upload_tasks)),
                    not_(TestReportSummary.task_project_id.in_(live_detail_tasks)),
                )
                .values(raw_purged_at=now)
            )
            frozen_count = result.rowcount

            await db.commit()

            logger.info(
                f"已删除 {detail_deleted_count} 条过期明细记录、"
                f"{upload_log_deleted_count} 条过期上传日志，冻结 {frozen_count} 个汇总"
            )

        except Exception as e:
            await db.rollback()
            logger.error(f"清理数据库记录失败: {e}")

    logger.info(
        f"清理完成 - HTML文件: 删除 {html_deleted_count} 个, 错误 {html_error_count} 个; "
        f"数据库明细: 删除 {detail_deleted_count} 条; 上传日志: 删除 {upload_log_deleted_count} 条; "
        f"冻结汇总: {frozen_count} 个"
    )
    return {
        "html_deleted": html_deleted_count,
        "detail_deleted": detail_deleted_count,
        "upload_log_deleted": upload_log_deleted_count,
        "summary_frozen": frozen_count,
    }
```

- [ ] **Step 4: `service.py` 删除 `analyze_summary`**

删除 `TestReportSummaryService.analyze_summary` 整个方法：从它上方的 `    @classmethod` 那一行起（原文件第 282 行），到方法体最后的 `            await db.refresh(summary)\n            return summary`（原文件第 440 行）为止，全部删除。删完后这一段应当是：

```python
        summary = await cls.get_by_task_id(db, name)
        if summary is not None:
            await ensure_fresh(db, [summary])
        return summary


def count_categories(all_details: TypingList) -> dict:
```

（`return summary` 与 `def count_categories` 之间正好两个空行。）

随后清掉因此不再使用的三个导入。删除整行 `from collections import Counter`，并把另外两处改为：

```python
# 旧
from core.test_report.model import TestReportDetail, TestReportSummary, TestReportUploadLog
# 新
from core.test_report.model import TestReportDetail, TestReportSummary
```

```python
# 旧
from core.test_report.utils import (
    parse_task_base_name,
    calculate_pass_rate,
# 新
from core.test_report.utils import (
    calculate_pass_rate,
```

- [ ] **Step 5: `init_scheduler_jobs.py` 移除种子**

`backend-fastapi/scripts/init_scheduler_jobs.py` 的 `internal_jobs` 列表里，删除「测试报告分析」这一项（12 行）：

```python
        {
            'name': '测试报告分析',
            'code': 'test_report_analyze',
            'description': '检查超时的测试报告并触发汇总分析',
            'group': 'test_report',
            'trigger_type': 'interval',
            'interval_seconds': 300,  # 每5分钟
            'task_func': 'core.test_report.scheduler.check_and_analyze_timeout_reports',
            'status': 1,  # 启用
            'priority': 5,
            'remark': '内部任务，自动管理',
        },
```

「测试报告清理」那一项保留。

- [ ] **Step 6: `db_init.json` 移除种子**

`db_init.json` 有十万行，不要手工改。在 `backend-fastapi/` 目录下运行下面的脚本：移除旧分析任务的任务记录和它的全部执行日志，并按原格式（缩进 2、CRLF、无结尾换行）回写——已验证按这组参数重新序列化与原文件逐字节一致，所以改动是纯删除。

Run:

```bash
cd backend-fastapi && python - <<'EOF'
import json
path = "db_init.json"
entries = json.load(open(path, encoding="utf-8"))


def is_removed(entry):
    model, fields = entry["model"], entry["fields"]
    if model == "core.scheduler.model.SchedulerJob":
        return fields["code"] == "test_report_analyze"
    if model == "core.scheduler.model.SchedulerLog":
        return fields["job_code"] == "test_report_analyze"
    return False


kept = [entry for entry in entries if not is_removed(entry)]
print("移除", len(entries) - len(kept), "条，剩余", len(kept))
with open(path, "w", encoding="utf-8", newline="") as f:
    f.write(json.dumps(kept, ensure_ascii=False, indent=2).replace("\n", "\r\n"))
EOF
```

Expected: `移除 933 条，剩余 3038`

Run: `cd backend-fastapi && git diff --stat db_init.json`

Expected: ` 1 file changed, 24271 deletions(-)`（只有删除，没有新增）

- [ ] **Step 7: 运行测试，确认通过**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_cleanup.py tests/test_test_report_rework_contract.py -q -p no:cacheprovider`

Expected: `9 passed`

- [ ] **Step 8: 检查点**

Run: `cd backend-fastapi && python -m ruff check core/test_report/scheduler.py core/test_report/service.py scripts/init_scheduler_jobs.py tests/test_test_report_cleanup.py tests/test_test_report_rework_contract.py && python -m pytest -q -p no:cacheprovider 2>&1 | tail -1`

Expected: `All checks passed!`，然后 `250 passed`。不提交。

---

### Task 10: 重置脚本

**Files:**
- Create: `backend-fastapi/scripts/reset_test_report.py`
- Test: `backend-fastapi/tests/test_test_report_reset_script.py`

**Interfaces:**
- Consumes: Task 1 的三张报告表模型；`core.scheduler.model.SchedulerJob`；夹具 `report_db` 里已经建好的 `core_scheduler_job` 表。
- Produces: `remove_analyze_job(db) -> int`、`count_report_rows(db) -> dict`、`wipe_report_tables(db) -> dict`、`parse_args(argv=None)`、`main(argv=None) -> int`。命令行行为：不带参数只移除旧任务并打印行数；`--yes` 才清空三张表。

- [ ] **Step 1: 写失败的测试**

新建 `backend-fastapi/tests/test_test_report_reset_script.py`。夹具在加载脚本**之前**先把真会话工厂换成报错替身，脚本 import 到的就是替身，测试无论如何都连不到真实数据库：

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_reset_script.py
@Desc: 重置脚本单测：旧调度任务有则删、无则跳过；清空三张报告表的范围只限这三张表
"""
import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import select

from app import database as app_database
from core.scheduler.model import SchedulerJob
from tests.report_test_support import add_fail, add_summary, add_upload, seed

BACKEND_DIR = Path(__file__).resolve().parents[1]
SCRIPT = BACKEND_DIR / "scripts" / "reset_test_report.py"
EMPTY_COUNTS = {"test_report_summary": 0, "test_report_detail": 0, "test_report_upload_log": 0}


def _forbidden_session():
    raise AssertionError("测试不应连接真实数据库")


@pytest.fixture
def reset_script(monkeypatch):
    """按路径加载脚本模块。先把真会话工厂换成直接报错，脚本 import 到的就是这个替身"""
    monkeypatch.setattr(app_database, "AsyncSessionLocal", _forbidden_session)
    spec = importlib.util.spec_from_file_location("reset_test_report", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def job_codes(db):
    return [row[0] for row in db.read(select(SchedulerJob.code).order_by(SchedulerJob.code))]


def add_job(db, code):
    db.add(SchedulerJob(name=code, code=code, task_func="core.scheduler.tasks.cleanup_task", status=1))


class TestRemoveAnalyzeJob:
    async def test_removes_the_job_when_present(self, report_db, reset_script):
        add_job(report_db, "test_report_analyze")
        add_job(report_db, "test_report_cleanup")
        await seed(report_db)

        removed = await reset_script.remove_analyze_job(report_db)
        await seed(report_db)

        assert removed == 1
        assert job_codes(report_db) == ["test_report_cleanup"]

    async def test_skips_when_there_is_no_such_job(self, report_db, reset_script):
        """各环境任务表里没有这条记录时不做任何事（幂等）"""
        add_job(report_db, "test_report_cleanup")
        await seed(report_db)

        removed = await reset_script.remove_analyze_job(report_db)
        await seed(report_db)

        assert removed == 0
        assert job_codes(report_db) == ["test_report_cleanup"]


class TestWipeReportTables:
    async def test_counts_every_row_including_soft_deleted(self, report_db, reset_script):
        add_upload(report_db, "t1", 1, "a.html")
        add_fail(report_db, "t1", "a", 1)
        add_summary(report_db, "t1")
        add_summary(report_db, "t2", is_deleted=True)
        await seed(report_db)

        counts = await reset_script.count_report_rows(report_db)

        assert counts == {"test_report_summary": 2, "test_report_detail": 1, "test_report_upload_log": 1}

    async def test_wipe_deletes_only_the_three_report_tables(self, report_db, reset_script):
        add_upload(report_db, "t1", 1, "a.html")
        add_fail(report_db, "t1", "a", 1)
        add_summary(report_db, "t1")
        add_job(report_db, "test_report_cleanup")
        await seed(report_db)

        deleted = await reset_script.wipe_report_tables(report_db)
        await seed(report_db)

        assert deleted == {"test_report_summary": 1, "test_report_detail": 1, "test_report_upload_log": 1}
        assert await reset_script.count_report_rows(report_db) == EMPTY_COUNTS
        assert job_codes(report_db) == ["test_report_cleanup"]  # 调度任务等其他表不动


def test_wipe_requires_explicit_yes_flag(reset_script):
    """不带参数只查看，不清空"""
    assert reset_script.parse_args([]).yes is False
    assert reset_script.parse_args(["--yes"]).yes is True
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_reset_script.py -q -p no:cacheprovider`

Expected: `5 errors`（夹具加载脚本时 `FileNotFoundError`：脚本还不存在）。

- [ ] **Step 3: 实现脚本**

新建 `backend-fastapi/scripts/reset_test_report.py`：

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: reset_test_report.py
@Desc: 测试报告汇总重做后的一次性重置脚本（幂等，部署后手动执行）

1. 移除旧的「测试报告分析」调度任务：有记录才删，没有就跳过
2. 清空旧报告数据：物理删除汇总、失败明细、上传日志三张表的全部记录（需显式传 --yes）

用法：
    python scripts/reset_test_report.py          # 移除旧任务，并打印三张表的行数（不清空）
    python scripts/reset_test_report.py --yes    # 移除旧任务，并清空三张表

旧数据的统计口径有问题，不迁移、不回填，直接清空。
磁盘上的 HTML 文件不在这里处理，由清理任务按 15 天保留期自然过期。
"""
import argparse
import asyncio
import sys
from pathlib import Path

# 添加项目根目录到 Python 路径
sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import delete, func, select

from app.database import AsyncSessionLocal
from core.scheduler.model import SchedulerJob
from core.test_report.model import TestReportDetail, TestReportSummary, TestReportUploadLog

ANALYZE_JOB_CODE = "test_report_analyze"
REPORT_MODELS = (TestReportSummary, TestReportDetail, TestReportUploadLog)


async def remove_analyze_job(db) -> int:
    """删除旧的「测试报告分析」调度任务记录，返回删除的行数（0 表示本来就没有）"""
    result = await db.execute(delete(SchedulerJob).where(SchedulerJob.code == ANALYZE_JOB_CODE))
    return result.rowcount


async def count_report_rows(db) -> dict:
    """三张报告表各自的行数（含软删除的）"""
    counts = {}
    for model in REPORT_MODELS:
        result = await db.execute(select(func.count()).select_from(model))
        counts[model.__tablename__] = result.scalar() or 0
    return counts


async def wipe_report_tables(db) -> dict:
    """物理删除三张报告表的全部记录，返回各表删除的行数"""
    counts = {}
    for model in REPORT_MODELS:
        result = await db.execute(delete(model))
        counts[model.__tablename__] = result.rowcount
    return counts


async def run(wipe: bool) -> None:
    async with AsyncSessionLocal() as db:
        removed = await remove_analyze_job(db)
        await db.commit()
        if removed:
            print(f"旧调度任务 {ANALYZE_JOB_CODE}: 已删除 {removed} 条")
        else:
            print(f"旧调度任务 {ANALYZE_JOB_CODE}: 未找到，跳过")

        if not wipe:
            print("三张报告表当前行数（未清空，清空需加 --yes）:")
            for table_name, count in (await count_report_rows(db)).items():
                print(f"  {table_name}: {count}")
            return

        print("清空旧报告数据:")
        for table_name, count in (await wipe_report_tables(db)).items():
            print(f"  {table_name}: 删除 {count} 条")
        await db.commit()


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="移除旧的测试报告分析任务，并清空旧报告数据")
    parser.add_argument("--yes", action="store_true", help="确认清空汇总、失败明细、上传日志三张表")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    asyncio.run(run(wipe=args.yes))
    return 0


if __name__ == '__main__':
    sys.exit(main())
```

`scripts/*` 目录没有 `__init__.py`，脚本按现有惯例先把项目根目录插进 `sys.path` 再导入项目模块；`ruff.toml` 已对 `scripts/*` 豁免 E402。

- [ ] **Step 4: 运行测试，确认通过**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_reset_script.py -q -p no:cacheprovider`

Expected: `5 passed`

- [ ] **Step 5: 确认脚本能被命令行调用（不连数据库）**

Run: `cd backend-fastapi && python scripts/reset_test_report.py --help`

`--help` 由 argparse 在连接任何数据库之前就处理完并退出。Expected:

```text
usage: reset_test_report.py [-h] [--yes]

移除旧的测试报告分析任务，并清空旧报告数据

options:
  -h, --help  show this help message and exit
  --yes       确认清空汇总、失败明细、上传日志三张表
```

- [ ] **Step 6: 检查点**

Run: `cd backend-fastapi && python -m ruff check scripts/reset_test_report.py tests/test_test_report_reset_script.py && python -m pytest -q -p no:cacheprovider 2>&1 | tail -1`

Expected: `All checks passed!`，然后 `255 passed`。不提交。

---

### Task 11: 明细分类口径与汇总对齐（设计文档未覆盖的补充项）

**背景：** 详情页的「本轮失败 / 每轮都失败 / 不稳定」分类计数和列表，是从失败记录里推「最后一轮」的。重跑后全部通过的执行，第 2 轮没有失败记录，于是被算成「本轮失败 15、不稳定 0」，与同一页面上新的汇总卡片（失败 0、不稳定 15）矛盾。本任务让分类也用汇总的「最后一轮」定义：上传日志与失败记录里出现过的最大轮次。

**Files:**
- Modify: `backend-fastapi/core/test_report/service.py`（`count_categories`、`TestReportDetailQueryService`）、`backend-fastapi/core/test_report/api.py`（`get_report_detail`）
- Test: `backend-fastapi/tests/test_test_report_detail_categories.py`

**Interfaces:**
- Consumes: 无新依赖。
- Produces:
  - `TestReportDetailQueryService.get_last_round(db, task_project_ids) -> int`（没有数据返回 0）
  - `count_categories(all_details, last_round=None) -> dict`、`get_details_by_category(db, task_project_ids, category="all", last_round=None)`、`get_category_counts(db, task_project_ids, last_round=None)`——三个都新增可选的 `last_round`，不传时退回明细里的最大轮次（与原行为一致，现有调用方不受影响）

- [ ] **Step 1: 写失败的测试**

新建 `backend-fastapi/tests/test_test_report_detail_categories.py`：

```python
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
@Time: 2026-12-06
@File: test_test_report_detail_categories.py
@Desc: 明细分类口径与汇总对齐：「最后一轮」取上传日志与失败明细里出现过的最大轮次
"""
from core.test_report import api as report_api
from core.test_report import service as report_service
from core.test_report.service import TestReportDetailQueryService, count_categories
from tests.report_test_support import add_fail, add_upload, seed


class Detail:
    """模拟失败明细行"""

    def __init__(self, case_name, round_no):
        self.case_name = case_name
        self.round = round_no


class TestCountCategories:
    def test_rerun_all_pass_counts_earlier_failures_as_unstable(self):
        """重跑后全部通过：最后一轮在第 2 轮（来自上传日志），第 1 轮失败的用例算不稳定"""
        details = [Detail("a", 1), Detail("b", 1)]

        counts = count_categories(details, last_round=2)

        assert counts == {"all": 2, "finalFail": 0, "alwaysFail": 0, "unstable": 2}

    def test_without_last_round_falls_back_to_detail_rounds(self):
        """不传最后一轮时沿用明细里的最大轮次（与原行为一致）"""
        details = [Detail("a", 1), Detail("a", 2), Detail("b", 1), Detail("b", 2)]

        assert count_categories(details) == {"all": 4, "finalFail": 2, "alwaysFail": 2, "unstable": 0}


class TestGetLastRound:
    async def test_takes_the_max_of_upload_rounds_and_fail_rounds(self, report_db):
        add_upload(report_db, "t1", 1, "a.html")
        add_upload(report_db, "t1", 2, "a.html")
        add_upload(report_db, "t1", 3, "soft-deleted.html", is_deleted=True)  # 软删除的不算
        add_fail(report_db, "t1", "a", 1)
        add_upload(report_db, "t2", 1, "b.html")
        add_fail(report_db, "t2", "b", 1)
        add_fail(report_db, "t2", "b", 2)
        await seed(report_db)

        assert await TestReportDetailQueryService.get_last_round(report_db, ["t1"]) == 2
        assert await TestReportDetailQueryService.get_last_round(report_db, ["t2"]) == 2
        assert await TestReportDetailQueryService.get_last_round(report_db, ["t1", "t2", "t3"]) == 2
        assert await TestReportDetailQueryService.get_last_round(report_db, ["t3"]) == 0


class TestGetDetailsByCategory:
    async def test_rerun_all_pass_moves_failures_to_unstable(self, report_db):
        add_upload(report_db, "t1", 1, "a.html")
        add_upload(report_db, "t1", 1, "b.html")
        add_upload(report_db, "t1", 2, "a.html")  # 第 2 轮重跑通过：没有失败记录
        add_fail(report_db, "t1", "a", 1)
        add_fail(report_db, "t1", "b", 1)
        await seed(report_db)

        final_fail = await TestReportDetailQueryService.get_details_by_category(
            report_db, ["t1"], "final_fail", 2
        )
        unstable = await TestReportDetailQueryService.get_details_by_category(
            report_db, ["t1"], "unstable", 2
        )

        assert final_fail == []
        assert sorted(detail.case_name for detail in unstable) == ["a", "b"]


async def test_detail_endpoint_feeds_last_round_into_counts_and_lists(monkeypatch):
    """明细接口先取最后一轮，再传给分类计数和分类查询，两处口径一致"""
    calls = {}

    async def fake_last_round(db, task_project_ids):
        calls["ids"] = task_project_ids
        return 2

    async def fake_counts(db, task_project_ids, last_round=None):
        calls["counts_round"] = last_round
        return {"all": 2, "finalFail": 0, "alwaysFail": 0, "unstable": 2}

    async def fake_details(db, task_project_ids, category, last_round=None):
        calls["details_round"] = last_round
        return []

    async def fake_get_by_task_id(db, task_id):
        return object()

    monkeypatch.setattr(TestReportDetailQueryService, "get_last_round", fake_last_round)
    monkeypatch.setattr(TestReportDetailQueryService, "get_category_counts", fake_counts)
    monkeypatch.setattr(TestReportDetailQueryService, "get_details_by_category", fake_details)
    monkeypatch.setattr(
        report_service.TestReportSummaryService, "get_by_task_id", fake_get_by_task_id
    )
    monkeypatch.setattr(report_api.settings, "TASK_AGGREGATION_CONFIG", "")

    response = await report_api.get_report_detail("t1", category="all", db=None)

    assert calls == {"ids": ["t1"], "counts_round": 2, "details_round": 2}
    assert response.counts.finalFail == 0
```

- [ ] **Step 2: 运行测试，确认失败**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_detail_categories.py -q -p no:cacheprovider`

Expected: `4 failed, 1 passed`（只有「不传最后一轮时沿用原行为」那一个通过）。

- [ ] **Step 3: 实现**

`backend-fastapi/core/test_report/service.py`——三处修改。

导入段把 `TestReportUploadLog` 加回来（Task 9 删掉过）：

```python
# 旧
from core.test_report.model import TestReportDetail, TestReportSummary
# 新
from core.test_report.model import TestReportDetail, TestReportSummary, TestReportUploadLog
```

`count_categories` 与 `TestReportDetailQueryService` 的开头（到 `get_details_by_category` 的 docstring 为止）替换为：

```python
def count_categories(all_details: TypingList, last_round: Optional[int] = None) -> dict:
    """
    统计各分类的用例数（口径与 get_details_by_category 一致）。

    last_round 是本次执行的最大轮次（上传日志与失败记录里出现过的最大值，由
    TestReportDetailQueryService.get_last_round 给出），不传时退回明细里的最大轮次。
    """
    case_rounds: dict = {}
    for d in all_details:
        case_rounds.setdefault(d.case_name, set()).add(d.round)

    max_round = last_round or max((d.round for d in all_details), default=1)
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
    async def get_last_round(db: AsyncSession, task_project_ids: TypingList[str]) -> int:
        """
        最大的执行轮次：上传日志与失败明细里出现过的最大值，与汇总口径一致；没有数据返回 0。

        重跑后全部通过的执行，最后一轮没有失败记录，只能从上传日志里知道它存在。
        """
        last_round = 0
        for model in (TestReportUploadLog, TestReportDetail):
            result = await db.execute(
                select(func.max(model.round)).where(
                    model.task_project_id.in_(task_project_ids),
                    model.is_deleted.is_(False)
                )
            )
            last_round = max(last_round, result.scalar() or 0)
        return last_round

    @staticmethod
    async def get_details_by_category(
        db: AsyncSession,
        task_project_ids: TypingList[str],  # 改为列表，支持聚合查询
        category: str = "all",
        last_round: Optional[int] = None,
    ) -> List[TestReportDetail]:
        """
        按分类获取明细（支持多 task_project_id）

        :param db: 数据库会话
        :param task_project_ids: 任务执行ID列表
        :param category: 分类（all/final_fail/always_fail/unstable）
        :param last_round: 本次执行的最大轮次，不传时退回明细里的最大轮次
        :return: 明细列表
        """
```

`get_details_by_category` 函数体中间：

```python
# 旧
            case_detail_map[d.case_name] = d

        max_round = max((d.round for d in all_details), default=1)
        last_round_cases = {d.case_name for d in all_details if d.round == max_round}
# 新
            case_detail_map[d.case_name] = d

        max_round = last_round or max((d.round for d in all_details), default=1)
        last_round_cases = {d.case_name for d in all_details if d.round == max_round}
```

`get_category_counts`（文件末尾）：

```python
# 旧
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
# 新
    @staticmethod
    async def get_category_counts(
        db: AsyncSession, task_project_ids: TypingList[str], last_round: Optional[int] = None
    ) -> dict:
        """明细分类计数（供详情页 Tab 角标）。"""
        result = await db.execute(
            select(TestReportDetail).where(
                TestReportDetail.task_project_id.in_(task_project_ids),
                TestReportDetail.is_deleted.is_(False)
            )
        )
        return count_categories(list(result.scalars().all()), last_round)
```

`backend-fastapi/core/test_report/api.py`——`get_report_detail` 里取分类计数与明细的两行：

```python
# 旧
    counts = await TestReportDetailQueryService.get_category_counts(db, task_project_ids)

    details = await TestReportDetailQueryService.get_details_by_category(
        db, task_project_ids, category
    )
# 新
    # 最后一轮取上传日志与失败记录的最大轮次，分类计数和分类列表共用，与汇总口径一致
    last_round = await TestReportDetailQueryService.get_last_round(db, task_project_ids)

    counts = await TestReportDetailQueryService.get_category_counts(db, task_project_ids, last_round)

    details = await TestReportDetailQueryService.get_details_by_category(
        db, task_project_ids, category, last_round
    )
```

- [ ] **Step 4: 运行测试，确认通过**

Run: `cd backend-fastapi && python -m pytest tests/test_test_report_detail_categories.py -q -p no:cacheprovider`

Expected: `5 passed`

- [ ] **Step 5: 检查点**

Run: `cd backend-fastapi && python -m pytest -q -p no:cacheprovider 2>&1 | tail -1`

Expected: `260 passed`。不提交。

---

### Task 12: 前端新增 `passTotal` 类型与「成功总数」卡片

**Files:**
- Modify: `web/apps/web-ele/src/api/core/test-report.ts`、`web/apps/web-ele/src/views/test-report/detail/components/StatsCards.vue`

**Interfaces:**
- Consumes: Task 8 的响应字段 `passTotal`（列表与汇总详情都带）。
- Produces: TS 接口 `TestReportListItem.passTotal: number`、`TestReportSummary.passTotal: number`；详情页统计卡新增「成功总数」。其余页面不改（列表视图不展示这个字段，类型里有它只是为了如实反映响应）。

**说明：** 这两个类型在代码里只被当作参数和 ref 的类型注解使用，没有按它们构造字面量的地方，所以把 `passTotal` 设为必填不会牵连其他文件。

- [ ] **Step 1: 先加卡片，让类型检查失败（红灯）**

`web/apps/web-ele/src/views/test-report/detail/components/StatsCards.vue`，在「通过率」卡片与「失败总数」卡片之间插入一张「成功总数」卡片。改完后这三张卡片连起来是下面这样（中间那张是新增的，前后两张原样不动）：

```vue
    <ElCard class="stats-card">
      <div class="stats-label">通过率</div>
      <div class="stats-value stat-green">{{ summary?.passRate ?? '--' }}</div>
    </ElCard>
    <ElCard class="stats-card">
      <div class="stats-label">成功总数</div>
      <div class="stats-value stat-green">{{ summary?.passTotal ?? '--' }}</div>
    </ElCard>
    <ElCard class="stats-card">
      <div class="stats-label">失败总数</div>
```

Run: `cd web && pnpm check:type`

Expected: 类型检查失败，输出里有 `error TS2339: Property 'passTotal' does not exist on type 'TestReportSummary'`。

- [ ] **Step 2: 补类型，让类型检查通过（绿灯）**

`web/apps/web-ele/src/api/core/test-report.ts`，两个接口各加一行。

`TestReportListItem`：

```ts
// 旧
  executeTotal: number;
  failTotal: number;
  passRate: string;
  compareChange: null | number;
  rounds?: null | number;
// 新
  executeTotal: number;
  failTotal: number;
  passTotal: number;
  passRate: string;
  compareChange: null | number;
  rounds?: null | number;
```

`TestReportSummary`：

```ts
// 旧
  executeTotal: number;
  failTotal: number;
  passRate: string;
  compareChange: null | number;
  lastFailTotal: null | number;
// 新
  executeTotal: number;
  failTotal: number;
  passTotal: number;
  passRate: string;
  compareChange: null | number;
  lastFailTotal: null | number;
```

Run: `cd web && pnpm check:type`

Expected: 类型检查通过（turbo 汇总各包均 `successful`，输出里没有 `error TS`）。

- [ ] **Step 3: lint**

Run:

```bash
cd web && pnpm exec eslint --fix apps/web-ele/src/api/core/test-report.ts apps/web-ele/src/views/test-report/detail/components/StatsCards.vue && pnpm exec eslint apps/web-ele/src/api/core/test-report.ts apps/web-ele/src/views/test-report/detail/components/StatsCards.vue
```

Expected: 两条命令都没有输出（无 lint 问题）。`--fix` 只是统一格式；如果它改动了文件，再跑一次 `pnpm check:type` 确认仍是绿灯。

- [ ] **Step 4: 检查点**

Run: `cd web && pnpm test:unit 2>&1 | tail -8`

Expected: 与改动前一致——本次没有新增前端单测；`packages/@core/preferences` 与 `packages/effects/common-ui` 下各有一个改动前就失败的用例，与本次无关。不提交。

---

### Task 13: 全量回归与交付核对

**Files:** 无新增改动；只运行检查。

- [ ] **Step 1: 后端全量测试**

Run: `cd backend-fastapi && python -m pytest -q -p no:cacheprovider 2>&1 | tail -1`

Expected: `260 passed`

- [ ] **Step 2: 后端 lint（只查本计划触碰的文件）**

Run:

```bash
cd backend-fastapi && python -m ruff check core/test_report app/config.py main.py scripts/reset_test_report.py scripts/init_scheduler_jobs.py alembic/versions/c3e5a7f9b1d2_test_report_summary_refresh.py tests/conftest.py tests/report_test_support.py tests/test_test_report_migration.py tests/test_test_report_rework_contract.py tests/test_test_report_stats.py tests/test_test_report_summary_refresh.py tests/test_test_report_read_repair.py tests/test_test_report_refresh_queue.py tests/test_test_report_upload_api.py tests/test_test_report_pass_total.py tests/test_test_report_cleanup.py tests/test_test_report_reset_script.py tests/test_test_report_detail_categories.py
```

Expected: `All checks passed!`

（不要顺手对 `tests/test_test_report_date_view_api.py` 跑 ruff 后去「修」它：那里有一个改动前就存在的未使用导入，不在本次范围。）

- [ ] **Step 3: 迁移与残留核对**

Run: `cd backend-fastapi && python -m alembic heads 2>/dev/null`

Expected: `c3e5a7f9b1d2 (head)`

Run:

```bash
cd backend-fastapi && grep -rn "check_and_analyze_timeout_reports\|ANALYZE_TIMEOUT_MINUTES\|analyze_summary" --include="*.py" --include="*.env" --include="*.json" . | grep -v "tests/"
```

Expected: 没有输出（业务代码、配置、种子里都没有旧分析任务的残留；测试里出现这三个名字是断言「它不存在」，属正常）。

- [ ] **Step 4: 改动清单核对**

Run: `cd .. && git status --short backend-fastapi web/apps/web-ele/src/api/core/test-report.ts web/apps/web-ele/src/views/test-report/detail`

本计划涉及的文件，对照下面的清单逐项确认（升级队列、配置下发那两部分的改动是之前的工作，也在工作区里，不在本清单内）：

- 修改：`backend-fastapi/core/test_report/{api,model,schema,service,scheduler}.py`、`backend-fastapi/app/config.py`、`backend-fastapi/env/example.env`、`backend-fastapi/main.py`、`backend-fastapi/scripts/init_scheduler_jobs.py`、`backend-fastapi/db_init.json`、`backend-fastapi/tests/conftest.py`、两个前端文件
- 新增：`backend-fastapi/core/test_report/{stats,summary_refresh,refresh_queue}.py`、`backend-fastapi/alembic/versions/c3e5a7f9b1d2_test_report_summary_refresh.py`、`backend-fastapi/scripts/reset_test_report.py`、`backend-fastapi/tests/report_test_support.py`、11 个 `tests/test_test_report_*.py`

全部留在工作区，**不提交**。

### 部署与回滚说明（交付时告知用户）

**部署顺序**（设计文档第 15 节，补充了顺序上的注意点）：

1. 停服务（或进入发布窗口）。旧代码与「同一 block 多个 HTML」的上传日志不兼容——旧接口按三列查记录，遇到多行会报错，所以不要让新旧代码长时间混跑。
2. `cd backend-fastapi && alembic upgrade head`
3. `python scripts/reset_test_report.py --yes`：移除各环境任务表里的旧分析任务记录，清空三张报告表。可重复执行；没有那条任务记录时打印「未找到，跳过」。
4. 启动新版本服务，部署前端。
5. 上报方可选地带上 `taskName`。不带时，全部通过的执行在列表里显示任务 ID；一旦有失败记录，名称会自动补上。

为什么第 3 步要在启动新服务**之前**（或之后再重启一次）：调度器在启动时把任务表加载进内存，脚本删掉的是数据库里的记录；如果服务已经带着旧任务启动，内存里那条任务会继续每 5 分钟报一次「无法导入任务函数」，直到下次重启。

**上线后自检：**

- 定时任务页面不再有「测试报告分析」，「测试报告清理」仍在。
- 上传一个 HTML 后几秒内报告列表出现对应任务；连续上传同一任务的多个文件，用例数等于文件数而不是 block 数。
- 全部通过的执行也出现在列表里，成功总数 = 用例总数。

**回滚：**

- 代码回退到上一版后，`alembic downgrade -1` 要求「同一 block 下只剩一个文件」，否则旧的三列唯一索引建不起来。需要回滚时先执行一次 `python scripts/reset_test_report.py --yes` 清空上传日志，再降级。
- 旧报告数据不迁移、不回填（设计文档已确认），回滚后列表为空，直到新的上报进来。

### 设计文档覆盖对照

| 设计文档章节 | 对应任务 |
|------|------|
| §3.1 上传日志：四列唯一键、`task_name`、`upload_time` 索引 | Task 1 |
| §3.2 汇总：`last_event_time`、`raw_purged_at` | Task 1 |
| §4 统计口径（含回退、任务名称、同比） | Task 3（纯计算）、Task 4（落库） |
| §4.1 行为差异（最后一轮来自上传日志、全部通过可见、执行时间用上传时间） | Task 3、Task 4 |
| §5.1 上传接口：`taskName`、按文件判重、并发冲突处理 | Task 7 |
| §5.3 提交成功后入队、随即返回 | Task 7、Task 6 |
| §6.1 队列：静默期、单飞、重试、消费者串行 | Task 6 |
| §6.2 单任务重算：事务级咨询锁、三种跳过、`last_event_time` | Task 4 |
| §6.3 读时校验：10 秒阈值、平铺 / 聚合 / 详情、`/daily-stats` 不做 | Task 5 |
| §7 清理任务：上传日志 30 天、冻结、返回值 | Task 9 |
| §8 删除分析任务：函数、种子、配置项 | Task 2、Task 9；各环境任务表的记录 → Task 10 |
| §9 重置脚本：有则删、清空需 `--yes`、幂等 | Task 10 |
| §10 数据库迁移 | Task 1 |
| §11 接口 `passTotal` 与前端卡片 | Task 8、Task 12 |
| §12 错误处理（入队不抛、重算异常、迟到上报） | Task 6、Task 5、Task 4 |
| §13 边界情况 | 各任务对应用例；「重跑后全部通过」的明细分类 → Task 11（补充） |
| §14 配置项 | Task 2 |
| §15 部署步骤 | Task 13 的交付说明 |
| §16 测试计划 | 各任务的单测 |
| §17 已确认的决策 | 全局约束 |

**超出设计文档的内容（请在执行前确认是否保留）：**

- **Task 11**：明细分类口径对齐。设计文档没有提到详情页 Tab 的分类计数，但不对齐的话，「重跑后全部通过」的执行在同一页面上会出现「失败 0」与「本轮失败 15」并存的矛盾。整个任务独立，去掉它不影响其他任务。
- **Task 9 的 `db_init.json`**：除任务记录外一并移除了 932 条旧任务的执行日志种子。
- **Task 7 的 `api.py`**：顺手移除两个改动前就存在的未使用导入。

### 执行后自查修正（与上面各任务的代码不一致处，以仓库代码为准）

Task 5 的 `ensure_fresh` 有一处在真实异步会话下才暴露的问题：重算抛错或 `refresh_summary` 提前回滚（已删除 / 已冻结 / 无原始数据）之后，请求会话里已加载的行会全部过期（回滚与 `expire_on_commit` 无关），异步会话下过期后再读属性直接抛 `MissingGreenlet`，接口返回 500——与「重算出错照常返回现有数据」的注释相反。内存 sqlite 的同步假会话会透明惰性加载，所以原单测测不出来。修正：

- `summary_refresh.py`：新增 `reload_expired(db)`，`ensure_fresh` 里只要发生过回滚就调用它，把会话里过期的对象逐个显式刷新。按 `refresh_summary` 的返回值区分「已重算」和「已回滚」。不额外占用数据库连接。
- `tests/report_test_support.py`：`ReportSession` 补 `sync_session` 属性（对齐 `AsyncSession.sync_session`）。
- `tests/test_test_report_read_repair.py`：原「重算失败」用例改为断言失败的行被重载；新增「跳过重算（自己回滚）也要重载」「后一组重算失败时，前一组留着算日报摘要的行一起重载」两个用例。该文件由 13 个变为 15 个，后端全量由 260 变为 262。

验证：用项目自带的 SQLAlchemy 2.0.23 + 真实 `AsyncSession`（内存 sqlite，`pg_advisory_xact_lock` 打桩）走 `get_aggregated_list`，不重载时抛 `MissingGreenlet`，重载后正常返回。

