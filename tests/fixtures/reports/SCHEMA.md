# K0 黄金测试账例数据结构说明（k0.report-case/1.0）

本目录存放 3B-3T-01 固化的报表账例：七套正式黄金账例（`golden/`）与十二套补充合成账例（`synthetic/`）。

预期金额全部由规范与逐笔凭证独立复算得到，未调用任何被测试的报表服务。
`tools/recompute.py` 从账例输入重新推导一遍，再与文件中的 `expected` 逐项比对；
`tools/validate.py` 负责结构与完整性校验，并维护 `manifest.sha256`。

## 1. 文件命名与身份

| 项 | 规则 |
| --- | --- |
| 正式账例 | `golden/K0-G01.json`、`K0-G03`、`K0-G04`、`K0-G05`、`K0-G06`、`K0-G07`、`K0-G08` |
| 合成账例 | `synthetic/K0-S01.json` … `K0-S12.json` |
| 正式账例编号 | 与《K0教学简表业务规范 V1.1》第九章账例编号一致，不重排、不合并 |
| 账例二 | K1 参考，不纳入 K0，本目录不提供文件 |
| 合成账例 | 独立编号 `K0-Snn`，`kind = "synthetic"`，不得冒充原始业务规范账例 |

## 2. 顶层字段

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `schema` | str | 固定 `k0.report-case/1.0` |
| `case_id` | str | 账例编号 |
| `title` | str | 账例名称 |
| `kind` | str | `official_golden`（正式）/ `synthetic`（合成） |
| `k0_scope_note` | str | 该账例在 K0 首版范围内的定位或不适用说明 |
| `source` | obj | `document`、`errata`、`rule_refs`：业务规范与勘误出处、命中的规则编号 |
| `company` | obj | 企业与账套信息（`name`、`book`：`id`/`name`/`period`） |
| `currency` / `amount_unit` | str | 固定 `CNY` / `cent`（金额一律整数分） |
| `accounts` | list | 完整科目树 |
| `opening` | list | 账套期初余额（本期上一时点，非年初） |
| `year_opening` | list \| null | 年初（1 月 1 日）余额；`null` 表示案例未提供独立年初数据 |
| `case_businesses` | list | 案例声明的业务清单（`id`/`date`/`status`/`memo`），用于累计完整性判定 |
| `vouchers` | list | 逐笔凭证及分录 |
| `expected` | obj | 预期结果（总账、试算、两表、可用性、诊断、V12） |
| `variants` | list | 同一账例的变体（如排除结转凭证后的结果），可省略 |
| `discrepancies` | list | 原始规范之间的差异登记，可省略 |

## 3. 科目

```json
{"code": "1002", "name": "银行存款", "kind": "asset", "normal_side": "debit", "parent": null, "postable": true}
```

- `kind` ∈ `asset` / `liability` / `equity` / `cost` / `income` / `expense`，与动态账套科目类型一致。
- `normal_side` ∈ `debit` / `credit`。
- `parent` 为上级科目编码或 `null`；父级可以有自有余额（父级余额经 `aggregate` 计入一次，不阻断）。
- `postable` 表示该科目可否直接记账；父级科目同样允许保留自有余额。

## 4. 期初与凭证

期初行：`{"code": "1002", "debit_cents": 40000000, "credit_cents": 0}`，借贷分别存放，不冲抵。

凭证：

```json
{
  "number": "记-001",
  "date": "2026-01-02",
  "memo": "收到投资款（业务）",
  "type": "business",
  "lines": [
    {"position": 1, "account_code": "1002", "debit_cents": 50000000, "credit_cents": 0},
    {"position": 2, "account_code": "4001", "debit_cents": 0, "credit_cents": 50000000}
  ]
}
```

- `type`：`business`（业务凭证，业务原文标注“业务”）/ `closing`（结转凭证，业务原文标注“结转”）；
  该字段只作为账例来源标注，取数判定仍按技术设计 §8 的四分类（T1–T4）从凭证内容推导。
- 每张凭证借贷合计必须相等；`position` 在凭证内唯一且从 1 连续。
- 日期格式 `YYYY-MM-DD`，必须落在账套期间内（区间外凭证需在 `expected.checks` 中给出 C18）。

## 5. 预期结果

### 5.1 试算与总账

```json
"trial_balance": {
  "opening_debit_cents": 0, "opening_credit_cents": 0,
  "period_debit_cents": 194300000, "period_credit_cents": 194300000,
  "closing_debit_cents": 84600000, "closing_credit_cents": 84600000
},
"ledger": [{"code": "1002", "opening_net_cents": 0, "period_debit_cents": 83900000,
            "period_credit_cents": 14300000, "closing_net_cents": 69600000}]
```

`*_net_cents` 一律为“借 − 贷”：正数为借方净额，负数为贷方净额。

### 5.2 两表

