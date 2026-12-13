
- 任务：3B-3B 动态资产负债表及追溯开发
- 仓库：`E:/software/kuaiji/v030-reports-tests`
- 分支：`feature/v0.3.0-reports-bs`
- 日期：2026-12-14
- 结论：B4 动态资产负债表（28 项、8 条模板公式、总账级重分类、备抵净额、未分配利润、勾稽检查、贡献记录）与按列追溯已实现；
  七套黄金账例 28 项逐项一致，十二套合成账例行为一致，账例八经真实动态账套模型与已校验凭证入口运行通过；
  计算与追溯阶段 SQL 查询数为 0。`manage.py test teaching.test_report_bs` 11 项通过。

## 一、开发基线

| 项 | 值 |
| --- | --- |
| 来源仓库 | `E:/software/kuaiji/v030-reports-tests`（独立对象存储） |
| 基线提交（黄金账例） | `893f3bd38651888a65b46e25242f324be138e6b5` |
| 基线提交父提交 | `b66fa9538c50adc0003adedd12cecea4f057e86d` |
| 公共底座祖先关系 | `git merge-base --is-ancestor b66fa95 HEAD` 退出码 0，成立 |
| 开发分支 | `feature/v0.3.0-reports-bs`（自 `893f3bd` 拉出） |
| 开工工作树 | `git status --porcelain` 为空 |
| 本轮提交 | 见 `git log -1 --format=%H`（本报告随该提交一同入库，无法自引用 SHA；父提交即上文 `893f3bd`） |

黄金账例原始提交 `893f3bd` 保留未改写，未覆盖其他开发线成果，未连接正式数据库。

## 二、变更文件清单

| 路径 | 行数 | 说明 |
| --- | --- | --- |
| `teaching/reports/balance_sheet.py` | 296 | B4 计算：映射取数、重分类、备抵、8 条模板公式、贡献记录、勾稽与诊断 |
| `teaching/reports/balance_trace.py` | 210 | 按列追溯：贡献证据、凭证引用、合计子项、200 张展示上限 |
| `teaching/test_report_bs.py` | 406 | 专项测试：19 套账例逐项、追溯、真实模型兼容、SQL 查询数 |
| `docs/reports/3B-3B-acceptance.md` | 本文件 | 本轮验收报告 |

本轮未修改 `state.py`、`mapping.py`、`template.py`、`period_rules.py`、`state_version.py`、模板 JSON、账例 JSON 与任何前端、路由、迁移、评分代码。

## 三、公共计算接口

```python
calculate_balance_sheet(state: ReportState) -> BalanceSheet
```

- 输入只消费一次 `ReportState` 快照（`accounts`、`opening`、`direct`、`aggregate`、`vouchers`、`flags`、`template`、`state_digest`），函数体内不访问数据库、不重新实现总账核算。
- 明细取数复用 `resolve_mapping(template, "balance_sheet", accounts, direct, required_accounts=...)`；父级与后代由 `mapping` 的 scope 决定，父级自有余额与后代余额各计入一次，`direct` 与 `aggregate` 交叉校验不通过时报 `C20 aggregate_closure_mismatch` 并阻断。
- `required_accounts` 取 `direct` 中 `closing_net` 或 `opening_net` 非零的科目，使"有余额但未映射"的科目触发 `C03/C03b` 阻断，而不是静默漏计。
- 合计项目只由 `template.calculations` 的 8 条公式产生，代码不手写合计。

返回结构：

| 类型 | 字段 |
| --- | --- |
| `BalanceSheet` | `state_digest`、`template_digest`、`items`、`blocked`、`diagnostics`、`closing`、`year_opening`、`amount(item_id, column="closing")` |
| `BalanceSheetItem` | `id`、`label`、`type`、`section`、`closing_cents`、`year_opening_cents` |
| `ColumnContributions` | `column`、`available`、`reason`、`amounts`、`contributions`、`formulas` |
| `AccountContribution` | `item`、`account`、`sign`、`mode`、`condition`、`reclass`、`contra`、`opening_net_cents`、`period_debit_cents`、`period_credit_cents`、`net_cents`、`amount_cents`、`excluded_cents` |
| `BalanceDiagnostic` | `code`、`owner`、`severity`、`message`、`reason`、`account_code`、`item_id` |

列可用性与诊断映射：

