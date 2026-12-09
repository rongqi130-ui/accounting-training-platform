# 3B-2A-I1 开发报告：动态明细账一致性读取与权限入口

- 日期：2026-12-09
- 阶段：3B-2A-I1（F00–F09）
- 业务分支：`feature/v0.3.0-resource-center`
- 开发起点：`12968fa2561b06fd5f8cf5b9d4a0e5487b0a7093`（树 `79224096cf7590fca13a422d4d477f7feab65098`）
- 交付状态：I1 自测通过，等待人工审核；未进入 I2
- 证据目录：`E:/software/kuaiji/3B-2A-I1-evidence/`

## 一、实际开发基线

| 项 | 值 |
| --- | --- |
| 分支 | `feature/v0.3.0-resource-center` |
| 起点 HEAD / 树 | `12968fa` / `7922409` |
| Python / Django | 3.10.6 / 5.2.20 |
| 数据库（验收） | SQLite（`file:kua_business_tests?mode=memory&cache=shared`） |
| 既有测试基线 | 204 项 |
| UI 分支 | `f5354ed`（未变） |
| master | `e4d12c8`（未变） |
| 工单 #21 | 保持开放 |

开工前复核：工作区仅有三个既有未跟踪目录（`.handoff-backup-3B-1A-R1/`、`.workbuddy-ai/`、`docs/v0.3.0-round4/`），未改动；设计定稿 SHA256 与工单给定值一致（`81bf27b5…`）。

## 二、D1-R2 技术修正清单

| 编号 | 审核项 | 落地实现 | 证据 |
| --- | --- | --- | --- |
| R2-1 | 错误码 | `dynamic_ledgers.error(field, message, code, params)` 把 code/params 放进字段内部 `ValidationError`；外层 dict 不承载 code | 源码 `error()`；实测 `exc.error_dict[field][0].code` 全部生效；容量错误 params 含 `scope/limit/actual/end/truncated` |
| R2-2 | SQL 计数 | 只调用 `ready_books`，不重复调用 `is_teacher`/`require_teacher` | 成功路径实测 4 条；失败路径 0/1/2/3/4 见第六节 |
| R2-3 | 有界读取 | 第四条查询 `LIMIT MAX_LEDGER_LINES + 1`；超限整次拒绝 | `sql-log.txt` 末条含 `LIMIT 20001`；哨兵用例 `test_line_sentinel_rejects_truncated_reads` |
| R2-4 | 父级闭合 | R2 设计以根节点集合表达闭合；I1 保留父级直接期初、不分配、不汇总 | `docs/3B-2A-D1-R2-design.md` §5；`test_parent_openings_are_kept_and_not_allocated` |
| R2-5 | 异常范围 | 期初全账套平衡、大小写去重、精度、单行单边；凭证早于期间、30 行上限、差额方向 `debit-credit` | `test_damaged_snapshot_variants_are_rejected_with_reason`、`test_line_count_above_write_limit_is_damaged`、`test_unbalanced_voucher_reports_difference` |
| R2-6 | 金额上界 | 修正为 19 位整数分；I1 只做单行转分与单凭证合计，溢出留给 I2 序列化前检查 | `_cents()`、`test_integer_cents_reject_sub_cent_values`、`test_money_is_signed_and_never_negative_zero` |
| R2-7 | 日期与一致性 | `defaulted` = 至少一端取默认；拒绝 `datetime`/非 ISO；授权时点与不可变路径写入设计 | `test_range_defaults_and_flags`、`test_date_parameters_are_validated_with_field_codes` |

## 三、设计归档文件及哈希

归档提交 `23b7945`，三个文件均为复制（内容与源一致，blob 哈希相同）：

| 归档路径 | SHA256 | 源 |
| --- | --- | --- |
| `docs/3B-2A-D1-final-design.md` | `81bf27b592516dc4c336c12bdc30767aad142c3e466dcedab1c64cc76d0397ad` | `3B-2A-design/3B-2A-D1-final-design.md` |
| `docs/3B-2A-D1-revision-log.md` | `a7c87b6d1b0bf99f7f6890af754960fcd6394b1ab418ac638d3046eb59bfb3e2` | `3B-2A-design/3B-2A-D1-revision-log.md` |
| `docs/3B-2A-D1-R2-design.md` | `5050991abb7e726ba662d0f2e2bbe472a5cb74f21a4656a782cffe47a1cc11a5` | `3B-2A-design/3B-2A-D1-R2-design.md` |

归档前确认 `docs/` 下无同名文件；原始三个设计文件保留未动。

## 四、新增模块及内部函数

