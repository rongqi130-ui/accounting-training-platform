# UI-05 A01 凭证录入工作台视觉改造验收记录

- 日期：2026-12-08
- 分支：`feature/v0.3.0-ui`
- 接手基线：`ed79e4bfa602a86ad820b63ad078a908b7a9ab45`（第三次双线整合合并提交，树 `8b4255a`），接手时 HEAD `e123c4e`
- 自动化基线：162 项（第三次整合报告记录值）
- Gogs 工单：#26「后续 UI 改造任务」下的 UI-05 专项工单（见第 9 节）
- 交付状态：已独立验收、已人工视觉确认、已发布至 `feature/v0.3.0-ui`（原记录为「待独立验收与人工视觉确认」，于 2026-12-09 发布收尾时更正）
  - UI-05 独立验收：2026-12-09 通过，验收基线 `ebf0cb9`（树 `7139fab`），报告 `E:/software/kuaiji/audit-ui-05-ebf0cb9/UI-05-independent-acceptance.md`
  - UI-05-R1 专项修复：`b4d4deb`（树 `f4b756b`），2026-12-09 独立复验通过，报告 `E:/software/kuaiji/audit-ui-05-r1-b4d4deb/UI-05-R1-independent-acceptance.md`
  - 人工视觉确认：用户已确认 UI-05-R1 截图通过
  - 最终源码基线与发布记录：`07e4d3b`，见 `docs/ui-05-r1/release.md`

## 1. 接手检查

| 项目 | 结论 |
| --- | --- |
| Git 状态 | `feature/v0.3.0-ui`，HEAD `e123c4e`，暂存区为空；未跟踪仅 `.workbuddy-ai/`、`docs/ui-01/`、`docs/ui-02/`（接手时既有，本轮未动） |
| 提交记录 | `e123c4e → cccc336 → 793c1b2 → ed79e4b`，无 UI-05 相关提交 |
| 设计体系 | 已读 `AGENTS.md`、`docs/ui-design/design-system.md`、`docs/ui-03/acceptance.md`、`docs/ui-04/acceptance.md`、`docs/ui-04-r1/acceptance.md`、`docs/v0.3.0-round3-integration.md` |
| 运行环境 | `Dev.ps1 -Lane UI`，`http://127.0.0.1:8002/`，共享 Python 3.10.6 / Django 5.2.20 |
| 数据库 | 仅使用 `v030-dev-env/ui/db.sqlite3`（合成账号 `demo_student01`~`demo_student09`、`demo_teacher`）；未打开、未迁移、未写入任何正式库 |
| 采集可重复性 | 为反复采集同一组证据，隔离库在两次浏览器运行之间用 SQL 复位为流程前状态（仅合成数据，复位前已备份到系统临时目录，未进入仓库） |

## 2. A01 现状调查

### 2.1 入口与模板复用关系

| 入口 | 路由 | 视图 | 模板 |
| --- | --- | --- | --- |
| 自主实训凭证录入 | `/practice/<pk>/edit/` | `practice.views.edit` | `practice/edit.html` + `basic_accounting/voucher_fields.html` |
| 自主实训自动保存 | `/practice/<pk>/autosave/` | `practice.views.autosave` | 无模板（JSON：`saved`/`invalid`/`conflict`/`completed`） |
| 班级任务凭证录入 | `/tasks/<id>/vouchers/` | `basic_accounting.views.edit` | `basic_accounting/edit.html` + 同一个 `voucher_fields.html` |
| 班级任务账簿与报表 | `/tasks/<id>/vouchers/<event>/` | `basic_accounting.views.submission` | `submission.html` + `report_content.html` |
| 成绩详情账簿与报表 | `/practice/<pk>/result/` | `practice.views.result` | `result.html`（`.sp-report` 作用域）+ 同一个 `report_content.html` |
| 提交评分 | 上述两个录入页 POST `action=submit` | 同视图 | — |