| 期间规则原因码 | 诊断编号 | 严重度 | 归属 |
| --- | --- | --- | --- |
| `cross_year_period_unsupported` | C19a | degrade_column | system |
| `period_not_start_from_january` | C19b | degrade_column | system |
| `opening_incomplete` | C19c | degrade_column（另加 C20 阻断） | teacher |
| `annual_activity_incomplete` | C19d | degrade_column | system |

资产负债表侧勾稽与检查：`C12`（资产总计 ≠ 负债和所有者权益总计，阻断）、`C20`（期初缺失/汇总闭合不一致，阻断）、`C14c`（未分配利润为负，合法亏损，info）、`C14`（负债合计为负，warn）。利润表侧诊断不由本模块产生，`state.diagnostics` 原样透传。

8 条合计公式（来自 `k0_v1_2.json`，均只引用子项目）：

| 公式 | 项目 | 子项数 |
| --- | --- | --- |
| F-BS-01 | BS_TOTAL_CURRENT_ASSETS | 7 |
| F-BS-02 | BS_TOTAL_NON_CURRENT_ASSETS | 2 |
| F-BS-03 | BS_TOTAL_ASSETS | 2 |
| F-BS-04 | BS_TOTAL_CURRENT_LIABILITIES | 6 |
| F-BS-05 | BS_TOTAL_NON_CURRENT_LIABILITIES | 1 |
| F-BS-06 | BS_TOTAL_LIABILITIES | 2 |
| F-BS-07 | BS_TOTAL_EQUITY | 4 |
| F-BS-08 | BS_TOTAL_LIABILITIES_AND_EQUITY | 2 |

重分类与净额：`RECLASS_SIDES = {"debit_balance": 1, "credit_balance": -1}`，条件不满足的科目以 `amount_cents=0`、`excluded_cents=sign*net` 记录在贡献行中，因此"贡献合计 = 项目金额"在所有账例上成立；固定资产与无形资产按原值减备抵后的净额列示，备抵科目在贡献行 `contra` 标记并取负向。未分配利润为 `−(4103 + 4104 + 未结转损益净额)` 的统一净额公式，与利润分配、本年利润只计一次。

## 四、追溯接口

```python
trace_balance_sheet(sheet: BalanceSheet, state: ReportState, item_id: str, *,
                    column: str = "closing", state_digest: str | None = None,
                    voucher_limit: int = MAX_TRACE_VOUCHERS) -> BalanceTrace
```

- 追溯只读取 `sheet` 中已记录的 `AccountContribution`、`formulas` 与 `state.vouchers`，不重新计算金额；函数体内 SQL 查询数为 0。
- 拒绝条件（`BalanceTraceError.code`）：`invalid_column`、`unknown_item`、`report_state_changed`（快照或请求 digest 不一致）、`invalid_parameters`、`report_blocked`、`column_unavailable`、`report_internal_inconsistency`。阻断项目的金额一律不返回。
- 支持期末与年初独立追溯：`column="closing"` 引用凭证分录；`column="year_opening"` 取 `opening` 映射，`vouchers` 为空、`voucher_count=0`，并附注说明不引用凭证。

返回结构：

| 类型 | 字段 |
| --- | --- |
| `BalanceTrace` | `item_id`、`label`、`type`、`section`、`column`、`state_digest`、`template_digest`、`amount_cents`、`accounts`、`terms`、`voucher_count`、`truncated`、`notes` |
| `AccountTrace` | `code`、`name`、`kind`、`mode`、`condition`、`sign`、`reclass`、`contra`、`opening_net_cents`、`period_debit_cents`、`period_credit_cents`、`net_cents`、`amount_cents`、`excluded_cents`、`vouchers`、`voucher_count`、`truncated` |
| `VoucherReference` | `voucher_id`、`number`、`date`、`memo`、`business_id`、`line_id`、`position`、`debit_cents`、`credit_cents`、`signed_cents` |
| `TermTrace` | `item_id`、`label`、`sign`、`amount_cents`（合计项目专用） |

200 张上限：`MAX_TRACE_VOUCHERS = 200`，按触及该项目的不同凭证计数（同一凭证多行只计一次），超限时 `truncated=True`、`voucher_count` 为真实总数，`notes` 写明"仅展示前 200 张不同凭证，金额按全部 N 张凭证计算"。金额始终由 `AmountContribution` 合计得出，与展示截断无关，用例 `test_voucher_display_is_capped_at_200_without_changing_the_amount`（250 张凭证、金额 25,000 分）验证。

## 五、七套黄金账例逐项结果

下表为期末列 28 项全量结果（单位：元），由 `teaching.test_report_bs.GoldenBalanceSheetTests` 对每套账例逐项断言，与 `tests/fixtures/reports` 的稀疏预期展开后的 28 项完全一致。