新增 `teaching/dynamic_ledgers.py`（432 行，SHA256 `83f5f013…a346807`），不修改任何既有模块。

| 函数 | 职责 |
| --- | --- |
| `error` | 构造带字段、代码、params 的 `ValidationError` |
| `load_book` | 教师身份 + 归属 + ready 授权（仅一次 `ready_books`） |
| `load_snapshot` | 读取账套快照，缺失时报 `book_snapshot_missing` |
| `ledger_period` | 期间解析与 `start <= end` 校验 |
| `ledger_chart` | 科目 JSON 校验：编码格式、大小写去重、类型、方向、父级存在/自引用/循环 |
| `ledger_openings` | 期初校验：科目存在、重复、精度、单行单边、全账套借贷平衡 |
| `ledger_range` | 日期参数解析、期间边界、`defaulted` 语义 |
| `ledger_account` | 精确匹配、`account_not_found`、父级 `account_not_postable` |
| `fetch_ledger_rows` | 单条 `LEFT OUTER JOIN` + `LIMIT MAX_LEDGER_LINES + 1` |
| `check_ledger_capacity` | 行数/凭证数/明细数三维容量检查 |
| `group_vouchers` | 按凭证分组，保留零分录占位行 |
| `check_vouchers` / `check_voucher` | 逐凭证完整性、科目有效性、正金额、借贷平衡，转整数分 |
| `money` | 有符号两位小数格式化，`0 → 0.00`，不产生 `-0.00` |
| `read_ledger_source` | I1 内部入口：授权→快照→期间→科目→有界读取→容量→校验→结构组装 |

`read_ledger_source` 不含任何余额、合计、期末或 `warnings` 字段，未接入视图、路由或服务层，不构成正式账簿接口。

常量：`MAX_LEDGER_VOUCHERS=2000`、`MAX_LEDGER_LINES=20000`、`MAX_LEDGER_ENTRIES=5000`、`MAX_LEDGER_RESPONSE_BYTES=8 MiB`（后者 I1 未使用，留待 I2/I3）。

## 五、权限与异常契约

权限沿用既有服务：`ready_books → owned_books → require_teacher → is_teacher`，未新增授权分支。非教师消息“仅教师可以初始化及访问自有案例账套。”，不可见账套消息“无法访问该动态账套。”。

| 场景 | 异常 | 字段 | code |
| --- | --- | --- | --- |
| 日期格式非法 | `ValidationError` | `start_date`/`end_date` | `date_invalid` |
| 日期越界 | 同上 | 同上 | `date_out_of_period` |
| 开始晚于结束 | 同上 | `end_date` | `date_range_invalid` |
| 科目编码空/非字符串 | 同上 | `account_code` | `account_code_invalid` |
| 科目不存在 | 同上 | `account_code` | `account_not_found` |
| 父级科目 | 同上 | `account_code` | `account_not_postable` |
| 缺快照 | 同上 | `book` | `book_snapshot_missing` |
| 快照损坏 | 同上 | `book` | `ledger_snapshot_damaged` |
| 凭证损坏 | 同上 | `book` | `ledger_damaged_voucher` |
| 借贷不平衡 | 同上 | `book` | `ledger_unbalanced_voucher` |
| 容量超限 | 同上 | `book` | `ledger_capacity_exceeded` |

`params` 结构：容量 `{scope, limit, actual, end, truncated, label}`；损坏 `{voucher, reason, position?, limit?, actual?}`；不平衡 `{voucher, debit, credit, difference}`。

## 六、实际 SQL 查询账本

成功路径 4 条业务 SELECT（`sql-log.txt` 原文）：

1. 教师组：`SELECT 1 AS "a" FROM "auth_group" INNER JOIN "auth_user_groups" ... LIMIT 1`
2. 账套：`teaching_accountingbook INNER JOIN teaching_caseresource ... status='ready' LIMIT 1`
3. 快照：`SELECT ... FROM teaching_casecontent WHERE book_id = ... LIMIT 21`
4. 凭证：`teaching_dynamicvoucher LEFT OUTER JOIN teaching_dynamicvoucherline ... date <= '2026-12-31' AND status='ready' ORDER BY 3, 1, position LIMIT 20001`

分路径计数（`CaptureQueriesContext` 断言）：

| 路径 | 条数 | 说明 |
| --- | --- | --- |
| 匿名 / 停用 | 0 | `is_authenticated`/`is_active` 短路，测试实测 |
| 已认证非教师 | 1 | 组查询后拒绝，测试实测 |
| 其他教师 / 非法 UUID | 2 | 组查询 + 账套查询，测试实测 |
| 缺快照 | 3 | 测试实测 |
| 日期错误 / 科目错误 / 快照损坏 | 3 | 测试实测 |
| 成功 / 容量超限 / 凭证损坏 | 4 | 成功与容量由测试及探针实测 |