```json
"balance_sheet": {
  "status": "ok",
  "amounts": {
    "closing": {"BS_CASH": "696000.00", "BS_TOTAL_ASSETS": "846000.00"},
    "year_opening": null
  },
  "zero_default": true
}
```

- 金额为两位小数字符串；`null` 表示不可用（列降级或整表阻断），**不得写成 `"0.00"`**。
- `zero_default = true` 表示：未列出的金额项预期为 `"0.00"`（真实零，非缺失）。
- 唯一例外是其中项 `IS_INTEREST_EXPENSE`：未列出即视为 `null`（无利息费用明细），不得按 0.00 补齐。
- 合计/总计项只需列出一次，验证工具按 `F-BS-01`–`F-BS-08`、`F-IS-01`–`F-IS-03` 复算覆盖。
- `status`：`ok` / `blocked`（整表阻断时 `amounts` 下各列为 `null`）。
- 利润表列键为 `period` / `ytd`，资产负债表列键为 `closing` / `year_opening`。

### 5.3 年度列可用性

```json
"availability": {
  "year_opening": {"available": false, "reason": "period_not_start_from_january"},
  "ytd": {"available": false, "reason": "period_not_start_from_january"}
}
```

`reason` ∈ `cross_year_period_unsupported` / `period_not_start_from_january` / `opening_incomplete` / `annual_activity_incomplete`。
年初与累计分别判断，互不替代。`annual_activity_incomplete` 为现有 `period_rules.annual_column_flags`
的实际取值，接口草案 §4.2 的原因码表尚未收录，已登记为差异。

### 5.4 诊断与阻断

```json
"checks": [{"code": "C19b", "owner": "system", "severity": "degrade_column",
            "message": "账套起日非 1 月 1 日，年初余额与本年累计不可用。",
            "target": {"columns": ["year_opening", "ytd"]}}]
```

- `severity` ∈ `block_report` / `block_item` / `degrade_column` / `warn` / `info` / `ungradeable`。
- `owner` ∈ `student` / `teacher` / `system`。
- 阻断范围写进 `expected.blocking`：`{"balance_sheet": false, "income_statement": true, "scope": "其他收益 6117 未映射"}`。

### 5.5 V12 勾稽

```json
"v12": {"applicable": true, "net_profit_cents": 6750000, "diff_cents": 0}
```

按勘误 §七 计算：`净利润(V12) = (4103 期末净额 − 期初净额 + T) + (Σ损益类期末净额 − 期初净额)`，
净额取“贷 − 借”，`T` 只统计 T2 凭证的“借 4103、贷 4104”减反向。

### 5.6 变体

```json
"variants": [{
  "id": "K0-G01-V2",
  "description": "排除结转凭证（首月尚未结转）",
  "voucher_selection": {"exclude_types": ["closing"]},
  "expected_overrides": {"bs_undistributed_profit_cents": 6750000,
                         "income_statement_period": {"IS_NET_PROFIT": "67500.00"}}
}]
```

## 6. 复算口径（工具与人工共同遵守）

1. 金额只用整数分与 `Decimal`，禁止浮点。
2. 结转四分类：T1 含 4103 与损益、无 4104、无其他非损益科目；T2 含 4103 与 4104、无损益、无其他科目；
   T3 含 4103 但既非 T1 也非 T2；T4 不含 4103。利润表只取 T4。
3. 未分配利润 = −( Σsigned(4103) + Σsigned(4104) + Σsigned(损益类) )，`signed` 为借 − 贷。
4. 资产负债表明细：父级取自身及全部后代（`aggregate`）；重分类六条；累计折旧/摊销取净额。
5. 明细映射与技术设计 §9.2 一致；`6117 其他收益` 不在利润表映射内，触发 C03 映射缺口。
6. 年初可用 = 同年 + 起日 1 月 1 日 + 期初完整；累计可用 = 同年 + 起日 1 月 1 日 + 期初完整 + 1 月至本期业务无缺漏。

## 7. 工具

```powershell
$py = "E:/software/kuaiji/accounting-training-platform/.venv/Scripts/python.exe"
& $py tests/fixtures/reports/tools/recompute.py            # 独立算术复核：从凭证重算并比对 expected
& $py tests/fixtures/reports/tools/recompute.py --case K0-G07
& $py tests/fixtures/reports/tools/validate.py             # 结构校验 + SHA-256 清单比对
& $py tests/fixtures/reports/tools/validate.py --write-manifest
```

`recompute.py` 自行实现 K0 模板 `k0_v1_2.json` 的明细映射、重分类、四分类与 V12，
不导入 `teaching.reports` 的任何模块；`validate.py` 只做结构与清单校验，两者都不访问数据库。
业务完整性判定口径：`case_businesses` 全部为 `ready`，且每个 `ready` 业务的日期都存在对应日期的凭证，
否则累计列按 `annual_activity_incomplete` 降级。
