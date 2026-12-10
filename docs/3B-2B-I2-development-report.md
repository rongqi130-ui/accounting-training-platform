# 3B-2B-I2 迭代层级汇总及动态总分类账开发报告

- 日期：2026-12-10
- 阶段：V0.3.0 第五轮业务开发 · 3B-2B-I2
- 范围：科目树拓扑式迭代汇总、直接值与汇总值契约、层级闭合保护、`read_general_ledger`、严格序列化与响应容量
- 不在本阶段：公开 `read_trial_balance`、HTTP/页面/导出、模型与迁移变更、I3 综合性能验收

## 一、固定开发基线

| 项目 | 值 |
| --- | --- |
| 业务工作目录 | `E:/software/kuaiji/v030-resource-center` |
| 业务分支 | `feature/v0.3.0-resource-center` |
| 开工实际 HEAD | `034cc07a8a3edd372be66814aa9d739c3faf7714` |
| 开工 HEAD 提交树 | `394f269d3ced5b2f5d90eb651407ac8a3225e32d` |
| I1 已审核源码提交 | `58f425cae2c8ac7d791b9bc2dbafe07390ed957d`（树 `09c450486a73fa6e305a308a2698eab5d6358b71`） |
| I1 设计归档提交 | `b73c12f0eba4984f8c0f202f88c7f3bb6cff109a`（树 `06c4ea7d054918502f64c39244fac04296777415`） |
| Gogs 业务分支 | `513f17034f7b66bbc98f3085a98d8011ebc4d073` |
| Gogs UI 分支 | `f5354ed228bdfef038ba521b91f09b0072c7ca2a` |
| Gogs master | `e4d12c8bce968db5e9a40a20929aae2654ae84b6` |
| Wiki | `d54b70d071684056ccd5e08425a5418aedae235f` |
| 工单 #21 | 保持开放（本轮只读，未评论、未改标签） |

`58f425c..034cc07` 仅 5 个新增文档：`3B-2B-D1-final-design.md`、`3B-2B-D1-implementation-notes.md`、`3B-2B-D1-revision-log.md`、`3B-2B-I1-development-report.md`、`3B-2B-I1-evidence-manifest.sha256`，无源码改动。

I1 证据核验：报告 SHA256 `0b7081cd…06e4f`、清单 SHA256 `a5bfdf93…baed` 与任务书一致；清单 22 条逐文件重算全部通过（`ok=22 bad=0`，见 `work/verify_i1_manifest.py`）。

### 1.1 I1 初次测试失败与修复（无测试弱化）

`f08-first-run.log` 记录 `FAILED (failures=1, errors=5)`：

1. `_capacity_count() missing 1 required keyword-only argument: 'noun'`（3 处）——实现签名缺参，已补齐 `noun` 并统一消息。
2. `KeyError: 'accounts'`（2 处）——`_read_direct_balances` 的 `counts` 当时只有 rows/vouchers/lines；I2 的 `read_general_ledger` 按 §6.2 补 `accounts`，断言改为面向公开接口，未删除任何断言语义。
3. `test_tampered_period_breaks_balance` 缺 `difference`——闭合参数补 `difference` 后通过。

`f08-second-run.log` 为 38 项全通过。原明细账测试文件 Blob 全程保持 `7c1243d4302b019915f956a7ca92d4e381f7013b`。

## 二、F01 I1 补充核查

### 2.1 F01-A 逐科目源数据反证

I1 的二次汇总已按科目比较五个基础量，但**期初部分仍取自 `context.openings`，与产品路径同源**：两个科目等额互换时，总额、借贷平衡与逐科目恒等式全部自洽，缺陷不可见。本轮补齐两点（均不改变正常核算结果）：

1. `_verify_direct_closure` 改为从 `context.snapshot.opening_balances` 原始行重新解析每科目期初（`opening_source`），与 `direct.opening_debit/credit` 逐分比较。
2. 凭证清单与 JOIN 派生计数对账（`voucher_count`、`line_count`），并检查凭证 id 无重复（`voucher_identity`）。否则整张凭证在 `vouchers` 中被漏掉或重复时，二次汇总会同样漏掉/重复，`consumed == total_lines` 仍然成立。