- `voucher_fields.html` **只被这两个 A01 入口使用**，B01 分岗工作台（`finance_roles`）不引用它。
- `report_content.html` 被班级任务账簿页与成绩详情页共用；`grading_details.html` 被成绩详情、错题详情、教师试评分三处共用。本轮均未改动。
- `student_navigation.html` 是学生侧六个页面的公共导航（自主实训首页、案例目录、历史成绩、成绩详情、错题记录、错题详情）。本轮只做加法：新增 `practice_page="voucher"` 分支，并把「自主实训」高亮条件由「非 history/mistakes」改为「无 nav_active 或 practice」，保证原有页面输出不变（第 7.4 节逐像素验证）。
- 自动保存脚本 `practice/autosave.js` 只挂在 `practice/edit.html`，班级任务页没有自动保存（保存靠 POST `action=save`）。

### 2.2 改造前的问题

改造前两页均为公共绿色主题：无深色导航、无工具栏、无汇总条、无锚点导航；卡片内距 `clamp(1rem, 3vw, 1.4rem)`、控件 `2.7rem` 高、圆角 `.48rem`；三笔业务纵向堆叠，1920×1080 下文档高约 1040px，一屏只能看全两笔；没有借/贷方向标记、没有每笔差额、没有页内合计；字段错误是整块红底列表，错误态下标签与控件错位。改造前证据见 `shots/before-a01-practice-1920x1080.png`、`before-a01-class-task-1920x1080.png`、`before-a01-practice-errors-1920x1080.png`。

## 3. 改造范围

按任务书建议的七段结构组织，两个 A01 入口共用同一套组件与令牌：

| 段 | 内容 | 落点 |
| --- | --- | --- |
| 1 深色导航 | 224px 深色侧栏：品牌、主导航、本页锚点（期初口径 / 三笔分录 / 合计提交 / 返回任务）、账户区 | `student_navigation.html` |
| 2 工具栏 | 48px：面包屑 + 20px 标题 + 状态徽章 + 账套号 + 返回入口 | `a01-toolbar` |
| 3 汇总条 | 期初银行存款（借）、期初实收资本（贷）、业务笔数、评分口径（班级任务页为保存方式） | `a01-summary` |
| 4 草稿状态条 | 原 `#draft-controls` 节点全部保留：状态、重试、加载服务器草稿、用本机草稿继续、保留服务器草稿、差异列表、其他草稿、查看正式结果 | `a01-draft`（仅自主实训页） |
| 5 业务分录区 | 每笔业务一张卡片：左「原始凭证」（单据名 + 业务描述），右「借贷分录」（摘要 / 借方科目+金额 / 贷方科目+金额），卡头带实时借贷差额徽章 | `voucher_fields.html` + `a01-entry` |
| 6 提交条 | 贴底：借方合计、贷方合计、差额 + 保存与提交两个真实按钮 | `a01-actions` |
| 7 脚注 | 实时计算仅供参考、提交由服务端校验、教学简化口径 | `a01-footnote` |

### 3.1 逐项对照任务书的录入体验要求

| 要求 | 处理 |
| --- | --- |
| 科目选择 | 保留后端 `ACCOUNTS` 五个科目与「请选择」，下拉 476px，标签 12px/500 |
| 日期摘要 | **表单没有日期字段**（`VoucherForm` 只有 `memo` 与四个科目/金额字段），未新增；摘要保留 `max_length=120`，独占整行 |
| 借贷金额 | 右对齐 + `Source Code Pro` 等宽数字 + `tabular-nums`；每笔卡片头实时显示「借贷平衡 x」或「差额 x」；页内合计与差额贴底常驻 |
| 分录增删 | **后端固定三笔业务**（`case_a01.SOURCES`），没有增删分录的接口与模型，未伪造按钮；改为侧栏三笔业务锚点切换，`:target` 高亮当前笔 |
| 业务切换 | 侧栏「A01-01/02/03 分录」锚点 + `scroll-margin-top`，切换即定位 |
| 原始凭证阅读 | 单据名与业务描述独立成「原始凭证」面板，与录入区并排；未编造单据图片或金额（案例无附件） |
| 字段错误 | 保留服务端 `errorlist`，改为行内红字 + 红边框；展示层补 `aria-invalid="true"`（15 个必填错误时 15 个字段全部标记） |
| 长科目名 | 科目列 `minmax(0,1fr)`，下拉 100% 宽并允许收缩；最长「6001 主营业务收入」在 390px 下不换行溢出 |
| 等宽数字 | 金额、差额、合计、凭证编号统一 `--wb-mono` + `tabular-nums` |
| 键盘焦点 | 沿用 `dashboard.css` 的 `:focus-visible` 2px 蓝框；锚点、按钮、下拉均可聚焦，`skip-link` 仍为首个 Tab 落点 |