未添加无意义 SQL；未使用 `transaction.atomic`，也不以事务包裹宣称一致性。

## 七、快照一致性依据

- 语句 4 单条 JOIN 同时取表头与分录，不会出现旧表头配新分录。
- 快照在应用层只在初始化时写入一次；来源案例编辑写入另一行 `CaseContent`。测试 `test_source_edits_do_not_change_the_book_snapshot` 与既有 `test_join_remains_book_scoped_and_excludes_private_assessment` 共同覆盖。
- 账套无删除路径（`CaseContent.book` 为 `PROTECT`），`created_by`、`resource.creator` 无更新路径，`status` 只有 `ready`；授权在语句 2 完成，单次查询内不再复核。
- 不承诺跨语句全局快照、不承诺外部直接改库期间的一致性、不承诺 SQLite 以外后端。

## 八、有界读取方案

- 第四条查询在 SQL 层截断：取 `MAX_LEDGER_LINES + 1 = 20001` 行。
- 返回行数 > 20000 即判定截断，整次抛 `ledger_capacity_exceeded`（`scope=lines`、`truncated=true`、`actual=20001` 为观测下限），不进入分组、校验与计算。
- `LEFT OUTER JOIN` 使零分录凭证保留 1 行占位，因此行数上界同时约束凭证数；占位行不产生虚假分录（`test_zero_line_ready_voucher_is_damaged_without_phantom_lines`）。
- 检查顺序：行数 → 去重凭证数 → 目标科目范围内明细数；`test_line_limit_is_checked_before_voucher_limit` 固定该优先级。
- 写入端每凭证 ≤ 30 行，2000 张满行凭证为 60000 行，行数上限先于凭证上限生效。
- 只有完整读取的数据进入后续处理：一旦截断必定命中哨兵并拒绝，不存在用残缺凭证计算的路径。

## 九、容量等值及超限测试

| 用例 | 设置 | 结果 |
| --- | --- | --- |
| 行数等值 | 2000 行，上限 2000 | 接受，`counts.lines=2000` |
| 行数超限 | 2000 行，上限 1999 | 拒绝，`scope=lines`、`actual=2000`、`truncated=true` |
| 凭证超限 | 2 张，上限 1 | 拒绝，`scope=vouchers`、`actual=2`、`truncated=false` |
| 明细超限 | 2 行，上限 1 | 拒绝，`scope=entries`、`actual=2` |
| 明细上限 0 | 1 行 | 拒绝，`limit=0` |
| 优先级 | 行 4 > 上限 3 且凭证 2 > 上限 1 | 先报 `lines` |
| 边界等值（测试） | 4 行，上限 4 | 通过 |

探针实测：等值 37.5 ms 接受，超限 18.7 ms 拒绝。超限路径未返回任何部分结果。

## 十、实际性能数据

环境：SQLite 内存测试库，Python 3.10.6，单次查询含授权/快照/凭证读取。

| 场景 | 业务 SELECT | JOIN | 凭证 | 分录行 | 目标明细 | 耗时 | tracemalloc 峰值 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 空账套 | 4 | 1 | 0 | 0 | 0 | 5.485 ms | 74.4 KB |
| 1 张凭证 | 4 | 1 | 1 | 2 | 1 | 4.787 ms | 42.0 KB |
| 100 张 | 4 | 1 | 100 | 200 | 100 | 11.69 ms | 511.2 KB |
| 1000 张 / 2000 行 | 4 | 1 | 1000 | 2000 | 1000 | 78.145 ms | 5040.4 KB |

结论：语句数不随规模增长；耗时与内存随行数近似线性；1000 张凭证（设计上限的一半行数）在 100 ms 内完成。SQL 与数据见 `perf.json`、`sql-log.txt`。

## 十一、并发读取结果

测试（`TransactionTestCase` + 独立连接 + 闸门同步）：

| 测试 | 结果 |
| --- | --- |
| 读取期间 `update_voucher` | 观察到 revision 2 的完整新版本（9.99/9.99），无旧表头配新分录 |
| 读取期间 `reopen_voucher` | 直接返回 0 张凭证，草稿完全排除，无中间态 |
| 两个并发读者 | 两次结果完全相同，各 2 行明细 |

探针（`perf.json.concurrency`）：读者在凭证语句执行前暂停（`reader_paused_at`），写者提交后才恢复（`writer_committed_at ≤ reader_resumed_at`）；观测 revision 1 = 写后修订号，明细 999 分；凭证语句 1 条且含 `LEFT OUTER JOIN`。未观察到 SQLite 锁等待导致的失败，也未把夹具问题误判为数据缺陷。

