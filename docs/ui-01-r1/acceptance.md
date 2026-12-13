# 3B-3-UI-01-R1 · 报表页面视觉优化验收报告

2026-12-13 · 基于已验收提交 `21498ab` · 等待人工确认

| 项目 | 值 |
| --- | --- |
| 仓库 | `E:/software/kuaiji/v030-reports-ui` |
| 分支 | `feature/v0.3.0-reports-ui` |
| 开工前 HEAD | `d6258856546dbb35b941870e72e1d6207580974b`（父提交 `c7ddc3598571039e3b1853af8a92f9f62622025e`） |
| 正式实现基线 | `21498ab3ac368779b60a567fd0053f55f871d34b` |
| 修改对象 | `21498ab` 已提交实现（`teaching/templates/teaching/reports_ui/`） |
| 浏览器 | Chrome 158.0.8127.108（headless，CDP 驱动） |

## 一、工作区保护核对

开工前已核对，结果如下：

| 项 | 实测 |
| --- | --- |
| 分支 | `feature/v0.3.0-reports-ui` |
| HEAD | `d6258856546dbb35b941870e72e1d6207580974b` |
| 父提交 | `c7ddc3598571039e3b1853af8a92f9f62622025e` |
| 工作树 | 干净（`git status --porcelain` 无输出） |
| 待改文件归属 | 全部 `TRACKED`，属 `21498ab` |
| 文件归属冲突 | **无**（本轮改动文件与本会话另一套未跟踪实现无路径重叠） |

本轮**未删除、未覆盖、未移动、未合并**另一套未跟踪实现；`.review/` 目录完整保留（含另一套实现的评审库）。所有 git 操作均按文件精确暂存，未使用 `git add .`。

## 二、视觉优化（5 项）

### 2.1 降低行高，提高信息密度

原实现的问题不只是内边距：公共 `styles.css` 给 `button` 设了 `min-height: 2.6rem`（41.6px），金额单元格里的追溯按钮被强制撑高，导致每个金额行实际 51px，单纯调 padding 无效。

| 指标 | 优化前 | 优化后 |
| --- | --- | --- |
| 普通行高 | 51px | **30px** |
| 合计行高 | 51px | **30px** |
| 总计行高 | 52px | **30px** |
| 1920×1080 可见项目行 | 约 8 行 | **约 20 行** |
| 1366×768 可见项目行 | 约 6 行 | **约 9 行** |

单元格 padding 由 `6px 10px` 收到 `4px 10px`，行高 `18px` → `17px`；金额按钮显式设 `line-height: 17px; min-height: 0`，与单元格对齐。

**层级重建**：降行高后仅靠字重不足以区分合计/总计，因此给合计行加浅底 `#f4f6fa`、总计行加深底 `#e9edf6` 并保留上下描边，**用底色而非行高建立层次**，信息密度与可读性兼顾。

### 2.2 1366 宽度账套信息布局

原为 `auto-fit, minmax(12rem, 1fr)`，1366 下只能排 4 列，第 5、6 项（数据版本、生成时间）挤到第二行，右侧留下半行空白。

改为按宽度分档：宽屏 6 列一行、≤1500px 收为 3 列两行且等宽；同时把会计期间移到标题行右侧（`.rp-summary-period`），减少一项占位。

| 指标 | 优化前 | 优化后 |
| --- | --- | --- |
| 账套信息行数 | 2 行（上一行 4 项 + 下一行 2 项） | **2 行，每行 3 项等宽** |
| 末行空白 | 有（约 1/3 行空白） | **无** |

### 2.3 390 宽度信息区（紧凑双列 + 可折叠）

原为单列堆叠，6 项占满整屏，报表主体完全不可见。

改为 `details/summary` 折叠外壳 + 双列栅格，**窄屏默认折叠**（`matchMedia('(min-width: 721px)')` 决定初始态），标题行保留公司名、状态徽标、会计期间与“账套信息 ▾”提示。

| 指标 | 优化前 | 优化后 |
| --- | --- | --- |
| 信息区布局 | 单列 6 行 | **双列 3 行（展开时）** |
| 默认状态 | 展开（占满首屏） | **折叠（约 2 行）** |
| 报表主体是否在首屏 | 否 | **是，且可见 6 行数据** |

选用 `details/summary` 而非脚本折叠，是为了在不加 JS 的前提下也能键盘操作与无障碍朗读；宽屏用 `pointer-events: none` 强制常开，避免出现无意义的折叠三角。

### 2.4 追溯抽屉表格宽度