### 3.2 明确未做的部分

- 没有新增日期、附件、分录增删、参考金额等后端不存在的字段或按钮。
- 没有修改 `autosave.js`、`practice/services.py`、`practice/views.py`、`basic_accounting/views.py`、`forms.py`、模型、迁移、评分与权限。
- 班级任务页的期初余额仍按模板常量 `10000.00` 展示（与 `case_a01.OPENING` 一致）；班级任务视图未传期初字典，按约定不改 Python，已在模板注释说明。
- 账簿与报表页（`submission.html`）保持原样：它属于结果查看页而非录入工作台，成绩详情页的报表块已由 UI-04 改造。

## 4. 修改文件

| 文件 | 说明 |
| --- | --- |
| `practice/templates/practice/edit.html` | 自主实训 A01 工作台：深色导航、工具栏、汇总条、草稿状态条、分录区、提交条、脚注；保留 `#practice-draft` 全部 `data-*`、CSRF、`revision` 隐藏域与两个提交按钮 |
| `basic_accounting/templates/basic_accounting/edit.html` | 班级任务 A01 工作台：同一套组件，保留 `revision` 与 `draft_version` 隐藏域、两个提交按钮与 `non_field_errors` |
| `basic_accounting/templates/basic_accounting/voucher_fields.html` | 单笔业务组件：原始凭证面板 + 借贷分录网格；`aria-labelledby="source-<code>"` 与字段顺序保持不变 |
| `basic_accounting/templates/basic_accounting/voucher_workspace.css` | 新增：`.a01-workbench` 作用域内的全部工作台样式与 1250/1080/720/390 断点 |
| `basic_accounting/templates/basic_accounting/voucher_workspace.js` | 新增：只读表单值，计算每笔差额与页内合计、补 `aria-invalid`；不写字段、不拦截提交、不参与保存 |
| `practice/templates/practice/student_navigation.html` | 新增 `voucher` 分支与锚点；修正「自主实训」高亮条件 |
| `docs/ui-05/` | 本报告、`capture.mjs`、`chrome-report-before.json`、`chrome-report-after.json`、45 张截图 |
| `docs/development-log.md` | 本阶段开发日志 |

未修改：任何 `.py`、模型、迁移、`styles.css`、`dashboard.css`、`autosave.js`、`report_content.html`、`grading_details.html`、B01 分岗工作台，以及 UI-01~04 的历史证据。

### 4.1 表单载荷一致性

| 页面 | 字段 | 结论 |
| --- | --- | --- |
| 自主实训 | `csrfmiddlewaretoken`、`revision`、`A01-0{1,2,3}-{memo,debit_account,debit_amount,credit_account,credit_amount}` 共 17 个 | 与改造前完全一致，浏览器实测 `FormData` 键集合相同 |
| 班级任务 | 上述 15 个 + `csrfmiddlewaretoken`、`revision`、`draft_version` 共 18 个 | 与改造前一致，`保存草稿` 后 `draft_version` 0 → 1 |

字段在 DOM 中的顺序也保持不变（`memo`、`debit_account`、`debit_amount`、`credit_account`、`credit_amount`），因此改造前写入浏览器的本机草稿仍能按索引正确恢复。

## 5. 设计对齐

