# 3B-2A-I1 开发报告：动态明细账一致性读取与权限入口

- 日期：2026-12-09
- 阶段：3B-2A-I1（F00–F09，含 F01-S1–S4 补充裁决）
- 业务分支：`feature/v0.3.0-resource-center`
- 开发起点：`12968fa2561b06fd5f8cf5b9d4a0e5487b0a7093`（树 `79224096cf7590fca13a422d4d477f7feab65098`）
- 交付状态：I1 自测通过，等待人工审核；未进入 I2
- 证据目录：`E:/software/kuaiji/3B-2A-I1-evidence/`（原始，保留未改）；`E:/software/kuaiji/3B-2A-I1-final-evidence/`（最终补核，见 §17）
- 设计文件：R2 原件保留未改（SHA256 `5050991abb7e726ba662d0f2e2bbe472a5cb74f21a4656a782cffe47a1cc11a5`），补充裁决记录于本文 §16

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
| R2-1 | 错误码 | `error(field, message, code, params)` 把 code/params 放进字段内部 `ValidationError`；外层 dict 不承载 code | 源码 `error()`；`exc.error_dict[field][0].code` 全部生效；容量错误 params 含 `scope/limit/actual/end/truncated` |
| R2-2 | SQL 计数 | 只调用 `ready_books`，不重复调用 `is_teacher`/`require_teacher` | 成功路径实测 4 条；失败路径 0/1/2/3/4 见 §6 |
| R2-3 | 有界读取 | 联合查询 `LIMIT MAX_JOIN_ROWS + 1`（22001），四类计数分离 | `sql-log.txt` 末条含 `LIMIT 22001`；§8、§9 |
| R2-4 | 父级闭合 | R2 设计以根节点集合表达闭合；I1 保留父级直接期初、不分配、不汇总 | §16.3；`test_parent_openings_are_kept_and_not_allocated` |
| R2-5 | 异常范围 | 期初全账套平衡、大小写去重、精度、单行单边；凭证早于期间、30 行上限、差额方向 `debit-credit` | `test_damaged_snapshot_variants_are_rejected_with_reason` 等 |
| R2-6 | 金额上界 | 修正为 19 位整数分；I1 只做单行转分与单凭证合计，溢出留给 I2 序列化前检查 | `_cents()` 与金额格式测试 |
| R2-7 | 日期与一致性 | `defaulted` = 至少一端取默认；拒绝 `datetime`/非 ISO；授权时点写入 §7、§16.2 | `test_range_defaults_and_flags` 等 |

## 三、设计归档文件及哈希

归档提交 `23b7945`，三个文件均为复制（blob 哈希与源一致）：

| 归档路径 | SHA256 |
| --- | --- |
| `docs/3B-2A-D1-final-design.md` | `81bf27b592516dc4c336c12bdc30767aad142c3e466dcedab1c64cc76d0397ad` |
| `docs/3B-2A-D1-revision-log.md` | `a7c87b6d1b0bf99f7f6890af754960fcd6394b1ab418ac638d3046eb59bfb3e2` |
| `docs/3B-2A-D1-R2-design.md` | `5050991abb7e726ba662d0f2e2bbe472a5cb74f21a4656a782cffe47a1cc11a5` |

原始三个设计文件保留未动；R2 原文未因补充裁决改写，差异统一记录于 §16。

## 四、新增模块及内部函数

新增 `teaching/dynamic_ledgers.py`（SHA256 `c897aad2…b3410109`），不修改任何既有模块。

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
| `fetch_ledger_rows` | 单条 `LEFT OUTER JOIN` + `LIMIT MAX_JOIN_ROWS + 1` |
| `check_ledger_capacity` | 联合行数、凭证数、真实分录数、目标明细数四类计数与容量拒绝 |
| `group_vouchers` | 按凭证分组，保留零分录占位行 |
| `check_vouchers` / `check_voucher` | 逐凭证完整性、科目有效性、正金额、借贷平衡，转整数分 |
| `money` | 有符号两位小数格式化，`0 → 0.00`，不产生 `-0.00` |
| `read_ledger_source` | I1 内部入口：授权→快照→期间→科目→有界读取→容量→校验→结构组装 |

常量：`MAX_LEDGER_VOUCHERS=2000`、`MAX_LEDGER_LINES=20000`、`MAX_LEDGER_ENTRIES=5000`、`MAX_LEDGER_RESPONSE_BYTES=8 MiB`（I1 未使用）、`MAX_JOIN_ROWS = MAX_LEDGER_LINES + MAX_LEDGER_VOUCHERS = 22000`。