新增 5 项反证测试（`DirectSourceGuardTests`），逐一证明可识别：

| 反证场景 | 检查项 | 结果 |
| --- | --- | --- |
| 两科目期初等额互换（总额不变） | `opening_source` | 拒绝 |
| 整张平衡凭证重复累计 | `voucher_count` / `line_count` / `voucher_identity` | 拒绝 |
| 漏计一张完整平衡凭证 | `voucher_count` / `line_count` | 拒绝 |
| 同额分录错归其他科目（总额与平衡不变） | `source_identity` | 拒绝 |
| 漏计开始日前分录（恒等式同步篡改） | `source_identity` | 拒绝 |

### 2.2 F01-B 同一份账套上下文

`_direct_book_state` 一次返回 `(context, resolved, counts, direct, consumed)`：科目树、属性、深度与直接核算结果来自同一次已授权读取，I2 汇总不再查询快照。`_read_direct_balances` 保留为薄投影，公开 `read_account_ledger` 契约与 SQL 数量不变。

### 2.3 F01-C 对照规范化

I1 的对照脚本未随证据保留（仅存 `f07-comparison.json`：15 场景、`identical=true`、`diffs=[]`），无法复核其标识处理。本轮重做精确对照（`work/i2_compare.py`）：

- 逐科目 6 个金额字段 × 9 个末级科目 × 3 个范围 = **90 项**，不一致 0。
- 分录身份一一映射：凭证 UUID、编号、业务日期、修订号、分录位置、借贷金额共 **10 组**（全期间 10、部分范围 8、单日 4），不一致 0；UUID 不做常量归一化，另记录每范围去重 id 数与指纹（如全期间 5 个 id，指纹 `fda2fe2712f8af61`）。
- 错误参数：`date_invalid`、`date_out_of_period`（前/后）、`date_range_invalid` 四类，新旧路径 `field/code/params` 完全一致，不一致 0。

## 三、F02 层级汇总实现

`_calculate_aggregate_accounts(context, direct)` 为纯计算，拓扑式迭代：

1. 由 `parent` 建立 `children` 索引；
2. `indeg[code] = len(children[code])`；
3. 迭代记忆化计算 `depth`（根为 0，O(A)，无递归）；
4. 无子节点者入队；
5. 出队即完成，五个累计量一次性加给直接父节点，父 `indeg -= 1`，归零入队；
6. `processed == len(accounts)` 由闭合检查验证（循环已在 `ledger_chart` 拒绝，此处为不可达断言）。

复杂度如实记录：`ledger_chart` 父链校验 O(A·D) 不变；汇总核心 O(A)；输出排序 O(A log A)。全程无 Python 递归帧，深度 64 实测通过、65 拒绝。

## 四、直接值与汇总值契约（F03）

五个基础量全程整数分：原始期初净额、范围起始净额、本期借方、本期贷方、期末净额。父级自身直接期初进入自身累计值，**不分摊**给子级；汇总余额在累计后由净额拆分，不累加子级已拆分的借贷余额，也不按 `normal_side` 强制方向。

案例 Z 实测：`L1` 借 100.00、`L2` 贷 40.00、`R2` 贷 60.00，`A.aggregate.opening = {debit 60.00, credit 0.00, net 60.00}`，而直接口径借贷各 100.00；根汇总借 60.00 = 贷 60.00。两口径净额均闭合、规模不同，未混淆。

## 五、根节点闭合保护（F04）

`_verify_aggregate_closure` 共 12 项：逐节点重算（自身 direct + 直接子节点 aggregate）、逐节点恒等式、拆向一致、全部节点已处理、每非根恰贡献一次、贡献总数、根原始期初/范围期初/期末净额为零、根发生额等于全体直接发生额、根净额与直接净额一致、末级期末净额加父级直接期初净额为零。

失败统一 `field=book`、`code=ledger_internal_inconsistency`、`params.scope="aggregation"`，附 `check`、`failed_checks`、`account/field/expected/actual/difference`。金额参数保持整数分，不因序列化或溢出掩盖原始差额。6 项注入测试（节点汇总、根发生额、根期初、漏处理、贡献多计、溢出）均按预期拒绝，正常数据通过。

## 六、完整总账服务（F05/F06）

