# 3B-2B-I1 开发报告：全账套共用读取层及全科目直接核算

- 日期：2026-12-10
- 业务分支：`feature/v0.3.0-resource-center`
- 证据目录：`E:/software/kuaiji/3B-2B-I1-evidence/`
- 本阶段只提供内部核算能力，未公开 `read_general_ledger`/`read_trial_balance`，未开发 HTTP/页面/导出。

## 1. 开发基线

| 项目 | 值 | 核验 |
| --- | --- | --- |
| 业务基线（本地及 Gogs） | `513f17034f7b66bbc98f3085a98d8011ebc4d073`（树 `78411bd23d6f1d080a696ddd0f13ae0f4161319b`） | ✓ |
| 已发布明细账 Blob | `1962e8220836682b631ddc4d0c8ccef7dc011467` | ✓ |
| 既有明细账测试 Blob | `7c1243d4302b019915f956a7ca92d4e381f7013b`（开发后仍一致，未修改） | ✓ |
| UI 分支 / master / Wiki | `f5354ed` / `e4d12c8` / `d54b70d` | ✓ 未动 |
| 最终设计 SHA256 | `d9627add4e433311c7bf813e7e9f0047c25340962cb4dbf4e44c637960016582` | ✓ |
| 修订记录 SHA256 | `b71eaf0de7dfb4cff92e1bb2113f96656d16e9b296a4d8fbc7a2954d0cef8009` | ✓ |
| 设计验证清单 SHA256 | `1c318da757bab0b7cfde0aa0d02e06b748ab6135b5326ce1e35e250f9c1f4d45`（14 条证据逐项核验 14/14） | ✓ |
| 工单 #21 | 开放，标签「业务、开发中」，未关联里程碑，3B-2A 评论保留 | ✓ 未修改 |
| stash 保护分支 | `backup/v021-original-ui-stash` = `cf7a4a0` | ✓ 未动 |
| 数据库 | 正式库 323,584 字节（mtime 2026-12-06T12:33:01）、业务线开发库 409,600 字节（2026-12-06T18:15:50）、仓库内 db.sqlite3 0 字节——开发前后 mtime/大小完全一致，未修改 | ✓ |
| 未跟踪资产 | `.handoff-backup-3B-1A-R1/`、`.workbuddy-ai/`、`docs/v0.3.0-round4/` 原样保留 | ✓ |

文档差异记录（F00）：定稿称 `dynamic_ledgers.py` 613 行，实际固定版本 662 行；全部行号引用经逐一核对一致，以实际源码为准（已记录于实施补充文档附注）。

## 2. 实施补充裁决

`docs/3B-2B-D1-implementation-notes.md`（随文档提交归档）记录 F01-A～F01-F 六项裁决：阶段 A 固定顺序与容器类型先于 len、提前容量异常用期间结束日、明细账「读取→计算→告警→响应容量」顺序修正（定稿 §13.1 描述有误，以补充文档为准）、父链校验先于深度检查且不宣称超深科目提前拒绝、frozen dataclass 非数据库级不可变且全账套 entries 省略不伪造、修订记录「学生路径」文字错误更正为「授权教师成功查询路径」。

## 3. 两阶段读取实际实现

`teaching/dynamic_ledgers.py`（新 Blob `0f6f2fcb5feaacff1cb7aa9bf5e2e2e99c89a3ce`，+351/−19）：

- `BookContext`：frozen dataclass（book/snapshot/period/chart/openings/opening_totals）。
- 阶段 A `load_book_context(actor, book_id, *, account_cap=None, depth_cap=None)`：授权→快照→期间→容器类型（非列表抛既有 `ledger_snapshot_damaged`「科目表不是列表。」）→科目数量（仅 cap 路径）→科目树→深度（仅 cap 路径，迭代 `_chart_depth`）→期初。容量错误 `params.end` 用期间结束日（F01-B）。
- 阶段 B `fetch_validated_vouchers(context, resolved_range, *, entries_account=None)`：单条 LEFT OUTER JOIN（实际 `LIMIT 22001` 哨兵不变）→容量→分组→全凭证校验。`entries_account=None` 时 counts 省略 `entries` 键（F01-E），不伪造。
- `check_ledger_capacity` 第三参改为可选 `account_code=None`；明细账路径 counts 结构与语义逐字段不变。
- 内部入口 `_read_direct_balances(actor, book_id, *, start_date, end_date)`：阶段 A（含暂定上限）→日期→阶段 B→直接核算→闭合保护。仅内部，非公开服务。
- 无 N+1：全账套路径单次 JOIN，禁止逐科目读取（测试断言 4 条 SELECT）。

