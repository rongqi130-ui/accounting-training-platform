# 3B-3C-02 动态利润表计算服务开发验收报告

日期 2026-12-13。开发仓库为 `v030-reports-income`，分支为 `feature/v0.3.0-reports-income`。开工时 HEAD 为 `9c0e185b0d95db6a70bdbb1804e082c2f9e3ef80`，Tree 为 `e76f49f9442f5c810cd2b0e921a1366e09c939df`，工作树干净。

## 服务契约

`teaching.reports.income_statement.calculate_income_statement(state: ReportState) -> IncomeStatement`。直接消费 B1 的单次快照、数据摘要和期间标志，调用一次 `analyze_closing`，使用公共 K0 模板及科目映射。单次计算不再查询数据库。

| 结果 | 约定 |
| --- | --- |
| `items` | 顺序和标识与 K0@1.2.0 模板一致，共 14 行，利润总额标识为 `IS_PROFIT_BEFORE_TAX`。行金额字段为 `period_cents`、`ytd_cents`，以整数分计算，`None` 表示不可用。 |
| `period_available`、`ytd_available`、`ytd_reason` | 本期可用时，只有公共标志允许且累计来源为 `period` 才复用本期数据。累计降级保留本期金额。整表阻断时两列均不可用，并保留 14 项完整结构。 |
| `diagnostics` | 保留 B3 的阻断码与凭证定位，新增 B5 必需的科目映射、其中项、累计列、V12 诊断，配置缺失归 `teacher`，快照及勾稽问题归 `system`。 |
| `v12` | 状态为 `passed`、`not_applicable` 或 `failed`，附原因。适用时返回 B3 提供的 T 和勾稽差额，差额符号为利润表净利润减账簿勾稽净额。 |
| `state_digest` | 原样透传 B1 摘要。 |

收入项目取贷减借，成本费用取借减贷。销售退回、费用冲销和业务类损益调整保留对侧发生额。三项合计由公共模板求值，利息费用其中项不参与合计。没有合格利息明细、无发生额、净额为负或明细范围不唯一时，仅利息费用一项置空。有实际发生额且净额为零时显示零。

## V12 与阻断

V12 以同一快照的直接余额计算 4103 与未结转损益的贷正净额变动。科目家族由公共模板范围确定，父级自有余额和后代各自计入一次。T 取自 B3，反向转账冲减 T，T 缺失时标记不可校验。期初需要显式完整、借贷平衡并与同一账簿口径对应；T3、金额阻断和影响金额的映射问题在勾稽前处理。适用时出现不可解释差额，记 C12 并将利润表两列全部置空。

其他收益以及模板不支持科目的损益活动不会经父子汇总进入其他项目。对影响可靠性的未映射损益，按借贷总发生识别，即便期末已结平或发生净额为零，仍保留阻断及科目定位。合法亏损按负数输出。

## 配置与数据边界

- `ReportState` 提供 4103 期初金额及科目层级，但缺少证明非零 4103 期初来源的证据。4103 任一直接期初非零时，V12 返回 `current_profit_opening_origin_unverified`，可信的利润表金额仍可用。后续若要求对此类账套启用 V12，需由公共底座工单提供可验证的期初来源证据。
- 当前 `template.py` 的 `parse_template` 冻结了 K0@1.2.0 的坏账准备和存货跌价准备开关。默认资产减值损失行显示零；记录了会影响净额的停用项目活动时阻断。启用口径的损失为负、转回为正，已用内存合成模板验证。后续若需生产启用，应由公共模板工单增加经审批的启用配置与版本规则。
- B3 的正向与冲回判定由原语义层负责。两种解释若均归 T1，均从利润表发生额排除。无法可靠解释且由 B3 阻断的凭证不会产生利润表金额。

## 专项测试

Django 5.2.20、SQLite 3.37.2，文件型隔离测试数据库。利润表专项 **21/21 通过**，无跳过，退出码 0。Django 系统检查通过，`makemigrations --check --dry-run` 返回 `No changes detected`。真实动态凭证入口生成业务及结转凭证后，B1 取出快照，B5 阶段记录到 **0 条 SQL**。

专项覆盖 14 项、模板三条公式、结转前后金额不变、完整冲回后重做、部分及多次分批、正常冲减、合法亏损、减值符号、利息三种不可用情形和实际净零、V12 正反 T 与缺 T、不可校验和差额阻断、C03/C04/T3、年度列、全零和期初未结转损益。

工作区尚未找到 TRAE 固化的七套黄金账例文件。本轮只对照工单基准，用独立构造的合成账套验证以下断言，正式黄金账例验收仍待交付后执行。

| 工单基准 | 合成测试结果 |
| --- | --- |
| 账例一 | 净利润 67,500 元 |
| 账例三 | 净利润 103,500 元 |
| 账例五 | 净利润 −80,000 元 |
| 账例六 | 净利润 67,000 元 |
| 账例七 | 利润表阻断 |
| 账例八 | 本期 20,000 元，本年累计不可用 |

在独立开发仓库根目录运行以下 PowerShell。测试运行器使用独立路径创建和销毁测试库。

```powershell
$runDir = Join-Path (Get-Location) ('.b5-test-' + [guid]::NewGuid())
New-Item -ItemType Directory -Force "$runDir/uploads","$runDir/attachments" | Out-Null
$env:INT02D_STATE = $runDir
$env:PYTHONPATH = (Resolve-Path ../INT-02-evidence/D/harness).Path
& ../accounting-training-platform/.venv/Scripts/python.exe manage.py test `
  teaching.test_report_is --settings=int02d_settings --noinput
```

本次提交包含 `teaching/reports/income_statement.py`、`teaching/test_report_is.py` 和本报告。未修改公共底座、结转语义层或数据库结构，未操作正式数据库。资产负债表、公共追溯、前端、评分、正式路由及 820 项全量重跑留待各自工单。
