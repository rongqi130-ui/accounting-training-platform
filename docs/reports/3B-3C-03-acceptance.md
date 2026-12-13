# 3B-3C-03 利润表计算贡献与追溯底座开发验收报告

日期 2026-12-13。开发分支为 `feature/v0.3.0-reports-income`。开工时 HEAD 为 `e720f288c41ca9478bacdd43d91193f66ab6569f`，Tree 为 `134b5349c6b9297f7378445f057493839df6ff0f`，工作树干净。

## 基线核查

基线 `IncomeStatement` 已提供 14 行金额、列可用性、诊断、V12 结果和 `state_digest`。逐科目取数范围、公式子项和原始业务分录没有保存在结果中，无法仅凭已有字段按项目追溯。B5 现以同一份 `ReportState` 和同一次 `analyze_closing` 调用捕获证据。既有字段、合计结果、年度列判定和阻断语义沿用原实现。

## 接口契约

| 入口 | 契约 |
| --- | --- |
| `calculate_income_statement(state)` | 原利润表入口，额外附带只读 `IncomeStatement.contributions`。包含账套、期间、模板摘要、K0 映射、公式子项和 T4 凭证分录索引。该字段不参与原结果对象的相等性比较，整表阻断时为 `None`。 |
| `trace_income_statement(statement, item_id, column, state_digest=…)` | 从已计算利润表生成 `IncomeTrace`。先校验参数和摘要，再检查列与项目状态。列支持 `period`、`ytd`。结果记录请求列、取数来源列、账套期间、状态摘要、模板摘要和项目金额。 |
| `serialize_income_trace(trace)` | 生成 JSON 可序列化数据，金额复用账务层 `serialize_cents` 生成带符号的两位小数字符串。内部余额和贡献仍使用整数分。 |

- 明细项保留映射序号、根科目、direct/aggregate 范围、取数依据、方向和各科目借贷发生额。原始凭证按已验证快照顺序返回。凭证引用包含 ID、凭证号、日期，分录引用包含 ID、位置、科目与金额。凭证可包含多条贡献分录，凭证只计一次。
- 明细投影核对每科目引用的借贷发生额、分录唯一性、贡献合计与原项目金额。只记录 B3 分类为 T4 的原始凭证，结转、结转冲回和重做不进入收入、成本或费用贡献。
- 合计项记录 K0 公式标识和直属子项目的符号及带符号贡献。从子项继续追溯可得到明细分录。合计项自身没有凭证副本，避免展开时重复累计。
- 本期与本年累计分别校验。年度列可用时明确标记 `source_column=period`，复用公共年度判定所确认的同一范围。累计降级、其中项不可用或整表阻断时，追溯以错误码结束，结果不带金额或凭证。
- 明细保留完整项目金额、科目贡献及唯一凭证总数，最多投影 200 张凭证。超出时设置 `truncated=true`，省略的凭证不影响总额。
- 错误码为 `invalid_parameters`、`report_state_changed`、`report_column_unavailable`、`report_internal_inconsistency`。B9 后续可将这些纯服务错误映射至正式接口。

## 专项测试

Django 5.2.20、SQLite 3.37.2，文件型隔离数据库。13 项新追溯测试与 21 项原利润表专项回归全部通过，无跳过，退出码 0。系统检查无问题，`makemigrations --check --dry-run` 输出 `No changes detected`。

验证了营业收入、成本和管理费用的逐科目贡献，销售退回与费用冲销的方向，结转排除，营业利润、利润总额与净利润的子项引用，同一凭证多条分录的位置与唯一性，本期及累计独立选择，过期摘要、不可用项和阻断的金额屏蔽，以及第 201 张凭证的截断行为。真实凭证入口测试核对了凭证 ID、凭证号及分录位置。B1 完成取数后，利润表计算和追溯合计 **0 条数据库查询**。追溯期间禁用结转分析与映射入口，验证投影能单独使用已捕获的结果。

在独立开发仓库根目录运行以下 PowerShell。测试运行器负责创建和销毁隔离数据库。

```powershell
$runDir = Join-Path (Get-Location) ('.b5-trace-test-' + [guid]::NewGuid())
New-Item -ItemType Directory -Force "$runDir/uploads","$runDir/attachments" | Out-Null
$env:INT02D_STATE = $runDir
$env:PYTHONPATH = (Resolve-Path ../INT-02-evidence/D/harness).Path
& ../accounting-training-platform/.venv/Scripts/python.exe manage.py test `
  teaching.test_report_income_trace teaching.test_report_is `
  --settings=int02d_settings --noinput
```

本轮变更为 `teaching/reports/income_statement.py` 的贡献扩展、`teaching/reports/income_trace.py`、`teaching/test_report_income_trace.py` 和本报告。公共追溯封装、正式路由、资产负债表侧追溯和正式黄金账例验收留待后续工单。