## 十二、专项及全量测试结果

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 专项 | `manage.py test teaching.test_dynamic_ledgers` | 36 项通过（1.1 s） |
| 全量 | `manage.py test` | **240 项通过**（204 基线 + 36 新增，47.6 s） |
| Django check | `manage.py check` | 0 issues |
| 迁移检查 | `makemigrations --check --dry-run` | No changes detected |
| 语法 | `py_compile` 两个新文件 | 通过 |
| 空白 | `git diff --check` | 通过 |

原始输出：`full-test-output.txt`。未删除或弱化任何既有测试。

## 十三、完整提交 SHA

| 提交 | 内容 | 树 | 父提交 |
| --- | --- | --- | --- |
| `23b7945731aab1e7a7e7bef3f2a48d9ee90c8062` | `docs: archive reviewed dynamic ledger design`（3 文件，+1199） | `2623f1df8915c9e44c3be8e5a4758bcdab573ab4` | `12968fa2561b06fd5f8cf5b9d4a0e5487b0a7093` |
| `d781aefc1c08bc373d19047afac30ffe1cbc32ac` | `feat: add bounded consistent dynamic ledger reads`（2 文件，+1064） | `4f1b77adb73ef3c46b51e5c62ef06ef0afc75ed4` | `23b7945731aab1e7a7e7bef3f2a48d9ee90c8062` |
| `b6bcb66ff2d9afdf5fc3c714c060b399c5279a9a` | `test: pin pre-read statement counts`（+21） | `2759b96c9e08b11a2bcf35e32140c7403553d924` | `d781aefc1c08bc373d19047afac30ffe1cbc32ac` |
| 本报告提交 | `docs: record 3B-2A-I1 development report`（仅文档） | 提交回读记录于证据目录 `commits.txt` | `b6bcb66ff2d9afdf5fc3c714c060b399c5279a9a` |

内容哈希：模块 `83f5f013d41669a02aaa0bb5cab82ae56934e825d403eaf3e35851607a346807`，测试 `bf975c0bbd2662a5e2db46f2c7d5cc1f9732f4d02cee81a8eed5cc8f193618d8`。

未推送 Gogs；UI、master、stash、正式库与开发库均未改动。

## 十四、遗留问题

1. `MAX_LEDGER_RESPONSE_BYTES` 已在契约中定义，I1 未使用，需在 I2/I3 实现序列化后测量。
2. 四个容量阈值为建议值，尚未在真实响应体与更大数据量下定稿；I3 需复核。
3. SQLite 的 `DecimalField` 读取会量化到两位小数，分位以下原始异常可能被掩盖；`_cents` 的拒绝逻辑仅在单元层验证，未宣称覆盖所有原始库异常。
4. 行数上限（20000）先于凭证数上限（2000）生效：2000 张满行凭证（60000 行）会先报 `lines`；这是设计选择，报告已记录。
5. `date` 为空的 ready 凭证被 `date__lte` 谓词排除；现有表约束不允许该形态，未额外纳入损坏检测。
6. 父级根节点闭合等式仅记录在 R2 设计，未实现（3B-2B）。
7. 仅 SQLite 验收；PostgreSQL/MySQL 并发与隔离级别未验证。
8. `read_ledger_source` 为内部入口，未接入任何视图或服务；在 I2 完成前不得对外暴露。

## 十五、I2 实现所需数据契约

`read_ledger_source` 返回（金额全部为整数分）：

```text
book:   {id, period: {start: date, end: date}}
account:{code, name, kind, normal_side, postable: true}
range:  {start: date, end: date, defaulted: bool}
opening:{debit_cents, credit_cents}                    # 目标末级科目原始期初
parent_openings: [{code, debit_cents, credit_cents}]    # 父级直接期初，不分配
vouchers: [{id, number, date, revision, created_at, memo, business_id,
            lines: [{id, position, account_code, debit_cents, credit_cents}]}]
counts: {vouchers, lines, entries}
```

I2 约束：

- 不再查询数据库；直接在 `vouchers` 上按 `(date, number, created_at, id, position)` 重排（I1 的 SQL 顺序为 `(date, id, position)`，仅用于稳定截断，不是最终账序）。
- 起始余额 = `opening` + `date < range.start` 的净额；`entries` 仅取 `account_code == 目标科目` 且日期在范围内。
- 序列化前检查 `abs(cents) <= 10**19 - 1`，超限抛 `ledger_overflow`，不截断、不转浮点。
- `warnings`（父级期初告警）在 I3 组装，数值不得因告警改变。