`read_ledger_source` 不含任何余额、合计、期末或 `warnings` 字段，未接入视图、路由或服务层，不构成正式账簿接口。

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

`params`：容量 `{scope, limit, actual, end, truncated, label}`；损坏 `{voucher, reason, position?, limit?, actual?}`；不平衡 `{voucher, debit, credit, difference}`。

## 六、实际 SQL 查询账本

成功路径 4 条业务 SELECT（`sql-log.txt` 原文）：

1. 教师组：`SELECT 1 AS "a" FROM "auth_group" INNER JOIN "auth_user_groups" ... LIMIT 1`
2. 账套：`teaching_accountingbook INNER JOIN teaching_caseresource ... status='ready' LIMIT 1`
3. 快照：`SELECT ... FROM teaching_casecontent WHERE book_id = ... LIMIT 21`
4. 凭证：`teaching_dynamicvoucher LEFT OUTER JOIN teaching_dynamicvoucherline ... date <= '2026-12-31' AND status='ready' ORDER BY 3, 1, position LIMIT 22001`

分路径计数（`CaptureQueriesContext` 断言）：

| 路径 | 条数 | 说明 |
| --- | --- | --- |
| 匿名 / 停用 | 0 | `is_authenticated`/`is_active` 短路，实测 |
| 已认证非教师 | 1 | 组查询后拒绝，实测 |
| 其他教师 / 非法 UUID | 2 | 组查询 + 账套查询，实测 |
| 缺快照 | 3 | 实测 |
| 日期错误 / 科目错误 / 快照损坏 | 3 | 实测 |
| 成功 / 容量超限 / 凭证损坏 | 4 | 实测（含探针） |

未添加无意义 SQL；未使用 `transaction.atomic`，也不以事务包裹宣称一致性。

## 七、快照一致性依据与授权时点

- 语句 4 单条 JOIN 同时取表头与分录，不会出现旧表头配新分录。
- 快照只在初始化时由应用写入一次；来源案例编辑写入另一行 `CaseContent`。`test_source_edits_do_not_change_the_book_snapshot` 覆盖。
- **数据库层不做不可变强制**：`CaseContent` 的 JSON 字段可被 `QuerySet.update` 直接改写，`test_snapshot_json_is_not_database_immutable` 实测改写后读取立即反映新值。应用层“只写一次”是约定，不是数据库约束。
- `PROTECT` 实测范围：阻止删除被引用的账套、资源与快照行（`test_protect_blocks_book_resource_and_snapshot_deletion`），但不阻止字段更新，也不覆盖 `update()` 绕过路径。
- 授权时点：语句 2 完成账套可见性判断；后续查询不再复核教师组、停用状态或归属。`test_group_removal_mid_read_only_affects_the_next_query`、`test_deactivation_mid_read_only_affects_the_next_query` 实测“在途查询成功、下一次查询被拒”；探针记录同一时序（§11）。
- 不承诺跨语句全局快照、不承诺外部直接改库期间的一致性、不承诺 SQLite 以外后端。

## 八、有界读取方案（F01-S1）

- `MAX_JOIN_ROWS = MAX_LEDGER_LINES + MAX_LEDGER_VOUCHERS = 22000`；联合查询取 `MAX_JOIN_ROWS + 1 = 22001` 行作为哨兵。
- 四类计数分离：
  - `rows`：实际联合查询行数（含零分录凭证占位行）。
  - `vouchers`：去重凭证数。
  - `lines`：`line_id` 非空的真实分录数。
  - `entries`：目标科目且在范围内的明细数。
- 命中哨兵（`rows > 22000`）立即整次拒绝，不分组、不校验、不计算；`truncated=true`，`actual` 为观测下限。
- **不把占位行误报为分录**：哨兵触发时，若观测真实分录数已超 `MAX_LEDGER_LINES` 报 `scope=lines`；否则报 `scope=vouchers`。该判定可证：`MAX_JOIN_ROWS` 是两维上限之和，行数超哨兵时若分录未超限，则多出的行只能是一凭证一行的占位行，凭证数必然超限。
- 未命中哨兵时依次检查真实分录数、凭证数、目标明细数，均按观测值报错（`truncated=false`）。
- 只有完整读取的数据进入后续处理：一旦读取达到哨兵上限即拒绝，不存在用被截断的最后一张凭证计算的路径（`test_truncated_last_voucher_is_never_used`）。
- 写入端每凭证 ≤ 30 行；2000 张满行凭证为 60000 行，哨兵先于凭证数上限触发。