| 项 | 规范值 | 实测 |
| --- | --- | --- |
| 侧栏宽 | 224px（≤1250px 收窄 192px） | 224px @1920 |
| 工具栏高 | ≥48px | 48px |
| 控件高 | 26–28px（窄屏可放大） | 28px；≤720px 32px |
| 圆角 | 4px（徽章 2px） | 4px / 2px |
| 正文字号 | 13px/20px | 13px/20px |
| 标签与表格字号 | 12px | 12px |
| 金额对齐 | 右对齐等宽数字 | `text-align:right` + `Source Code Pro` + `tabular-nums` |
| 语义色 | 中性/蓝/琥珀/绿/错误 | 差额徽章琥珀、平衡徽章绿、错误红边框、草稿状态按语义着色 |
| 宽度分配 | — | 1920：卡片 1664（资料 958 / 字段 704）；1366：资料 404 / 字段 704 |

## 6. 自动化与静态检查

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 全量回归 | `Dev.ps1 -Lane UI -Action Test` | Found 162 test(s)，Ran 162 tests in 44.132s，**OK** |
| Django 配置 | `Dev.ps1 -Lane UI -Action Check` | System check identified no issues (0 silenced) |
| 迁移一致性 | `manage.py makemigrations --check --dry-run` | No changes detected |
| 展示脚本语法 | `node --check voucher_workspace.js` | 通过 |
| 采集脚本语法 | `node --check docs/ui-05/capture.mjs` | 通过 |
| 差异检查 | `git diff --check` | 通过 |

未新增 Python 用例（本轮为纯模板、样式与展示层脚本改动），162 项与接手基线一致。

## 7. 真实 Chrome 验收

浏览器：Windows Chrome `158.0.8127.107`，`--headless=new` + DevTools 协议驱动，真实登录会话、真实 CSRF 与真实表单提交，非静态渲染。采集脚本 `docs/ui-05/capture.mjs` 可重复执行：

```
A01_PHASE=before A01_PASSWORD=... node docs/ui-05/capture.mjs   # 改造前基线
A01_PHASE=after  A01_PASSWORD=... node docs/ui-05/capture.mjs   # 改造后全流程
```

结果：改造前 **33 项断言 / 14 张截图**；改造后 **79 项断言、失败 0 / 31 张截图**。

### 7.1 三视口

| 视口 | 自主实训 A01 | 班级任务 A01 | 页面级横向溢出 | 表格容器 |
| --- | --- | --- | --- | --- |
| 1920×1080 | [截图](shots/after-a01-practice-1920x1080.png) · [改造前](shots/before-a01-practice-1920x1080.png) | [截图](shots/after-a01-class-task-1920x1080.png) · [改造前](shots/before-a01-class-task-1920x1080.png) | 0 | 无表格 |
| 1366×768 | [截图](shots/after-a01-practice-1366x768.png) | [截图](shots/after-a01-class-task-1366x768.png) | 0 | 无表格 |
| 390×844 | [截图](shots/after-a01-practice-390x844.png) | [截图](shots/after-a01-class-task-390x844.png) | 0 | 无表格 |

- 1920：侧栏 224px，凭证资料与录入字段左右并排（958 / 704）。
- 1366：字段列保持 704，资料列收窄至 404，不出现横向滚动。
- 390：侧栏折叠为顶栏（品牌 + 账户一行、主导航与「本页」换行），汇总条改单列（标签左、数值右），分录区单列（原始凭证在上、字段在下），提交条两个按钮等宽整行。
- 六个页面 × 三视口均无页面级横向溢出、单一 `h1`、无脚本异常。
- 贴底操作条（`position: sticky`）在 390×844 实测不遮挡：页面高 1532，滚到底（`scrollY 688`）时操作条位于 708–782，最后一笔的金额输入框 654–686 完整位于操作条之上，脚注 792–828 位于其下；中途滚动时压住的内容可继续滚动看到。测量明细见 [`sticky-bar-390.json`](sticky-bar-390.json)。

### 7.2 功能场景

