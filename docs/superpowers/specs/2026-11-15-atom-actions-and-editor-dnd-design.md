# 原子方法动态化 + 场景编辑器拖拽交互 设计

- 日期：2026-11-15
- 状态：设计定稿（UI 原型 v1：`docs/mockups/atom-actions-ui.html`，AW YAML 样例：`docs/aw-actions.yaml`）
- 涉及仓库：zq-platform（本仓库，主体）；testcase（后续提供 AW YAML 生成脚本，独立交付）

## 1. 背景与目标

场景回放一期把操作类型清单硬编码在两处（前端 `scenarioTypes.ts`、后端 `exporter.TYPE_NAMES`），带来两个问题：

1. **清单写死**：原子 AW 的真实源头在 testcase 工程（BaseAW 等），worker 注册表已有 38+ 执行器，硬编码的 21 个既不全也无法跟随 testcase 演进；testcase 另一分支的原子 AW 有几十个。
2. **选择交互不可扩展**：编辑器改类型/归类走「点标签弹分组菜单（TypeGroupMenu）+ 抽屉类型下拉」，插入 AW 走弹窗平铺下拉——方法一多就没法选。

目标：

- 原子方法清单**不写死**：以 **AW YAML 导入**为更新机制（testcase 工程脚本生成 YAML，平台按 code upsert 入库），并提供**管理页**（分组列表/搜索/启停/排序/手工新建）。
- 编辑器交互重做：右侧常驻**原子 AW 面板**（分组折叠+搜索），**拖方法到卡片上=改类型/归类**（替代菜单与下拉）；**插入 AW 弹窗重做**为分组+搜索+拖放选定+参数表单。

### 1.1 决策记录

| 决策 | 结论 | 来源 |
|---|---|---|
| 同步数据源 | **AW YAML 导入**（testcase 工程建 AW YAML + 脚本生成；不选 worker 运行时同步、不选手动 CRUD） | 用户拍板 |
| 拖拽作用对象 | 拖方法到**已有卡片**＝改类型/归类；**插入新步骤走重做的弹窗**（弹窗内拖放选定），不拖到时间线 | 用户拍板 |
| 参数表单 | **插入弹窗表单由该 AW 的 params 驱动**（每 AW 字段不一样；无 params 回退通用参数区）；抽屉（编辑已有步骤）本期保持按已知类型硬编码，二期统一 schema 驱动 | 用户确认"参数按每个 AW 不一样" |
| 归类菜单去留 | TypeGroupMenu 卡片标签菜单、抽屉类型下拉**移除**——类型选择只剩拖拽一套交互 | 用户诉求（去掉下拉选择） |
| 管理页写路径 | **只留 YAML 导入**（不做「新建」）；列表保留 启停/排序/删除/改名 等轻量管理 | 用户拍板 |

## 2. AW YAML 契约（testcase 工程脚本按此生成）

样例：`docs/aw-actions.yaml`（按当前 testcase BaseAW 整理：**7 组 · 42 方法 · 8 验证类**）。

```yaml
version: 1
generated_at: "2026-11-15 20:00:00"
source: testcase/aw/base_aw.py
groups:                                # 分组定义，顺序即展示顺序
  - {key: click, label: 点击}
  - {key: verify, label: 验证}
  # ...
actions:
  - code: ocr_click                    # 与 worker Action.action_type 对齐（唯一标识）
    name: 点击OCR文字                   # 中文名（缺省用 code）
    category: click                    # 必须能对上 groups[].key，未定义时拒绝导入
    verify: false                      # true = 拖到卡片上直接转 verify 断言步骤
    description: OCR 识别并点击命中的文字
    params:                            # 每 AW 各自的参数字段定义；插入弹窗表单按它渲染
      - {key: target, label: 目标文字, type: string, required: true}
      - {key: match_mode, label: 匹配模式, type: enum, options: [exact, contains, regex]}
      # type: string|int|number|bool|enum
```

约定：

- `screenshot` / `note` / `verify`(容器) 为平台内置节点，不进 YAML；
- `drag` 是 `swipe` 的语义别名（BaseAW.drag 直接转发 swipe），不单列；
- 同文件内 `code` 不得重复；`category` 必须能对上 `groups[].key`（平台校验，不合法项拒绝导入并报行号）。

## 3. 数据模型与后端（zq-platform）

### 3.1 新表 `scenario_action_atom`

```
code            String(50)  pk/uk     -- 与 worker action_type 对齐
name            String(50)            -- 中文名
category        String(30)            -- 分组 key（screenshot/note/verify 内置节点不进本表）
sort            Integer               -- 组内排序（人工可调，导入不覆盖）
verify          Boolean default false -- 验证类标记
description     Text null
params_schema   JSON null             -- YAML params 原样入库（二期用）
enabled         Boolean default true
source          String(10)            -- manual | import
（继承 BaseModel：is_deleted/sys_* 等）
```

分组（groups）不建表：前端按返回数据的 `category` 归组，组定义由导入数据 + 固定内置组（`未分组`、内置节点 `截图/备注/验证点`）拼出，展示顺序 = YAML groups 顺序 → 未分组 → 内置组。

### 3.2 API（挂进既有 scenario 路由，`/api/core/scenario/action-atom`）

| 方法 | 说明 |
|---|---|
| `GET /action-atom` | 全量分组列表（enabled 过滤参数可选），编辑页面板/管理页/插入弹窗共用 |
| `POST /action-atom/import` | **唯一的批量写入入口**（不做新建）。导入 YAML（multipart 文件或 json body `{yaml_text}`）。解析+校验后**单事务 upsert**：新 code 插入（sort=当前组内最大+1，enabled=true，source=import）；已有 code 更新 name/category/verify/description/params_schema，**保留 sort/enabled**；YAML 缺失项**不动**。返回 `{groups, added, updated}` |
| `PUT /action-atom/{code}` | 轻量管理：改 name/category/enabled/description（source 保持不变） |
| `POST /action-atom/{code}/move` | 上移/下移（dir=-1/1，组内交换 sort） |
| `DELETE /action-atom/{code}` | 软删（步骤不级联，展示回退 code 原文） |