`read_general_ledger(actor, book_id, *, start_date=None, end_date=None)` 顺序固定：授权读取 → 直接核算 → 直接闭合 → 拓扑汇总 → 层级闭合 → 响应组装 → 严格序列化与容量检查。成功路径 **4 条业务 SELECT**，纯计算/汇总/闭合/组装/序列化 **0 条 SQL**，无写操作，不逐科目调用明细账，未实现 `read_trial_balance`。

响应顶层 `book / range / accounts / warnings / closure / counts`；每科目 11 个字段，`direct` 与 `aggregate` 各含 `opening / range_opening / period / closing`；全部科目返回（含全零），按码点排序，根 `parent_code=null`、`depth=0`，仅末级 `postable=true`，`warnings=[]`。

与设计示例逐字节对照（仅归一化随机账套 id）：

| 示例 | 结果 | 字节 |
| --- | --- | --- |
| 01 三级树总账（全期间） | 完全一致 | 5427 |
| 04 父级余额抵消（总账） | 完全一致 | 3243 |
| 05a 空账套总账 | 完全一致 | 1832 |
| 部分范围（2026-12-10 起） | 独立参考一致 | 5419 |

## 七、严格序列化与容量（F07）

`strict_response_body` 使用 `json.dumps(..., ensure_ascii=False, allow_nan=False, separators=(",", ":"))` 后 UTF-8 编码，不使用 `default=str`；传入 `date`/`Decimal` 直接 `TypeError`。所有金额经 `serialize_cents`，上限 `MAX_LEDGER_CENTS = 10**19-1`，溢出 `ledger_overflow` 整次拒绝，不截断、无负零。

响应上限 `MAX_GL_RESPONSE_BYTES = 8 MiB`（暂定）。容量错误 `scope=response`、`limit`、`actual`（实际 UTF-8 字节）、`end`、`truncated=false`、`label=响应体`。实测等值接受、`actual-1` 拒绝。原明细账序列化与容量口径未改动。

## 八、F09 手算案例与独立参考核算

独立参考实现按「后代入祖先链」累计（与产品拓扑队列算法不同），逐科目核对 `direct` 与 `aggregate` 全部金额字段。主案例期末直接净额 1000=100.00、1001=50.00、1002=90.00、2000=0.00、2202=20.00、4000=0.00、4001=−260.00；汇总净额 1000=240.00、1001=140.00、2000=20.00、4000=−260.00，根净额和 0。四场景（全期间、部分范围、案例 Z、空账套）参考核算 **0 处不一致**。

实际 JSON 见 `f09-examples.json`，严格序列化文本见 `f09-serialized.jsonl`。

## 九、权限与生命周期（F08-F 组）

教师组 + 账套归属双重路径复用 `load_book`/`ready_books`，学生、匿名、其他教师、不存在的账套均 `PermissionDenied`。`ready` 修改后重算、退回后从汇总移除、重新提交后按最新内容重算；不同账套同科目编码互不影响。真实并发（写线程修改凭证 + 读线程连续 20 次读取）观察值仅 `{100.00, 150.00}`，未出现跨版本混用，且每次 `aggregate.period` 与 `direct.period` 一致、闭合全为 true。完整并发矩阵留待 I3。

## 十、SQL 与性能（F10）

独立内存库，预热后重复 5 次取最小值；峰值内存单独用 tracemalloc 测量（与计时分开，避免放大耗时）。

| 场景 | 科目 | 深度 | 凭证 | 分录 | 读取+直接 | 汇总 | 闭合 | 组装 | 序列化 | 完整服务(min/max) | 响应字节 | 峰值 | SELECT |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 空账套 | 2 | 0 | 0 | 0 | 0.002 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.003 / 0.003 | 1,832 | 0.04 MiB | 4 |
| 典型 | 20 | 1 | 50 | 200 | 0.005 | 0.0001 | 0.0001 | 0.0002 | 0.0002 | 0.006 / 0.007 | 14,645 | 0.37 MiB | 4 |
| 大科目树 | 2000 | 10 | 0 | 0 | 0.018 | 0.0037 | 0.0056 | 0.0289 | 0.0246 | 0.086 / 0.158 | 1,409,309 | 17.74 MiB | 4 |
| 深树 | 2000 | 64 | 0 | 0 | 0.013 | 0.0027 | 0.0046 | 0.0222 | 0.0231 | 0.067 / 0.090 | 1,409,417 | 17.73 MiB | 4 |
| 容量边界凭证 | 3 | 1 | 2000 | 20000 | 0.266 | 0.0000 | 0.0000 | 0.0001 | 0.0001 | 0.279 / 0.337 | 2,595 | 32.61 MiB | 4 |
| 组合 | 2000 | 10 | 2000 | 20000 | 0.298 | 0.0031 | 0.0046 | 0.0226 | 0.0277 | 0.342 / 0.374 | 1,409,368 | 36.05 MiB | 4 |