| 场景 | 实际结果 | 证据 |
| --- | --- | --- |
| 自主实训录入 | `/practice/1/edit/` 三笔业务卡片、侧栏三锚点、汇总条 10000.00 / 10000.00 / 3 笔 | [1920](shots/after-a01-practice-1920x1080.png) |
| 班级任务录入 | `/tasks/1/vouchers/` 同一套组件，工具栏显示「待提交 · 会计实训一班 · demo_student01」，无自动保存提示条 | [1920](shots/after-a01-class-task-1920x1080.png) |
| 填写与实时差额 | 三笔填满后每笔显示「借贷平衡 600.00 / 2000.00 / 500.00」，页内合计 3100.00 / 3100.00 / 0.00 | [已填写](shots/after-a01-practice-filled-1920x1080.png) |
| 借贷不平校验 | 借方 600、贷方 500：卡片徽章转「差额 100.00」，提交被服务端拒绝并回显「借贷金额不平，请核对两方金额。」 | [错误态](shots/after-a01-practice-unbalanced-1920x1080.png) |
| 空表单必填 | 提交空表单：15 条「这个字段是必填项。」，15 个字段全部 `aria-invalid="true"` | [必填态](shots/after-a01-practice-errors-1920x1080.png) · [改造前](shots/before-a01-practice-errors-1920x1080.png) |
| 自动保存 | 输入后 1.5s 防抖保存，状态 `dirty → saving → saved`，`revision` 0 → 2 | [已保存](shots/after-a01-practice-saved-1920x1080.png) |
| 刷新恢复 | 重新打开 `/practice/1/edit/`，摘要与金额从服务器恢复，差额与合计重新计算 | [恢复](shots/after-a01-practice-reload-1920x1080.png) |
| 保存失败与重试 | 拦截 `*autosave*` 后输入：状态转 `failed`、文案「保存失败。请检查网络或登录状态后重试。」、输入保留、「重试保存」出现；解除拦截点重试后回到 `saved` | [失败态](shots/after-a01-practice-save-failed-1920x1080.png) |
| 双标签页冲突 | 标签甲保存成功（revision 1），标签乙收到 409 与「另一份草稿已保存到服务器…」，本标签页输入保留、revision 仍为 0 | [冲突](shots/after-a01-conflict-second-tab-1920x1080.png) |
| 冲突处理 | 点「加载服务器草稿」进入 `recovery`：差异列表两条（`A01-02 凭证摘要: 本机「空」，服务器「标签甲 …」`、`A01-03 …`），表单锁定；点「保留服务器草稿」后本机值清空、表单解锁、回到 `saved` | [恢复视图](shots/after-a01-conflict-recovery-1920x1080.png) · [已保留](shots/after-a01-conflict-restored-1920x1080.png) |
| 提交评分 | 三笔正确 → `/practice/1/result/` 100 / 100，评分项 4、参考分录 3 | [结果](shots/after-a01-result-1920x1080.png) |
| 错题跳转 | 第三笔写 400.00 → 83 / 100，结果页出现错题入口；错题记录 1 行「3 项扣分」，进入 `/practice/mistakes/2/` 3 行扣分与 3 条原因 | [部分得分](shots/after-a01-result-partial-1920x1080.png) · [错题列表](shots/after-a01-mistakes-1920x1080.png) · [错题详情](shots/after-a01-mistake-detail-1920x1080.png) |
| 开始练习 | `demo_student03` 从案例目录 POST 开始 → `/practice/7/edit/`，三张空卡片、合计 0.00、无待保存修改 | [新开始](shots/after-a01-started-1920x1080.png) |
| 班级任务保存 | 填第一笔后点「保存草稿」：回显「草稿已保存。」，摘要保留，`draft_version` 0 → 1 | [已保存](shots/after-a01-class-task-saved-1920x1080.png) · [已填写](shots/after-a01-class-task-filled-1920x1080.png) |
| B01 回归 | `/tasks/7/`、`/tasks/7/payment/` 正常打开，无溢出、无脚本异常 | [制单](shots/after-b01-task-1920x1080.png) · [出纳](shots/after-b01-payment-1920x1080.png) |