导入错误处理：YAML 语法错/缺 actions/code 重复/category 未定义/verify 缺省 → 400 带具体行号或 code 列表；单事务保证全进或全不进。

### 3.3 导出联动

`exporter.render_markdown` 的 TYPE_NAMES 改为查 `scenario_action_atom`（一次查询加载全表），查不到回退 code 原文——导出 md 的「{类型名}」随导入自动更新。

### 3.4 种子

数据迁移插入当前 `scenarioTypes.ts` 的 21 个类型（含分组/验证标记，**params_schema 与 `docs/aw-actions.yaml` 同源**，保证插入弹窗表单开箱即按 AW 渲染），**零导入开箱即用**且与现 UI 一致；`screenshot/note/verify` 三个内置节点为代码常量不进表。

菜单种子：`init_all_menus.py` 在「场景回放」下增子菜单「原子方法」。

## 4. 前端（web-ele）

### 4.1 数据层

- 新 composable `useAtomActions`（模块级缓存 + fetch 一次，导入/编辑后失效重拉），提供 `groups`（有序分组+项）、`nameOf(code)`、`isVerify(code)`、`classifiable(code)`。
- `scenarioTypes.ts` 改为薄壳：`TYPE_NAMES`/`TYPE_GROUPS` 从 store 派生（保留 `buildTypeChange`/`effectiveType`/`isVerifyType` 等纯函数）；`VERIFY_SUBS` 由 verify:true 的 code 派生。store 未加载完成时回退种子映射（避免首屏闪烁）。

### 4.2 原子方法管理页 `views/scenario/atoms.vue`

- 工具行：搜索（code/中文名）+「导入 AW YAML」+ 统计 chip（x 组 · y 方法）。**不做新建**——写路径只有 YAML 导入。
- 列表：分组折叠块 → 行 = code(mono) / 中文名 / 验证类橙标 / 描述 / 来源标记(导入|手动) / 启用开关 / ↑↓ / 删除。
- 导入弹窗：`上传文件 | 粘贴文本` 两 tab → 解析预览「x 组 · y 方法（新增 a · 更新 b）」→ 确认导入 → toast。

### 4.3 编辑器（`edit.vue`）拖拽交互

- **右侧常驻原子面板**（280px，可折叠成竖条）：搜索框 + 分组折叠列表（组内按 sort），项 = 中文名 + code 小字，验证类橙色；项 `draggable`。
- **改类型/归类**：HTML5 DnD——拖起面板项时全部卡片进入 droppable 高亮态；卡片 dragover 高亮 + 「松开完成归类」浮层；drop 后复用 `buildTypeChange`（验证类 → verify 结构 source=verify；其它 → 只改 action_type；note/screenshot 内置节点不出现在面板），走 `pushHist` 支持 Ctrl+Z。落点只有**卡片**（不拖时间线间隙）。
- **插入 AW 弹窗重做**（InsertAwModal）：左侧 = 同一面板数据的分组+搜索列表（AW 卡片外观，验证类橙色左边条+徽标）；右侧 = **落点槽**（拖入或单击方法即选定，高亮已选 chip + 重选）→ **参数表单由该 AW 的 params_schema 驱动**（string→文本框 / int·number→数字框 / bool→开关 / enum→下拉 / required 带星号；无 params 回退通用 key-value 参数区）→ 归属用户选择 → 插入到时间线末尾（沿用现有 ↑↓ 调序与 scenario_step 广播刷新）。
- 卡片类型标签改为**只读展示**；抽屉内类型字段改只读 + 「从右侧面板拖到卡片上改类型」提示；删除 TypeGroupMenu 组件引用。
- 面板折叠态保留竖条可展开；面板在编辑页/插入弹窗共用同一渲染组件（新 `AtomPalette.vue`）。

### 4.4 兼容与降级

- 已有步骤的 action_type 不在清单（如 AW 改码）：显示 code 原文，仍可拖拽改类型；
- 删除/禁用原子方法不级联步骤；导出对禁用项照常显示名称（查表回退 code）；
- 撤销栈不变；批量操作不变；verify 结构（sub/target/timeout）不变。

## 5. 测试策略

- 后端：YAML 解析（语法错/缺 actions/code 重复/category 未定义，逐项报错）、导入 upsert 语义（新增/更新且保留 sort+enabled/缺失项不动/事务回滚）、GET 分组排序、exporter 类型名联动、move 交换 sort。
- 前端：面板分组+搜索过滤、拖拽改类型（验证类转 verify、可撤销）、插入弹窗拖放/单击选定、导入弹窗预览与结果 toast（vitest + 手动对照原型）。
- 手动验收：导入 `docs/aw-actions.yaml`（42 方法）后全链路——管理页可见 7 组 → 编辑器面板拖 `ocr_assert` 到卡片转 verify → 插入弹窗拖 `cmd_exec` 建步骤 → 导出 md 类型名正确。

## 6. 分期

- **本期**：上表全部（管理页 + 导入 + 编辑器拖拽 + 弹窗重做（params 驱动表单）+ 导出联动 + 种子）。
- **二期候选**：抽屉（编辑已有步骤）参数表单 schema 驱动；导入时对 YAML 缺失项标记「已不存在」；AW YAML 生成脚本落在 testcase 工程（独立交付）。