| 项目 | 一 K0-G01 | 三 K0-G03 | 四 K0-G04 | 五 K0-G05 | 六 K0-G06 | 七 K0-G07 | 八 K0-G08 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| BS_CASH | 696,000.00 | 446,000.00 | 236,000.00 | 120,000.00 | 55,000.00 | 80,000.00 | 60,000.00 |
| BS_NOTES_RECEIVABLE | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BS_ACCOUNTS_RECEIVABLE | 0.00 | 465,000.00 | 15,000.00 | 0.00 | 316,400.00 | 0.00 | 0.00 |
| BS_PREPAYMENTS | 0.00 | 0.00 | 4,000.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BS_OTHER_RECEIVABLES | 0.00 | 0.00 | 12,000.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BS_INVENTORY | 50,000.00 | 237,000.00 | 270,000.00 | 0.00 | 12,000.00 | 0.00 | 0.00 |
| BS_OTHER_CURRENT_ASSETS | 0.00 | 0.00 | 7,000.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BS_TOTAL_CURRENT_ASSETS | 746,000.00 | 1,148,000.00 | 544,000.00 | 120,000.00 | 383,400.00 | 80,000.00 | 60,000.00 |
| BS_FIXED_ASSETS | 100,000.00 | 430,000.00 | 380,000.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BS_INTANGIBLE_ASSETS | 0.00 | 0.00 | 50,000.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BS_TOTAL_NON_CURRENT_ASSETS | 100,000.00 | 430,000.00 | 430,000.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BS_TOTAL_ASSETS | 846,000.00 | 1,578,000.00 | 974,000.00 | 120,000.00 | 383,400.00 | 80,000.00 | 60,000.00 |
| BS_SHORT_TERM_LOANS | 0.00 | 100,000.00 | 80,000.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BS_ACCOUNTS_PAYABLE | 226,000.00 | 120,000.00 | 6,000.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BS_ADVANCES_FROM_CUSTOMERS | 0.00 | 0.00 | 20,000.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BS_EMPLOYEE_BENEFITS_PAYABLE | 30,000.00 | 100,000.00 | 18,000.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BS_TAXES_PAYABLE | 22,500.00 | 93,500.00 | 0.00 | 0.00 | 36,400.00 | 0.00 | 0.00 |
| BS_OTHER_PAYABLES | 0.00 | 1,000.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BS_TOTAL_CURRENT_LIABILITIES | 278,500.00 | 414,500.00 | 124,000.00 | 0.00 | 36,400.00 | 0.00 | 0.00 |
| BS_LONG_TERM_LOANS | 0.00 | 0.00 | 150,000.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BS_TOTAL_NON_CURRENT_LIABILITIES | 0.00 | 0.00 | 150,000.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BS_TOTAL_LIABILITIES | 278,500.00 | 414,500.00 | 274,000.00 | 0.00 | 36,400.00 | 0.00 | 0.00 |
| BS_PAID_IN_CAPITAL | 500,000.00 | 800,000.00 | 600,000.00 | 200,000.00 | 280,000.00 | 50,000.00 | 40,000.00 |
| BS_CAPITAL_RESERVE | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BS_SURPLUS_RESERVE | 0.00 | 50,000.00 | 40,000.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| BS_UNDISTRIBUTED_PROFIT | 67,500.00 | 313,500.00 | 60,000.00 | −80,000.00 | 67,000.00 | 30,000.00 | 20,000.00 |
| BS_TOTAL_EQUITY | 567,500.00 | 1,163,500.00 | 700,000.00 | 120,000.00 | 347,000.00 | 80,000.00 | 60,000.00 |
| BS_TOTAL_LIABILITIES_AND_EQUITY | 846,000.00 | 1,578,000.00 | 974,000.00 | 120,000.00 | 383,400.00 | 80,000.00 | 60,000.00 |

年初余额列：仅账例一 K0-G01 可用（1 月起账且期初完整），其 28 项逐项断言均为 `0.00`（新账套无期初余额）；其余六套 28 项逐项断言均为 `null`，原因码 `period_not_start_from_january`、诊断 `C19b`，不以期初或期末余额替代。

逐套摘要（与任务书第五节核对值一致）：

