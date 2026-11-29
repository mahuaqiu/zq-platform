# 测试报告模块 UI 重做 · 设计文档

日期：2026-11-29
状态：已确认（用户在可视化 mockup 评审中逐项定稿）
Mockup 存档：`.superpowers/brainstorm/1916-1795955866/content/`（list-layout / date-view / detail-view / all-reports-tab / aggregation-flow）

## 1. 背景与目标

现有测试报告页面样式硬编码 antd 色板（#52c41a/#ff4d4f/#1890ff），背景写死 `#fafafa`/`#fff`，脱离 Element Plus + Vben 主题体系，暗色模式下显示异常；列表为全部历史平铺，日常"早上复盘昨晚执行"的动线效率低。

目标：

1. 列表页改为**业务日报视图**（默认 Tab），按"报告日"组织，早上打开默认看到昨天 15:00 之后的执行。
2. 全部视觉换 Element Plus 主题变量，支持暗色模式。
3. 顺手修复已发现的功能缺陷（聚合模式删除 404）。

## 2. 范围

**做**：列表页重做（两 Tab）、详情页微调（B 方案）、后端接口配合改动、聚合删除 bug 修复、暗色模式适配。

**不做**（YAGNI）：新筛选（日期范围/字段排序）、导出报告、聚合配置格式与存储结构变更、AI 分析生成逻辑、`should_store_task` 行为、scheduler 逻辑。

## 3. 业务日规则（唯一新增语义）

- 业务日 D 的窗口 = **[D-1 15:00, D 15:00)**，含头不含尾：恰好 15:00:00 的执行属于窗口起点，归 D；恰好 D 15:00:00 的执行归 D+1。
- 默认选中"今天"——早上打开即看到昨天下午 + 凌晨的数据，无需操作。
- 边界计算集中在后端工具函数 `business_day_range(date: str) -> (datetime, datetime)`，直接与 `execute_time`（naive DateTime，`core/test_report/model.py:52`）比较；若部署环境存库为 UTC，仅需修改此函数做换算。
- 日期横条展示最近 **14 天**，未来日期禁用。

## 4. 列表页设计

页面顶部两个 Tab：

```
┌─────────┬──────────┐
│ 📋 日报  │ 全部报告  │   ← 日报默认激活
└─────────┴──────────┘
```

### 4.1 日报 Tab（默认，新增）

**日期横条**：最近 14 天横排（可横向滚动），每格 = 星期 / 日期 / 状态点。

- 状态点规则：当日窗口内有失败 → 红；全部通过 → 绿；无执行 → 灰点；无数据(未来) → 禁用。
- 数据来源：`GET /api/core/test-report/daily-stats?days=14`，一次返回每日 `{date, taskCount, totalCases, failTotal}`。
- 点击日期块切换下方内容，选中项高亮（今日额外显示"今天"角标 + 当日失败数）。

**当日摘要条**：`今天 03-29（03-28 15:00 → 03-29 15:00）` + 任务执行数 + 最近更新时间 + 四个统计：用例总数 / 失败用例 / 平均通过率 / 较前一日。

- 平均通过率 = Σ(用例-失败) / Σ(用例)，按用例数加权，非简单平均。
- 较前一日 = 当日失败用例总数 − 前一日失败用例总数（↑红 ↓绿 →灰）。

**任务表**：按执行时间**正序**（夜跑时间线），分页保留（默认 pageSize=20）。

| 列 | 内容 |
|----|------|
| 执行时间 | `昨天 22:41` / `今天 03:30` 徽标格式 |
| 任务名称 | 文本，超长省略 + tooltip |
| 通过率 | 迷你进度条 + 数值；≥80% 绿，<80% 橙（沿用现有阈值语义） |
| 失败 | Tag：>0 红、=0 绿"零失败" |
| 轮次 | 数字（后端新增返回，见 §6） |
| 同比 | 徽标：↑n 红 / ↓n 绿 / →0 与 -- 灰 |
| 操作 | 详情 / 删除（红色） |

**空状态**：当日无执行显示空态组件"该日无任务执行"，不报错。

### 4.2 全部报告 Tab（现状保留 + 新皮肤）

即现行 `/test-report/list` 的功能集合，功能零变化：

- 任务名称模糊搜索（LIKE）+ 查询/重置；服务端分页（10/20/50/100）。
- 表格列同 §4.1（轮次列同样新增）。
- **皮肤重做**：搜索合并单行（去 label 堆叠）、去表格全边框、颜色全部换 EP 变量、Tag/进度条/徽标同日报。
- 聚合模式行为完全保持现状（见 §5）。

## 5. 聚合逻辑（整理定稿）

### 5.1 现状机制（保持不变的部分）

| 环节 | 规则 |
|------|------|
| 配置 | env `TASK_AGGREGATION_CONFIG`，JSON `{"聚合名": ["任务ID", ...]}`；空 = 平铺模式 |
| 入库 | 配置非空时仅配置内任务 ID 入库（`should_store_task`） |
| 汇总行 | `task_project_id` unique（model.py:36），`analyze_summary` 每晚覆盖更新（service.py:287）——**一行 = 子任务最近一晚**，非历史累计 |
| 列表·聚合 | 每组一行 = 组内子任务最新状态内存合并（数量求和、通过率重算、时间取最新、同比求和、轮次/步骤合并），内存排序分页 |
| 详情 | summary/detail 接口兼容聚合名 |

### 5.2 日报 Tab 的聚合规则（新增）