## 九、容量等值及超限测试（F01-S1 七种场景）

| 场景 | 设置 | 观测结果 |
| --- | --- | --- |
| 真实分录达到上限 | 4 行，上限 4 | 接受，`counts={rows:4, vouchers:2, lines:4, entries:2}` |
| 零分录凭证占位行 | 2 行真实 + 2 张零分录（rows=4），分录上限 1 | 拒绝，`scope=lines`、`actual=2`、`truncated=false`（占位行未计入分录） |
| 凭证数量超限 | 2 张，上限 1 | 拒绝，`scope=vouchers`、`actual=2`、`truncated=false` |
| 分录数量超限 | 4 行，上限 3 | 拒绝，`scope=lines`、`actual=4`、`truncated=false` |
| 联合读取触发哨兵 | 4 行，上限行 2 / 凭证 1 / 联合 3 | 拒绝，`scope=lines`、`actual=4`、`truncated=true` |
| 最后一张凭证可能被截断 | 7 行（2+5），上限行 3 / 凭证 2 / 联合 5 | 拒绝，`scope=lines`、`actual=6`（观测下限）、`truncated=true` |
| 未超容量但零分录损坏凭证 | 1 正常 + 1 张零分录，默认上限 | 进入完整性校验，返回 `ledger_damaged_voucher`（“至少需要两行分录”） |

探针（`perf.json.capacity`）：

| 用例 | 上限（行/凭证/联合） | 结果 | 耗时 |
| --- | --- | --- | --- |
| lines_equal | 2000 / 2000 / 4000 | 接受 | 38.3 ms |
| lines_over | 1999 / 2000 / 3999 | 拒绝 `lines`，actual 2000，truncated false | — |
| join_sentinel | 1000 / 500 / 1500 | 拒绝 `lines`，actual 1501，truncated true | 15.8 ms |

超限路径不返回任何部分结果。

## 十、实际性能数据

环境：SQLite 内存测试库，Python 3.10.6，单次查询含授权/快照/凭证读取。

| 场景 | SELECT | JOIN | 联合行 | 凭证 | 真实分录 | 目标明细 | 耗时 | 峰值 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 空账套 | 4 | 1 | 0 | 0 | 0 | 0 | 4.945 ms | 74.8 KB |
| 1 张凭证 | 4 | 1 | 2 | 1 | 2 | 1 | 5.197 ms | 42.4 KB |
| 100 张 | 4 | 1 | 200 | 100 | 200 | 100 | 12.157 ms | 511.5 KB |
| 1000 张 / 2000 行 | 4 | 1 | 2000 | 1000 | 2000 | 1000 | 80.366 ms | 5040.5 KB |

结论：语句数不随规模增长；耗时与内存随行数近似线性；1000 张凭证在 100 ms 内完成。SQL 与数据见 `perf.json`、`sql-log.txt`。

## 十一、并发与授权读取结果

测试（`TransactionTestCase` + 独立连接 + 闸门同步）：

| 测试 | 结果 |
| --- | --- |
| 读取期间 `update_voucher` | 观察到 revision 2 的完整新版本（9.99/9.99），无旧表头配新分录 |
| 读取期间 `reopen_voucher` | 返回 0 张凭证，草稿完全排除，无中间态 |
| 读取期间清除教师组 | 在途查询成功（授权已固定）；下一次查询 `PermissionDenied` |
| 读取期间停用账号 | 同上：在途成功，下一次查询被拒 |
| 两个并发读者 | 两次结果完全相同，各 2 行明细 |

探针（`perf.json`）：

- 更新：读者暂停早于写者提交、恢复不早于提交；观测 revision 1 = 写后修订号，明细 999 分；凭证语句 1 条且含 `LEFT OUTER JOIN`。
- 退回：在途结果为 `{rows:0, vouchers:0, lines:0, entries:0}`。
- 授权：读者暂停后清除教师组，在途结果 `{rows:0, vouchers:0, lines:0, entries:0}`；下一次读取抛 `PermissionDenied`（“仅教师可以初始化及访问自有案例账套。”）。

未观察到 SQLite 锁等待导致的失败；未把夹具问题误判为数据缺陷。