原抽屉 460px，凭证表格 5 列（凭证号/日期/行/借方/贷方）中**借方、贷方被挤出可视区**，抽屉内还出现横向滚动条。

| 项 | 优化前 | 优化后 |
| --- | --- | --- |
| 抽屉宽度 | `min(460px, 100vw)` | `min(600px, 100vw)` |
| 表格布局 | 自动布局 | `table-layout: fixed` + 显式列宽 |
| 五列可见性 | 借/贷被裁切 | **五列全部可见**（1366 下实测贷方列完整在框内） |
| 窄屏处理 | 内容溢出 | 外层 `.rp-voucher-wrap` 横向滚动 + `tabindex=0` 键盘可滚动 |

### 2.5 空态与阻断文案

去掉面向开发者的技术术语，改为使用者语言并给出下一步。

| 位置 | 优化前 | 优化后 |
| --- | --- | --- |
| 空态标题 | 本期暂无可展示金额 | **本期暂无金额** |
| 空态说明 | “接口返回的 null 表示无从取数，页面显示"—"，不转换为 0。” | **“显示为"—"的项目，表示该项暂时取不到数，不代表金额为零。”** |
| 空态引导 | 无 | **“先补登期初余额或记账凭证，再点右上角"刷新"即可看到报表。”** |
| 阻断标题 | 本次结果不可评定 | **本次暂不出数** |
| 阻断说明 | “存在阻断项，本次不展示金额；所有金额显示"—"，不按 0 处理。” | **“这张报表还有需要处理的问题，处理前不显示金额，以免给出不准确的数。”** |
| 表头图例 | 单位：元 · 不可取数显示"—"，不按 0 处理 | **单位：元 · 暂取不到数的项目显示"—"** |

已确认空态与阻断区域文案中**不再出现 `null`、`JSON`、`接口返回`、“不按 0 处理”**。

### 2.6 保留项确认

| 保留要求 | 实测 |
| --- | --- |
| 工作台风格 | 未改 `base.html`、`dashboard.css`、`workspace.css` |
| 表格吸顶 | `thead th { position: sticky }` 保留，实测 `position=sticky` |
| 键盘操作 | 抽屉 Esc 关闭并归还焦点、Tab 不逃逸、凭证表可用方向键横向滚动 |
| 负数样式 | `-80,000.00` 仍带 `is-negative` 与醒目红色 |
| 金额右对齐 | 实测金额单元格 `text-align: right` |

## 三、契约遗留登记（本轮不实现正式后端）

以下为正式联调时必须处理的事项，本轮仅登记：

| 编号 | 事项 | 说明与风险 |
| --- | --- | --- |
| L-01 | 正式页面路由统一为 `balance-sheet` 与 `income-statement` | 当前隔离实现内部走 `report_kind`；正式接入时应统一为 `interface-draft-V1.2` §6.1 的两个路径，避免出现第三种命名 |
| L-02 | 模拟凭证引用不等同真实账套追溯证据 | 当前 `rule.vouchers` 来自冻结模拟契约，仅用于界面验收；不得作为会计追溯依据，正式环境必须替换为真实凭证引用 |
| L-03 | 正式追溯使用实际计算贡献记录 | 正式后端应返回“该金额由哪些科目、哪些凭证行、以何符号贡献”的计算记录；当前合计项只给子项引用，不含逐笔贡献 |
| L-04 | 明确 200 张凭证截断提示与实际贡献总额 | 现有 `truncated` + `total_vouchers` 已具备字段；正式联调需确认“展示前 200 条、总数另给、贡献总额不被截断影响”的口径，且提示文案需同时说明总额 |
| L-05 | 模拟案例使用独立标识，避免与 K1 账例二混淆 | 当前 `case_02`（年度列可用）与 K1 参考账例二**编号相同但含义不同**，易误读。正式环境应为 K0 模拟案例使用独立前缀（如 `UI-CASE-02`） |
| L-06 | 正式空账套状态与真实零余额账套必须严格区分 | 当前空态由“全部 `null`”推断，无法区分“账套未建账/无凭证”与“有凭证但金额确实为零”。正式后端需提供明确状态字段，前端不得以空态代替零金额 |

## 四、验收结果

### 4.1 13 项前端专项测试

`teaching/templates/teaching/reports_ui/reports.test.mjs` —— **13/13 通过**，与修改前一致，未被本轮改动破坏。