1. 组内每个子任务 summary **先按业务日窗口过滤**；
2. 窗口内有执行的子任务才并入该组当日行（求和/重算规则同 §5.1，时间取窗口内最新）；
3. 组内当晚无任何执行 → 该组当日不出现（不拿旧数据充数）；
4. 同比 = 窗口内各子任务自身 `compare_change` 求和（语义不变）；
5. `daily-stats` 状态点同样按窗口统计。

与「全部报告」的差异是刻意的：日报显示"当天跑了什么"，全部报告显示"各组最新状态"。

### 5.3 边界情况

- 组内子任务跨 15:00 分界：各按自己的 execute_time 归日，同一组可在相邻两天各出现一行，数字为各自窗口内子任务的合并。
- 停跑的子任务：其旧 summary 不再落入任何日期窗口，不污染日报。
- 聚合组"归日"粒度为**子任务级**（修正：评审中途从"按组最新时间整组归日"改为子任务级过滤，避免停跑子任务永久挂在最新一天）。

## 6. 后端改动

| # | 改动 | 说明 |
|---|------|------|
| 1 | 列表接口加 `businessDate` 参数 | `GET /api/core/test-report?businessDate=YYYY-MM-DD`。平铺模式：SQL 对 `execute_time` 加窗口 where；聚合模式：内存按 §5.2 过滤。响应顶层加 `dailySummary` 对象（taskCount/totalCases/failTotal/avgPassRate/comparePrevDay/lastUpdateTime），仅在传 businessDate 时返回 |
| 2 | 新增 `GET /daily-stats?days=14` | 返回每日 `{date, taskCount, totalCases, failTotal, hasFail}`，两模式均支持；days 上限 31 |
| 3 | 列表响应加 `rounds` 字段 | 取 `round_stats` 最大 round，`round_stats` 为空时返回 null（前端显示 `--`）；平铺（TestReportListItem）与聚合（AggregatedReportSummaryResponse）都返回，前端"轮次"列使用 |
| 4 | 删除接口修复 | `DELETE /{summary_id}`：若 summary_id 命中 `task_aggregation_map` 键，解析出组内 task_project_ids 走原软删+清文件流程；同时兼容 summary 行自身 `task_project_ids` 字段（api.py:328 已有此逻辑，需前置聚合名解析） |
| 5 | 明细接口加分类计数 | `GET /detail/{task_id}` 响应附 `counts: {all, finalFail, alwaysFail, unstable}`，详情页 Tab 角标使用 |

同比语义、`analyze_summary`、schema 其余字段不动。

## 7. 前端改动

### 7.1 结构

```
views/test-report/
├── list/
│   ├── index.vue              # Tab 容器 + 数据加载调度
│   ├── components/
│   │   ├── DailyReportView.vue    # 日期横条 + 摘要条 + 当日表格
│   │   └── AllReportsView.vue     # 现表格新皮肤
│   └── utils.ts               # formatExecuteTime / 同比格式化 / 业务日标签（列表详情共用，消除现有两处复制）
└── detail/                    # 结构不变，样式与小组件微调
```

### 7.2 样式规范

- 颜色一律 EP CSS 变量：`--el-color-success/danger/warning/primary`、`--el-fill-color-*`、`--el-text-color-*`；禁止硬编码 hex。
- 暗色模式验证：Vben 主题切换后页面无写死底色残留。
- 表格：去 `border` 全边框，改 hover 行 + 表头浅底；Tag 用 `el-tag`，进度条用细条 div 或 `el-progress`。

### 7.3 详情页（B · 现状微调）

- 保持信息结构：7 统计卡 → AI 分析 → 轮次分析 → 步骤分布 → 失败明细。
- 7 卡换 EP 变量色（当前 StatsCards.vue 用 #3b82f6/#22c55e/#ef4444/#f59e0b 等 tailwind/antd 色）、统一卡片圆角阴影。
- 失败明细 4 Tab 加数量角标（消费 §6.5 的 counts）。
- AI 区按 `analysisStatus` 显示徽标（分析中/已完成/未触发），不再恒显"等待"文案。
- 返回按钮改"返回日报"，带日期参数回跳当天。

## 8. 错误处理

- `businessDate` 非法格式 → 400 + 明确错误信息。
- 当日无数据 → 空态，不弹错。
- 聚合名删除：配置命中但组内 summaries 全缺 → 返回 404"报告不存在"（保持现状语义）。
- daily-stats 某天查询异常不影响整体响应（单日容错跳过）。

## 9. 测试计划

- 后端 pytest：
  - `business_day_range` 边界（14:59 / 15:00:00 / 15:00:01 三条记录归日）；
  - 聚合组内子任务跨 15:00 分界的归日与合并数字；
  - 按聚合名删除成功路径（明细/汇总/UploadLog 软删 + HTML 目录清理）；
  - daily-stats 计数与 hasFail。
- 前端：`pnpm check:type`；业务日标签（昨天/今天）格式化单测；手动验证暗色模式与两 Tab 切换。

## 10. 已确认的默认决策

1. 15:00 整点归窗口起点（含头不含尾）——用户未回复，按推荐执行，spec 落盘后可改。
2. 「全部报告」Tab 保留为第二 Tab——用户在 mockup 评审中确认保留。
3. 详情页取 B 方案（现状微调）；列表主视图取日期横条方案。
4. 同比语义（逐任务 本次−上次，聚合求和）不变。