## 十二、专项及全量测试结果

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 专项 | `manage.py test teaching.test_dynamic_ledgers` | 45 项通过（1.2 s） |
| 全量 | `manage.py test` | **249 项通过**（204 基线 + 45 新增，48.9 s） |
| Django check | `manage.py check` | 0 issues |
| 迁移检查 | `makemigrations --check --dry-run` | No changes detected |
| 语法 | `py_compile` 两个文件 | 通过 |
| 空白 | `git diff --check` | 通过 |

原始输出：`full-test-output.txt`。未删除或弱化任何既有测试。

## 十三、完整提交 SHA

| 提交 | 内容 | 树 | 父提交 |
| --- | --- | --- | --- |
| `23b7945731aab1e7a7e7bef3f2a48d9ee90c8062` | `docs: archive reviewed dynamic ledger design`（3 文件，+1199） | `2623f1df8915c9e44c3be8e5a4758bcdab573ab4` | `12968fa2561b06fd5f8cf5b9d4a0e5487b0a7093` |
| `d781aefc1c08bc373d19047afac30ffe1cbc32ac` | `feat: add bounded consistent dynamic ledger reads`（2 文件，+1064） | `4f1b77adb73ef3c46b51e5c62ef06ef0afc75ed4` | `23b7945731aab1e7a7e7bef3f2a48d9ee90c8062` |
| `b6bcb66ff2d9afdf5fc3c714c060b399c5279a9a` | `test: pin pre-read statement counts`（+21） | `2759b96c9e08b11a2bcf35e32140c7403553d924` | `d781aefc1c08bc373d19047afac30ffe1cbc32ac` |
| `c27478c01dd765a9fbdcf9313d2f12e93734da0d` | `docs: record 3B-2A-I1 development report`（+228） | `925db3f1d1fd259c5c5a22f315a95793818ec0d1` | `b6bcb66ff2d9afdf5fc3c714c060b399c5279a9a` |
| `8e662f6dcc6b847f986ff5a31271e91828d1eca1` | `fix: bound ledger join reads by row sentinel`（+230/−42） | `2aff892f61b20f8b7453c54cd9374edcca107a07` | `c27478c01dd765a9fbdcf9313d2f12e93734da0d` |
| 本报告修订提交 | `docs: record F01-S1 to S4 rulings`（仅文档） | 提交回读记录于 `commits.txt` | `8e662f6dcc6b847f986ff5a31271e91828d1eca1` |

内容哈希：模块 `c897aad2f00bb754fb2849cc81b2ca712a6a28e59103b001cdc7ee8fb3410109`，测试 `9ab736a4611999557abb7b039d122b1699ddba31d849f1a93e05785b43a4fb3a`。

未推送 Gogs；UI、master、stash、正式库与开发库均未改动。

## 十四、遗留问题