| 账例 | 资产总计 | 负债合计 | 所有者权益 | 负债和权益 | 未分配利润 | 年初列 | 阻断 | 诊断 |
| --- | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |
| 一 | 846,000.00 | 278,500.00 | 567,500.00 | 846,000.00 | 67,500.00 | 可用 | 无 | 无 |
| 三 | 1,578,000.00 | 414,500.00 | 1,163,500.00 | 1,578,000.00 | 313,500.00 | 降级 | 无 | C19b |
| 四 | 974,000.00 | 274,000.00 | 700,000.00 | 974,000.00 | 60,000.00 | 降级 | 无 | C19b |
| 五 | 120,000.00 | 0.00 | 120,000.00 | 120,000.00 | −80,000.00 | 降级 | 无 | C19b、C14c（info） |
| 六 | 383,400.00 | 36,400.00 | 347,000.00 | 383,400.00 | 67,000.00 | 降级 | 无 | C19b |
| 七 | 80,000.00 | 0.00 | 80,000.00 | 80,000.00 | 30,000.00 | 降级 | 无 | C19b |
| 八 | 60,000.00 | 0.00 | 60,000.00 | 60,000.00 | 20,000.00 | 降级 | 无 | C19b |

- 账例五的合法亏损 −80,000.00 元以负数列示，未阻断、未取绝对值，只产生 `C14c` info。
- 账例四体现总账级重分类：`BS_ACCOUNTS_RECEIVABLE` 取 2203 预付账款与 1122 应收账款借方余额，1122 贷方 20,000.00 元按 `debit_balance` 排除（`excluded_cents`），项目金额 15,000.00 元由 2203 贡献。
- 账例四固定资产 380,000.00 元 = 1601 原值 500,000.00 元 + 1602 累计折旧 −120,000.00 元；无形资产 50,000.00 元同口径。
- 账例七利润表因未支持科目 6117 阻断，资产负债表独立校验通过（资产 80,000.00 = 负债 0.00 + 权益 80,000.00），未受利润表阻断影响。
- 全部未阻断账例均满足"贡献合计 = 明细项目金额"与"公式合计 = 合计项目金额"两条不变量。

## 六、合成账例结果

| 编号 | 场景 | 期末资产 | 负债 | 所有者权益 | 未分配 | 年初列 | 阻断 | 诊断 |
| --- | --- | ---: | ---: | ---: | ---: | --- | --- | --- |
| K0-S01 | 1 月起账、年度数据完整 | 136,000.00 | 15,000.00 | 121,000.00 | 1,000.00 | 可用 | 无 | 无 |
| K0-S02 | 年初可用、累计不足 | 92,000.00 | 0.00 | 92,000.00 | 12,000.00 | 可用 | 无 | 无（利润表侧 C19d） |
| K0-S03 | 父级自有 + 子级余额 | 65,000.00 | 0.00 | 65,000.00 | 0.00 | 可用 | 无 | 无 |
| K0-S04 | 父子科目跨项目重复映射 | null | null | null | null | 降级 | 资产负债表 | C04、C19c、C20 |
| K0-S05 | 正常损益结转 | 124,100.00 | 13,100.00 | 111,000.00 | 16,000.00 | 降级 | 无 | C19b |
| K0-S06 | 冲回后重新结转 | 55,000.00 | 0.00 | 55,000.00 | 15,000.00 | 降级 | 无 | C19b |
| K0-S07 | 合法分批结转 | 70,000.00 | 0.00 | 70,000.00 | 40,000.00 | 降级 | 无 | C19b |
| K0-S08 | 部分结转 | 75,000.00 | 0.00 | 75,000.00 | 15,000.00 | 降级 | 无 | C19b |
| K0-S09 | 期初存在未结转损益 | 42,000.00 | 0.00 | 42,000.00 | 20,000.00 | 降级 | 无 | C19b |
| K0-S10 | 本年利润转入利润分配 | 100,000.00 | 0.00 | 100,000.00 | 100,000.00 | 降级 | 无 | C19b |
| K0-S11 | 真实零余额账套 | 0.00 | 0.00 | 0.00 | 0.00 | 可用 | 无 | 无 |
| K0-S12 | 数据缺失账套 | null | null | null | null | 降级 | 资产负债表 | C19c、C20 |

- K0-S03 验证父子计数：父级自有 10,000.00 + 子级 20,000.00/30,000.00 = 65,000.00 元资产，未重复计入。
- K0-S04 为 1221 跨项目重复映射，`C04 overlapping_scopes` 阻断，全部 28 项返回 null。
- K0-S12 期初缺失（`opening` 不含全部科目），`C19c` 降级 + `C20` 阻断，全部 28 项返回 null。
- K0-S10 未分配利润 100,000.00 元由 4103 与 4104 统一净额公式得出，未重复计入。