```
PASS null is rendered as a dash, never as zero
PASS amounts keep two decimals and group thousands
PASS negative amounts keep the minus sign
PASS malformed amounts fall back to the dash
PASS column reasons are explained, unknown reasons stay generic
PASS severity maps to block / degrade / info levels
PASS checks are grouped in block, degrade, warn, info order
PASS only block_report blocks a whole report
PASS blocked items are collected from block_item checks
PASS target text names columns, accounts and reports
PASS an all-null report is treated as empty
PASS a new round invalidates earlier tickets but shares one generation
PASS closing the gate invalidates in-flight tickets

13/13 passed
```

### 4.2 本轮交互专项验证

`r1-verify.mjs`（CDP 驱动真实 Chrome）—— **30/30 通过**，覆盖：

- 行高（≤30px）、合计/总计加粗与行高一致性、金额右对齐、表头吸顶、负数样式；
- 1366 账套信息规则多列无半行空白、可见行数 ≥8；
- 390 默认折叠、双列、折叠/展开位移、报表区域纵向滚动、键盘滚动；
- 390/1366 抽屉打开、五列齐全、贷方列可见、键盘横向滚动、Esc 关闭、焦点归还；
- 空态与阻断文案无技术术语且给出下一步。

### 4.3 截图清单

`docs/ui-01-r1/` 下按 `before-` / `final-` 前缀成对保存，便于逐项比对：

| 截图 | 视口 | 内容 |
| --- | --- | --- |
| `before/final-1920-balance-sheet.png` | 1920×1080 | 资产负债表全页（行数与层级对比最明显） |
| `before/final-1920-income-statement.png` | 1920×1080 | 利润表全页 |
| `before/final-1920-trace-drawer.png` | 1920×1080 | 追溯抽屉（五列裁切问题修正） |
| `before/final-1366-balance-sheet.png` | 1366×768 | 账套信息布局修正 |
| `before/final-1366-blocked.png` | 1366×768 | 阻断文案修正 |
| `before/final-1366-empty.png` | 1366×768 | 空态文案修正 |
| `before/final-390-balance-sheet.png` | 390×844 | 信息区折叠与首屏利用率 |
| `before/final-390-loss.png` | 390×844 | 亏损负数在窄屏的展示 |
| `before/final-390-trace-drawer.png` | 390×844 | 移动端抽屉 |

## 五、改动范围

```
teaching/templates/teaching/reports_ui/report.html       |  18 +--
teaching/templates/teaching/reports_ui/reports.css       | 125 ++++++++++++++---
teaching/templates/teaching/reports_ui/reports_page.js   |  27 ++++-
docs/ui-01-r1/                                           | 新增证据
```

三个专用文件，均为 `21498ab` 已提交实现的一部分。

**未改动**：`teaching/base.html`、`dashboard.css`、`workspace.css`、`accounting_ui/*`、A01 报表、`teaching/reports_ui/` 后端模块、`platform_config/`（含正式路由）、任何迁移与数据库结构。

## 六、执行限制合规

| 限制 | 执行情况 |
| --- | --- |
| 仅修改已提交实现的专用模板、CSS、展示层 JS | 是，3 个文件 |
| 不修改公共底座 | 是，`styles.css`/`dashboard.css`/`workspace.css`/`base.html` 零改动 |
| 不修改旧 A01 报表 | 是，未触及 |
| 不修改正式路由 | 是，`platform_config/urls.py` 与 `urls_reports_ui.py` 零改动 |
| 不修改数据库结构 | 是，无迁移；评审用 SQLite 位于 `.review/`，未纳入版本控制 |
| 不接入正式后端 | 是，仍使用冻结模拟契约 |
| 不开发评分或导出 | 是，未涉及 |
| 不提交其他未跟踪文件 | 是，`git add .` 未使用；另一套实现与 `.review/` 均未暂存 |
| 不推送、不合并 master | 是，仅本地提交 |

## 七、遗留问题

1. **诊断条目仍显示后端原始 message**：诊断面板展示的 `check.message` 由后端给出，其中含“K0 利润表无对应项目”等术语。前端不擅自改写后端文案（会掩盖真实原因），建议正式联调时把面向学生的友好文案放在 `message`，技术细节另设字段。
2. **移动端凭证表在数据较多时需横向滚动**：390 下五列总宽超出屏宽，已提供横向滚动容器与键盘支持，但未做窄屏列折叠或横向卡片式改造——这属于更大的交互变更，超出本轮“小范围优化”范围。
3. **折叠状态不跨页面保持**：账套信息展开/折叠按视口决定初始值，刷新或切换报表后回到默认，未做本地持久化（遵循“不实现客户端缓存”的既有约束）。
4. **`case_02` 与 K1 账例二编号重叠**（见 L-05）：本轮按任务要求仅登记，未改动模拟数据标识。