1. `MAX_LEDGER_RESPONSE_BYTES` 已在契约中定义，I1 未使用，需在 I2/I3 实现序列化后测量。
2. 四个容量阈值（含 `MAX_JOIN_ROWS` 的推导关系）为建议值，I3 需按响应体与更大数据量复核。
3. SQLite 的 `DecimalField` 读取会量化到两位小数，分位以下原始异常可能被掩盖；`_cents` 的拒绝逻辑仅在单元层验证，不宣称覆盖所有原始库异常。
4. 分录上限（20000）先于凭证上限（2000）在满行场景生效；哨兵按两维之和设置，属设计选择。
5. `date` 为空的 ready 凭证被 `date__lte` 谓词排除；现有表约束不允许该形态，未额外纳入损坏检测。
6. 父级根节点闭合等式仅记录（§16.3），未实现（3B-2B）。
7. 仅 SQLite 验收；PostgreSQL/MySQL 并发与隔离级别未验证。
8. `read_ledger_source` 为内部入口，未接入任何视图或服务；I2 完成前不得对外暴露。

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
counts: {rows, vouchers, lines, entries}
```

I2 约束：

- 不再查询数据库；直接在 `vouchers` 上按 `(date, number, created_at, id, position)` 重排（I1 的 SQL 顺序为 `(date, id, position)`，仅用于稳定截断）。
- 起始余额 = `opening` + `date < range.start` 的净额；`entries` 仅取目标科目且在范围内的行。
- 序列化前检查 `abs(cents) <= 10**19 - 1`，超限抛 `ledger_overflow`，不截断、不转浮点。
- `warnings`（父级期初告警）在 I3 组装，数值不得因告警改变。

## 十六、F01-S1–S4 补充裁决实施记录

### 16.1 S1 有界读取

- 新增 `MAX_JOIN_ROWS = MAX_LEDGER_LINES + MAX_LEDGER_VOUCHERS`，联合查询 `LIMIT MAX_JOIN_ROWS + 1`，当前为 22001。
- `counts` 增加 `rows`，与 `vouchers`/`lines`/`entries` 分开统计；占位行只计入 `rows`。
- 哨兵触发即整次拒绝，按观测值选择 `scope`，`actual` 为观测下限，`truncated=true`；不将占位行数量报成真实分录。
- 七种场景已全部覆盖（§9），成功路径仍为 4 条业务 SELECT。

### 16.2 S2 授权与事务

- 教师组检查与账套归属检查均在语句 1、2 完成；凭证读取在其后，不再复核。
- SQLite 实测（探针与测试）：查询期间清除教师组或停用账号，在途查询仍返回成功结果，下一次查询被拒；查询期间更新或退回凭证，在途查询只看到完整旧版本或完整新版本（退回后凭证整体消失）。
- `PROTECT` 实测只阻止删除（账套、资源、快照），不阻止 JSON 字段更新；应用层“快照只写一次”不是数据库强制。
- 不宣称已验证跨数据库全局快照一致性，仅 SQLite 验收。

### 16.3 S3 父级闭合

- 等式：**全账套末级净余额之和 + 全部父级直接期初净额之和 = 0**。
- 成立前提：期初全账套借贷平衡，且纳入核算的全部凭证借贷平衡（I1 已逐项校验）。
- 3B-2B 以根节点集合递归汇总核对闭合；本阶段不实现父级汇总，也不把父级期初分摊到末级。
- 测试 `test_leaf_net_plus_parent_direct_openings_closes_to_zero` 验证：期初合计为 0、纳入凭证净额为 0、末级期初 + 父级直接期初 + 凭证净额 = 0。

### 16.4 S4 数据完整性字段

- 表头读取集：`id`、`number`、`date`、`revision`、`created_at`、`memo`、`business_id`；覆盖既有契约的全部表头检查（非空、日期在期间内）。
- 分录读取集：`id`、`position`、`account_code`、`debit`、`credit`；覆盖行数、位置、科目、正金额、单边与借贷平衡检查。
- 业务 ID 与原始凭证 ID 的**成员关系与匹配**属于写入契约（`clean_header` 校验业务归属、原始凭证与业务匹配），D1-R1 §9.4 已将 `transactions`/`source_documents` 排除在读取校验之外；因此 I1 不加载 `document_ids`、不校验原始凭证归属，仅校验 `business_id` 非空。该取舍已在此记录，如需扩展需修订契约。
- 内部返回结构保留全部已校验字段，不因省略字段削弱完整性校验（`test_internal_voucher_fields_cover_the_integrity_contract`）。

## 十七、最终交付补核（2026-12-09）

本节只补充交付证据与核查，不改变 I1 实现范围；I2、UI-06 未启动。

### 17.1 固定版本

| 项 | 值 |
| --- | --- |
| 分支 | `feature/v0.3.0-resource-center` |
| 开发起点 | `12968fa2561b06fd5f8cf5b9d4a0e5487b0a7093`（树 `79224096cf7590fca13a422d4d477f7feab65098`） |
| 源码修复提交 | `8e662f6dcc6b847f986ff5a31271e91828d1eca1`（树 `2aff892f61b20f8b7453c54cd9374edcca107a07`） |
| 文档裁决提交 | `533effc56fe84d08e6d4b3d9cd6f5b06405b9b75`（树 `e8b3903659a9a961e97c8836443c7a4565d556bd`） |
| 补核文档提交 | 仅修改本报告，完整 SHA/树/父见 `commits.txt` |
| 变更清单 | 至 `533effc`：6 个文件全为新增（+2756/−0），无删除；其后补核提交仅改本报告 |
| 产品源码最终版本 | 模块 blob `c897aad2f00bb754fb2849cc81b2ca712a6a28e59103b001cdc7ee8fb3410109`；测试 blob `9ab736a4611999557abb7b039d122b1699ddba31d849f1a93e05785b43a4fb3a` |

`git diff --name-status 12968fa..HEAD` 为 6 条 `A`：三个设计归档文件、本报告、模块与测试；`git diff --name-status 8e662f6..533effc` 仅 `M docs/3B-2A-I1-development-report.md`，即最后一次既有提交未触碰产品源码。

### 17.2 stash 保护复核

| 项 | 值 |
| --- | --- |
| 引用 | `backup/v021-original-ui-stash` = `cf7a4a0010d02b22e47d2adf11ab2fb760046ac8` |
| 类型 | `commit` |
| 父 1（基线） | `f1cff9e430bb1e1d9177ef37818328c759ce5055`（commit） |
| 父 2（索引） | `147d37746904098f4d0f72c19dfa28c992cd7f7c`（commit） |
| 父 3（未跟踪） | `2e6ee6f0671f4e983310b78eb56f9ea1d0a7b265`（commit） |

三个父对象均可用 `git cat-file -t` 解析为 `commit`，且 `git merge-base --is-ancestor` 验证均为 stash 提交的祖先，未发生对象丢失。全程未执行 `stash apply/pop/drop`、`gc`、`prune`。

### 17.3 Gogs 回读（只读）

`git ls-remote https://gogs.swut.cn/202401070931/accounting-training-platform.git` 实测：