（时间单位秒。）对照 I3 暂定目标：典型 <100 ms、容量边界读取+核算 <2 s、大科目树汇总 <50 ms，均满足；最大合法响应 1.41 MB，未达到 8 MiB，容量边界用实际检查函数人工验证（等值接受、超限拒绝），**不声称已完成 I3 性能验收**。

## 十一、全量及专项测试（F11）

| 项目 | 数量 | 结果 | 日志 |
| --- | --- | --- | --- |
| 总账专项 | 75（I1 38 + I2 37） | OK | `f11-general.log` |
| 原明细账专项 | 134 | OK | `f11-ledger.log` |
| 全量 Django | 413（基线 376 + 37） | OK，58 s | `f11-full.log` |

I2 新增 37 项分布：主案例 4、层级结构 5、金额契约 3、防重复累计 3、服务契约 5、层级闭合 8、权限生命周期 3、并发 1、源数据反证 5。

工程检查：`manage.py check` 无问题；`makemigrations --check --dry-run` 无变更；`py_compile` 通过；`git diff --check` 通过。见 `f11-checks.log`。

## 十二、交付提交

| 项目 | 值 |
| --- | --- |
| 源码提交 | `373b6cb26069848e5f104f3dd382355511f0a7dd` |
| 提交树 | `d37604ed43fe7b6137d1182ea733d36fd4ea8e8a` |
| 父提交 | `034cc07a8a3edd372be66814aa9d739c3faf7714` |
| 改动文件 | `teaching/dynamic_ledgers.py`、`teaching/test_dynamic_general.py` |
| 原明细账测试 Blob | `7c1243d4302b019915f956a7ca92d4e381f7013b`（未变） |

未推送 Gogs，未关闭 #21，未改 UI 分支或 master。

## 十三、历史资产保护

- 正式库 `v030-resource-center/db.sqlite3` 仍为 0 字节（`e3b0c442…`），大小/mtime 与 I1 基线一致；`v030-dev-env/business/db.sqlite3`（409600 字节，2026-12-06 18:15:50）与 `accounting-training-platform/db.sqlite3`（323584 字节，2026-12-06 12:33:01）均未改动。
- `stash@{0}`（V0.2.1 遗留）保留；未清理工作树、未删证据。
- 业务工作树未跟踪项 `.handoff-backup-3B-1A-R1/`、`.workbuddy-ai/`、`docs/v0.3.0-round4/` 原样保留，未纳入提交。
- I1 证据目录 22 个文件全部校验通过，未修改。

## 十四、I3 输入契约与遗留问题

1. **I3 输入**：`read_general_ledger` 响应可直接作为试算平衡的数据源；`_direct_book_state` 已返回同一份 `context/resolved/counts/direct/consumed`，试算平衡不应再查询快照。
2. `_verify_direct_closure` 新增可选参数 `counts`（内部函数，默认 `None` 保持旧调用兼容）；I3 若复用应传入。
3. `MAX_GL_ACCOUNTS=2000`、`MAX_ACCOUNT_DEPTH=64`、`MAX_GL_RESPONSE_BYTES=8 MiB` 仍为暂定值，待 I3 实测确认。
4. 性能仅在 SQLite（内存库）实测；PostgreSQL、长期并发、容量压力未验证。
5. 响应容量限制在组装完成后生效，组装期峰值内存不受该常量约束（已如实记录，不宣称完全有界）。
6. 本地 `origin` 指向本地中转仓库（`12968fa`），与 Gogs 业务分支 `513f170` 不一致；I1/I2 提交均未推送，属预期状态，推送时机由人工决定。