## 4. 新旧接口对照（F07）

隔离环境：旧版 `git archive 513f170` 导出（Blob 核验 `1962e82`）与新版工作树，各自独立进程、独立内存库、同一探针脚本（`work/probe_compare.py`）。规范化策略：UUID→`<uuid>`、日期时间→`<ts>`；夹具金额/编号/日期确定。

**15 组场景全部零差异**（`f07-comparison.json`：`identical=true, diffs=0`），含完整成功响应、错误字段/code/params/消息及每场景 SQL 数量：

| 组 | 场景 | 双版本一致结果 |
| --- | --- | --- |
| 1 | 不存在科目+损坏凭证 | `account_not_found`（3 SELECT） |
| 2 | 科目表损坏+凭证容量超限 | `ledger_snapshot_damaged`（科目树先于容量） |
| 3 | 父级科目+损坏凭证 | `account_not_postable` |
| 4 | 日期错误+科目错误 | `date_invalid`（日期先于科目） |
| 5 | 有效科目+容量超限且损坏凭证 | `ledger_capacity_exceeded` scope=vouchers actual=2001 |
| 6 | 未授权+其他错误 | `PermissionDenied`（2 SELECT） |
| 7 | 非法科目参数类型 | `account_code_invalid` |
| 8 | 父级告警致响应超限（双版本同调低上限 600） | `ledger_capacity_exceeded` scope=response |
| 9 | 空账套 | 完整成功响应一致（4 SELECT） |
| 10 | 部分日期范围 | 完整成功响应一致 |
| 11 | 退回及重新提交 | create→reopen→resubmit 修订号 1→2，三次读取一致 |
| 12 | 不同账套相同科目编码 | 两账套响应一致（隔离） |
| 13 | 单科目 6000 条明细 | `ledger_capacity_exceeded` scope=entries actual=6000 |
| 14a/14b | 2001 科目宽表 / 深度 65 链 | 明细账正常返回（新增上限不影响旧服务） |

## 5. 科目数及深度容量（F04）

- 暂定常量 `MAX_GL_ACCOUNTS=2000`、`MAX_ACCOUNT_DEPTH=64`（根深度 0，64 接受、65 拒绝），仅作用于全账套路径。
- 错误：`ledger_capacity_exceeded`，scope=accounts/depth，params 含 limit/actual/end（期间结束日 ISO）/truncated=false/label（科目数量/科目层级）。
- 完整验证通过：1999/2000/2001 科目；深度 0/1/63/64/65；多根；未知父级/自引用/循环（`ledger_snapshot_damaged`）；容器非列表；科目超限且期间损坏（期间错误优先）；科目超限且树损坏（容量优先）；深度超限且期初损坏（深度优先）。
- 同一超限合法账套：全账套拒绝、明细账仍按原契约成功（测试 `test_new_caps_do_not_affect_account_ledger`）。
- 如实声明：科目数量检查发生在快照 JSON 已被 ORM 加载之后（F01-D/定稿 §14.2）。

## 6. 直接核算内部契约（F05）

`_calculate_direct_accounts(context, resolved_range, vouchers)`：单次遍历全部有效分录按科目累计整数分；全部科目（含零期初零发生额）进入结果；父级直接期初原样保留、父级发生额恒零、不分摊；开始日前分录入范围起始；开始日与结束日均包含；只读（输入不可变测试通过）、0 SQL、无浮点。每科目字段：opening_debit/credit/net、pre_start_net、range_opening_net、period_debit/credit、closing_net、side（由净额决定，不受 normal_side 影响）、closing_debit/credit。