| 分支 | Gogs 指向 | 结论 |
| --- | --- | --- |
| `feature/v0.3.0-resource-center` | `12968fa2561b06fd5f8cf5b9d4a0e5487b0a7093` | I1 六个提交均未外推 |
| `feature/v0.3.0-ui` | `f5354ed228bdfef038ba521b91f09b0072c7ca2a` | 未变 |
| `master` | `e4d12c8bce968db5e9a40a20929aae2654ae84b6` | 未变 |

注意区分：本工作区 `origin` 为本地主仓库 `E:\software\kuaiji\accounting-training-platform`，不是 Gogs；上述 Gogs 地址仅用于 `ls-remote` 只读回读，未推送。

### 17.4 最终证据目录

- 原始目录 `E:/software/kuaiji/3B-2A-I1-evidence/` 保留未动（`sha256sum -c evidence-manifest.sha256` 6/6 OK）。
- 新增 `E:/software/kuaiji/3B-2A-I1-final-evidence/`，不覆盖原始证据。重建原因：F01-S1 引入 `LIMIT 22001` 哨兵，并新增联合读取容量用例与授权/退回探针，原 `sql-log.txt`、`perf.json` 未覆盖这些输入。
- 新目录内容：从原始目录复制的 `full-test-output.txt`、`sql-log.txt`、`perf.json`；由此派生的 `capacity.json`（3 个容量用例）、`concurrency.json`（更新/退回/授权时序）；以及 `commits.txt`、`repo-blobs.txt`、`evidence-manifest.sha256`。
- `sql-log.txt` 末条凭证查询确含 `LIMIT 22001`，与 §8 一致。

### 17.5 哈希口径

- `core.autocrlf=true`；仓库内 blob 以 LF 存储，工作区检出可能为 CRLF，因此磁盘 `sha256sum` 与 blob 哈希不必然相等。
- `teaching/dynamic_ledgers.py`、本报告工作区为 LF，磁盘哈希分别等于 blob 哈希 `c897aad2…b3410109`、`38c130c2…`。
- `teaching/test_dynamic_ledgers.py` 工作区为 CRLF（41275 字节），blob 为 LF（40452 字节）；磁盘 `93fde135…84f9741` 与 blob `9ab736a4…4a4fb3a` 不同，字节差 823 恰为文件行数 823，`git diff HEAD` 为空，确认仅换行符差异、无内容改动。
- 清单统一规则：`repo-blobs.txt` 记录已提交文件的 **blob** 哈希（`git cat-file blob`）；`evidence-manifest.sha256` 记录证据目录内文件的磁盘哈希，两者不混用。

### 17.6 测试有效性

249 项全量结果对应的产品源码版本为 `8e662f6`（模块与测试文件在该提交后未再改动）；其后 `533effc` 与全部补核提交只改文档，`git diff 8e662f6..HEAD` 不涉及 `teaching/`，故该结果仍适用于当前 HEAD。按交付约束未重跑全量 249 项。原始输出见两个证据目录下的 `full-test-output.txt`（同一份字节）。

### 17.7 边界复核

- 工作区仅三个既有未跟踪目录（`.handoff-backup-3B-1A-R1/`、`.workbuddy-ai/`、`docs/v0.3.0-round4/`），未改动、未提交。
- UI 分支 `f5354ed`、`master` `e4d12c8` 未变；未推送任何分支；工单 #21 状态未变。
- 未启动 I2、UI-06；未触碰 `runserver`、正式库与开发库；探针仅在隔离测试库运行。
- 本节未发现新的产品缺陷；如继续，等待人工审核授权。