## 七、真实模型兼容验证

`RealLedgerBalanceSheetTests` 用真实动态账套模型运行账例八：

1. `test_accounting_books.source_case` 构造企业/账套案例内容（6 科目、期间 2026-07-01～07-31、期初 1002 10,000.00、1405 30,000.00、4001 40,000.00）。
2. `accounting_books.initialize_book(...)` 生成真实账套。
3. 4 张凭证经 `dynamic_vouchers.create_voucher(..., ready=True)` 已校验入口创建（`G08-001…G08-004`，借贷平衡、日期落在期间内、`business_id` 属声明业务、`document_ids` 合法），未绕过原凭证校验，未补造业务完整性证据。
4. `dynamic_ledgers.load_report_state` → `calculate_balance_sheet` → `trace_balance_sheet`。

结果：资产 60,000.00 = 负债 0.00 + 所有者权益 60,000.00，未分配利润 20,000.00 元，年初列 `null`（`period_not_start_from_january`），`BS_CASH` 追溯金额 60,000.00 元、`voucher_count=1`，追溯 `state_digest` 与计算一致；28 项逐项可追溯且无额外查询。

## 八、SQL 查询数

| 阶段 | SELECT 数 | 说明 |
| --- | ---: | --- |
| 读取（`load_report_state`） | 6 | `teaching_casecontent` 2 条（案例内容与修订）、`teaching_dynamicvoucherline` 1 条、其余 3 条（帐套、凭证、期初等） |
| 计算（`calculate_balance_sheet`） | 0 | 只消费快照 |
| 追溯（`trace_balance_sheet`，含 28 项逐项） | 0 | 只读取计算记录的贡献证据与快照凭证 |

## 九、契约裁决执行情况

| 裁决 | 实现 |
| --- | --- |
| 完整年度业务证据成立时累计等于本期 | 沿用 `period_rules` 的 `activity_complete` 判定；资产负债表侧不使用累计列，未另建规则 |
| 年初与累计独立判断 | 资产负债表只消费 `year_opening_available`，不因利润表累计列降级而改变 |
| 新增原因码 `annual_activity_incomplete` | 已在 `COLUMN_REASON_CODES` 映射为 **C19d**，仅累计列使用 |
| 年度业务证据不足诊断编号 C19d | 同上，资产负债表侧不产生，避免越界 |
| 业务完整性以实际业务 ID 关联为准 | 真实模型用例经 `create_voucher` 校验 `business_id` 归属，未用同日期凭证替代 |
| 稀疏预期须展开全部项目再比较 | `expanded()` 展开为 28 项后逐项断言，`zero_default=true` 与 `null` 区分 |
| 不修改原始黄金账例凭证 | 账例 JSON 未改动，`893f3bd` 保持原样 |

## 十、发现的问题与未完成事项

1. **期初不完整即阻断（显式裁决）**：`opening` 未覆盖全部科目或映射存在 issue 时，期末余额无法可靠推导，本轮按 `C19c`（teacher，degrade_column）+ `C20`（teacher，block_report）阻断资产负债表，全部 28 项返回 `null`。与 3B-3T-01 中 K0-S04/K0-S12 的预期一致，但比"仅年初列降级"更严格，需设计线确认是否接受。
2. **新增诊断原因 `aggregate_closure_mismatch`**：`direct` 与 `aggregate` 交叉校验不一致时报 `C20`（system）阻断。该 reason 不在 V1.2 诊断清单中，本轮作为"父级与后代恰好一次"的运行时证据使用，需登记。
3. **C19d 仅在利润表侧生效**：资产负债表没有累计列，C19d 不由本模块产生；本轮未实现利润表，故 `annual_activity_incomplete` 的可达性依赖利润表模块，本轮未新增对应用例。
4. **账例一 28 项年初列全为真实零**：新账套无期初余额，年初列可用但金额为 0，`C12` 勾稽仍成立；已在测试中逐项断言，非数据缺失。
5. **未实现（按任务限制）**：前端展示、利润表实现、评分、路由挂载、迁移、正式数据库操作、820 项全量测试、推送与合并 master 均未执行；技术设计文档本轮未修订。
6. **测试执行**：`manage.py test teaching.test_report_bs -v 1` → `Ran 11 tests`、`OK`；PowerShell 将 stderr 提示显示为 `NativeCommandError`，退出码为 0，不影响结论。
