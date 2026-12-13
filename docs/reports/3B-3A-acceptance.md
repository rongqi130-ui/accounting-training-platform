# 3B-3A 公共财务报表底座开发验收报告

日期 2026-12-13。开发分支为 `feature/v0.3.0-reports-core`。

开发基线为 `91e5ff8856b76ddc1b92895bc885f7dbf7843d6e`，基线 Tree 为 `33bfd109c621c5e73c8f9e429dcd2fb2b40da6cd`。普通本地克隆遇到 Windows Git 的 MSYS 子进程权限错误，改用从已验证分支读取并生成临时 bundle，再在目标目录克隆。克隆的 Git 元数据位于目标目录的 `.git`。对象存储无 alternates，对象文件的硬链接计数均为 1。已移除指向临时 bundle 的远端配置。

## 公共接口契约

| 任务 | 入口 | 契约 |
| --- | --- | --- |
| B1 | `teaching.dynamic_ledgers.load_report_state(actor, book_id)` | 返回 `ReportState`，包含账套 ID、起止日、科目树及可过账性、显式期初、direct、aggregate、已校验凭证、容量计数、年度列标志、读取诊断、模板和摘要。余额和凭证金额均使用整数分。匿名、无权和不存在统一抛 `Http404`；容量、快照、凭证和闭合失败沿用原服务异常。 |
| B2 | `teaching.reports.template.load_template()` | 返回只读 `K0@1.2.0` 模板。固定 28 个资产负债表项目、14 个利润表项目，分别配置 8 条和 3 条公式。校验失败抛 `ReportTemplateError`，诊断码为 `report_template_invalid`。 |
| B2 | `teaching.reports.mapping.resolve_mapping(template, report, accounts, direct, required_accounts=…)` | 按单张报表返回取数根、direct/aggregate 模式、实际覆盖科目和结构问题。校验项目内及项目间重叠、父级自有余额遗漏、后代遗漏、混合科目范围和备抵父子冲突。互补借贷重分类可共用一个根，已声明的利息其中项可处于财务费用范围内。由后续报表调用方按列传入应当有覆盖的科目，再决定报表级阻断。 |
| B6 | `teaching.reports.period_rules.annual_column_flags(…)` | 独立返回两列的可用性、原因和来源。可用年初余额引用 `opening`，可用累计引用 `period`。不可用时来源为 `None`，后续投影应输出 JSON `null`。 |
| B7 | `ReportState.state_digest` | 格式为 `sha256:<64 位小写十六进制>`。覆盖引擎、检查和模板版本及模板摘要，另含账套、期间、科目、显式期初、凭证及分录、年度证据和列标志。与取数共用一份读取输入，规范 JSON 的键顺序和摘要稳定。 |

B1 复用账套授权、快照字节容量守卫、整账容量、凭证合法性校验以及 direct/aggregate 闭合。一次 SQLite 事务内完成快照大小探测、一次正文读取、一次有界凭证头与分录联查和一条年度补充状态查询。凭证键为日期、创建时序、ID，分录按位置输出。早于起日的 ready 凭证按既有规则拒绝。晚于截止日的 ready 凭证从取数排除并产生 C18 提示。

K0 模板摘要为 `sha256:4204326a337706fcb076105b44611152588899b3c4a3f2f5623d8a90cc9354d4`。

## 年度数据判定

共同日期门槛为同一自然年且从 1 月 1 日开始。未通过分别使用 `cross_year_period_unsupported` 或 `period_not_start_from_january`。本期仍按整个账套区间计算。

- 年初依据初始化账套的冻结期初。要求有显式期初表、全部快照科目有显式期初行（允许明确的零）、既有闭合检查通过，且非零期初均落入有效映射。符合账簿取数规则的稀疏期初仍可能缺少年初证据，对应 `opening_incomplete`。
- 累计依据冻结的案例业务清单和同一读事务中的已校验凭证。清单必须有有效唯一的期间内业务 ID，ready 凭证必须覆盖清单且无未登记业务关联，同时无未完成草稿和截止日后的 ready 凭证。证据不足对应 `annual_activity_incomplete`。证据齐备时，累计使用 1 月 1 日至账套截止日的本期数据。
- 现有模型可验证账套内申报业务的覆盖和凭证结构。模型无法证明真实账外业务已全部记录，也没有独立的逐笔应有凭证数量或年度结账证明。因此年度可用性仅适用于冻结教学案例声明的范围。现有账套、期初和凭证模型无需新增字段。

## 最终人工裁决登记

- F01 登记给 3B-3C。以结转前实际待结转余额和凭证方向识别正向、冲回及重做。正常收入结转记借方，正常成本费用结转记贷方，同时覆盖异常方向余额、期初未结转、部分结转期间新增业务。
- F02 公共结构校验已实现。后续按受影响报表落实 C03 和 C21c，按其中项落实 C17 降级并排除学生归责。资产负债表和利润表的映射覆盖可以独立校验。
- F03 两列分别判定，证据缺失以明确原因和空来源传递。期间连续性仅用作日期边界。
- F04 完整 1 月模拟数据、`/state/` 模拟封装、利润表渲染规则、追溯统一字段和黄金账例位置对齐留在接口及联调阶段。前端后续须让同一轮并行查询共享版本序号。

## 专项测试

Django 5.2.20 和 SQLite 3.37.2，使用文件型隔离测试数据库。专项 28 项通过，退出码 0，无跳过。系统检查无问题，隔离环境的 `makemigrations --check --dry-run` 输出 `No changes detected`。未运行 820 项全量回归。

专项覆盖授权一致性、快照投影及有界联查、总账逐科目一致性、2,001 张 ready 凭证容量边界、损坏凭证及两层闭合失败、父子及跨项目映射、期间外凭证、完整与不完整 1 月、摘要输入变化和稳定性。真实双 SQLite 连接的 WAL 测试在读取途中提交对科目和凭证的修改，验证当前摘要和取数继续使用旧快照，下一次读取同时取得两项变更。

复验时在独立克隆根目录运行以下 PowerShell。隔离设置复用 INT-02-D 验收配置，测试运行器自行创建和销毁测试库。

```powershell
$runDir = Join-Path (Get-Location) ('.reports-test-' + [guid]::NewGuid())
New-Item -ItemType Directory -Force "$runDir/uploads","$runDir/attachments" | Out-Null
$env:INT02D_STATE = $runDir
$env:PYTHONPATH = (Resolve-Path ../INT-02-evidence/D/harness).Path
& ../accounting-training-platform/.venv/Scripts/python.exe manage.py test `
  teaching.test_report_state teaching.test_report_template `
  teaching.test_report_period teaching.test_report_version `
  --settings=int02d_settings --noinput
```

变更范围为 `teaching/dynamic_ledgers.py` 的新增入口、`teaching/reports/` 的公共实现、`teaching/templates/reports/k0_v1_2.json`、四个 `teaching/test_report_*.py` 专项测试文件及本报告。完整报表计算、结转、HTTP 挂载、前端、评分和七套黄金账例金额验收仍属后续工单。