### 7.3 自动保存状态覆盖

`#draft-status` 的 `data-state` 与文案全部沿用 `autosave.js` 原值，本轮只改外观（圆点指示 + 语义色）：

| 状态 | 本轮证据 |
| --- | --- |
| `saved` 已保存 | 有（自动保存、重试成功） |
| `dirty` 有未保存的修改 | 有（输入瞬间） |
| `saving` 正在保存草稿… | 有（保存请求进行中） |
| `failed` 保存失败 | 有（拦截网络） |
| `invalid` 保存失败，请检查金额格式 | 有（借贷不平提交时服务端返回字段错误） |
| `conflict` 另一份草稿已保存到服务器 | 有（双标签页） |
| `recovery` 页面显示服务器草稿 | 有（加载服务器草稿） |
| `completed` 这份实训已完成 | 未在浏览器单独构造（需要「提交期间另一个标签页仍持有旧页面」），由 `practice/tests.py::test_repeat_submission_and_late_autosave_preserve_formal_result` 覆盖 409 `completed` 分支 |

### 7.4 回归：逐像素比对

`student_navigation.html` 被学生侧六个页面复用，因此改造前后在同一隔离库、同一视口各截一次并逐像素比对：

| 页面 | 视口 | 差异像素 |
| --- | --- | --- |
| 学生学习工作台 | 1920×1080 | 0 |
| 自主实训首页 | 1920×1080 | 0 |
| 自主实训首页 | 390×844 | 0 |
| 实训案例目录 | 1920×1080 | 0 |
| 实训案例目录 | 390×844 | 0 |
| 历史成绩 | 1920×1080 | 0 |
| 错题记录 | 1920×1080 | 0 |

## 8. 遗留与未验证

1. **`completed` 状态未单独截图**：提交后本页已跳转，`completed` 只在「提交期间另一个标签页仍持有旧页面并继续输入」时出现，本轮只由既有自动化用例覆盖，未在浏览器单独构造。
2. **班级任务期初余额为模板常量**：视图未提供 `opening_balances`，按约定不改 Python，常量与 `case_a01.OPENING` 一致；若后续业务线补上下文，可直接替换为变量。
3. **`submission.html`（班级任务账簿与报表）未改造**：属结果查看页，本轮范围限于录入工作台；成绩详情页的报表块由 UI-04 已改造。
4. **未验证**：Firefox / Safari、非 SQLite 数据库、真实触屏设备；390px 为桌面 Chrome 视口仿真。
5. **既有观察项（未在本轮处理）**：390px 下账户区用户名 `demo_student01` 折成两行（`.wb-account-name` 上限 90px，UI-02 既有样式）；班级任务页顶部的 `.messages` 仍是公共绿色提示条（`styles.css` 分层样式，未纳入本轮范围）。

## 9. 项目管理与交付

- **工单**：#26「后续 UI 改造任务」下新建 UI-05 专项工单并关联 #26（UI-03、UI-04 的先例是直接登记在 #26，本轮按任务书要求建专项单）。
- **Wiki**：`Development-Log.md` 追加 UI-05 条目；`Test-Acceptance.md` 追加本轮断言与截图计数。
- **提交**：`style(accounting): redesign A01 voucher workspace`，仅本地提交，**未推送**、未合并 `master`、未改动业务工作树与正式库。
- **证据保护**：`docs/ui-01`、`docs/ui-02` 保持未跟踪原状；`docs/ui-03`、`docs/ui-04`、`docs/ui-04-r1`、`docs/v0.3.0-round3-*` 未修改、未删除。
- **合成数据**：`demo_student01` 账套 #1 已提交 100 分；`demo_student02` 账套 #2 已提交 83 分（含错题）；`demo_student03` 新建草稿 #8（空）；`demo_teacher` 未使用；班级任务 #1 留有一份 `draft_version=1` 的草稿。全部位于 `v030-dev-env/ui` 隔离库。