## 7. 闭合检查及异常（F06）

`_verify_direct_closure` 十二项全检：逐科目恒等式（1–3）、拆分与方向一致（4）、四个全体借贷平衡（5–8）、末级+父级期初净额闭合（9）、与源凭证独立二次汇总核对本期及开始日前发生额（10–11）、消费完整性（12，独立重算总行数，不以已累计结果自证）。失败抛 `field=book`、`code=ledger_internal_inconsistency`，params：`scope="direct_accounting"`、`check`（首项失败名）、`failed_checks`（列表）、首个失败的 `account/expected/actual/difference`（原始整数分，不经 money 格式化，避免掩盖）。异常路径经篡改注入验证（closing/consumption/period/coverage 四类）。根节点递归汇总及闭合留待 I2。

## 8. 独立核算数据（F08/F09 复算基准）

`teaching/test_dynamic_general.py`（新 Blob `84dd2983af13ac737142aa756dede01c9b2a51ce`，38 项测试）复现设计案例：

- 主案例全期间：期初借/贷各 160.00，本期各 120.00，期末各 260.00 ✓
- 主案例 12-10~12-31：范围起始拆分借/贷各 260.00，本期各 20.00，期末各 260.00；1002 范围起始净额 110.00 ✓
- 案例 X（原始期初零、范围期初 50.00）✓；案例 Y（原始期初 80.00 被抵销、范围内六额全零）✓
- 案例 Z 直接余额借/贷各 100.00 ✓（根汇总 60.00 留待 I2）
- 另覆盖：六类科目、空账套全零、方向跨越与归零、同凭证同科目多行、同科目借贷并存、0.01/0.02 精确累计、大额精确、默认/部分/单日/边界日期、输入不可变、0 SQL 计算、同批数据与原明细账交叉核对（不变量 1–4，三种日期范围）、create_voucher 真实写入路径联动。

## 9. 实际 SQL（F09）

- 全账套成功路径 **4 条业务 SELECT**（教师组、账套及资源归属、内容快照、凭证联合查询），五类规模场景实测全部为 4（`f09-perf-output.json`）。
- 纯计算及闭合保护 **0 条** SQL（`test_calculation_and_closure_issue_no_sql`）。
- 明细账路径查询次数与旧版一致（F07 逐场景核对）。

## 10. 容量及性能（F09，独立内存库实测）

| 场景 | 分段合计 | 完整服务 | 峰值内存 | SELECT |
| --- | --- | --- | --- | --- |
| 空账套（2 科目） | 0.0053 s | 0.0026 s | 0.07 MiB | 4 |
| 典型（20 科目/50 凭证/200 行） | 0.0118 s | 0.0048 s | 0.41 MiB | 4 |
| 2000 科目/深度 10 | 0.0453 s | 0.0111 s | 3.59 MiB | 4 |
| 2000 科目/深度 64 | 0.0455 s | 0.0124 s | 3.60 MiB | 4 |
| 2000 凭证/20000 行 | 0.6635 s | 0.2657 s | 32.46 MiB | 4 |

- 分段：科目表校验 ≤0.0106 s、深度计算 ≤0.0034 s（实际最大深度 64 无性能问题，F01-D）、JOIN 读取 ≤0.5141 s、核算与闭合 ≤0.0237 s。
- 对照：同一 20000 行账套明细账路径因 entries=18000>5000 正确拒绝（scope=entries）；全账套路径不适用该限制，成功。
- **本结果仅为 I1 内部能力测量，不代表完整总账或试算平衡性能验收；最终容量阈值留待 I3。**

## 11. 全量及专项测试（F10）

| 套件 | 结果 | 耗时 | 退出码 |
| --- | --- | --- | --- |
| 旧明细账专项（134 项，零修改） | OK | 11.124 s | 0 |
| 新总账直接核算专项（38 项） | OK | 0.609 s | 0 |
| 全量 Django（376 项 = 338 + 38） | OK | 56.064 s | 0 |
| `manage.py check` | 通过 | — | 0 |
| `makemigrations --check --dry-run` | No changes detected | — | 0 |
| `py_compile`（两文件） | 通过 | — | 0 |
| `git diff --check` | 通过 | — | 0 |

日志：`f10-ledger134.log`、`f10-general38.log`、`f10-full-final.log`、`f10-check.log`、`f10-makemigrations.log`、`f10-exitcodes.txt`。既有测试未删除、未跳过、未弱化。

## 12. Git 提交、树及父提交

| 提交 | SHA | 树 | 父 | 内容 |
| --- | --- | --- | --- | --- |
| 源码 | `58f425cae2c8ac7d791b9bc2dbafe07390ed957d` | `09c450486a73fa6e305a308a2698eab5d6358b71` | `513f170` | `feat: extract shared ledger reads and calculate direct account balances`（dynamic_ledgers.py + test_dynamic_general.py，+1036/−19） |
| 设计归档 | `b73c12f0eba4984f8c0f202f88c7f3bb6cff109a` | `06c4ea7d054918502f64c39244fac04296777415` | `58f425c` | 最终设计、修订记录、实施补充说明（副本哈希与已审核值一致） |
| 开发报告 | 见下方说明 | — | `b73c12f` | 本报告及证据清单副本（另行提交） |

产品文件限定核验：`teaching/dynamic_ledgers.py`、`teaching/test_dynamic_general.py`；`teaching/test_dynamic_ledgers.py` 保持原样（Blob `7c1243d...` 开发后复核一致）。未推送 Gogs。

## 13. 原明细账测试 Blob

`teaching/test_dynamic_ledgers.py` = `7c1243d4302b019915f956a7ca92d4e381f7013b`（与固定基线一致，未修改）。

## 14. 历史证据及资产保护

- 原 D1、D1-R1 文件、14 条设计证据清单及原始证据全部保留未动（开工 14/14 核验）。
- stash 保护分支 `cf7a4a0` 未动；三个历史 stash 对象仍可达。
- 正式库、业务线开发库、仓库内 db.sqlite3 大小与 mtime 开发前后一致。
- 未跟踪资产三项原样；未删除任何历史证据。
- 本证据目录中 `work/old/`（旧版源码导出）与 `*.tar` 为对照用工作副本，其身份由提交 `513f170` 保证，不列入清单逐文件哈希（清单覆盖全部脚本、日志、JSON 输出与报告）。

## 15. I2 输入契约及遗留问题

**I2 可直接使用的内部契约**：
- `load_book_context` / `fetch_validated_vouchers` / `_calculate_direct_accounts`（返回每科目整数分直接值）/ `_verify_direct_closure` / `_read_direct_balances`（阶段 A 含暂定上限 → 闭合保护，返回 book/range/counts/direct）。
- 直接值字段：opening_debit/credit/net、pre_start_net、range_opening_net、period_debit/credit、closing_net、side、closing_debit/credit。
- I2 待实现：拓扑迭代汇总（父索引/indeg/队列/单次消费，设计 §5.2）、根节点闭合、`read_general_ledger` 公开服务及响应容量保护（严格序列化契约：无 default=str、allow_nan=False、separators=(",", ":")、UTF-8）。

**遗留问题**：
1. `MAX_GL_ACCOUNTS`/`MAX_ACCOUNT_DEPTH`/`MAX_GL_RESPONSE_BYTES` 为暂定值，I3 性能审核确认。
2. 快照 JSON 已被 ORM 加载后才做科目数检查；响应字节限制在组装后生效——不宣称所有输入读取完全有界。
3. `ledger_chart` O(A·D) 父链校验先于深度检查；如需优化应单独提交建议（未改动已发布校验器）。
4. 试算平衡期初拆分口径（R02）在 I3 实现；本阶段直接核算层保留原始期初与范围起始净额。
5. SQLite ORM 量化掩盖、非 SQLite 兼容性、HTTP 接线等既有技术债不变。
