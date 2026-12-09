# 3B-2A-I3 开发报告：动态明细账完整契约、容量与并发保护

- 日期：2026-12-09
- 阶段：3B-2A-I3（F00–F12）
- 业务分支：`feature/v0.3.0-resource-center`
- I2 实际基线：`f3c408ea2871f00f618db1ad05255b7ff8560a83`（树 `b9bc57ef9b27f48acf84e5e71b5bc16cf344a495`）
- I3 代码提交：`fae5f52ea8948671763941051ca12b8cdfaff29a`（树 `56fb61bb9ed4f7dbf364606a432009aaec95bb12`，父 `f3c408e`）
- 报告提交：仅新增本文档，完整 SHA/树/父见证据目录 `commits.txt`
- 交付状态：I3 自测通过，等待人工审核；未接入 HTTP 或页面
- 证据目录：`E:/software/kuaiji/3B-2A-I3-evidence/`
- 契约依据：D1-final §3.4、§3.5、§6、§7.2、§9.5、§10；D1-R2 §4.2、§7

## 一、实际 I2 基线

| 项 | 实测值 |
| --- | --- |
| 开工 HEAD / 树 | `f3c408e` / `b9bc57e` |
| I2 代码提交 | `36c1495`（树 `daac4c5`） |
| I2 代码后变化 | 仅 `docs/3B-2A-I2-development-report.md`（`git diff 36c1495..f3c408e`） |
| I2 报告 blob SHA256 | `85c0e25c5eacfe6a1fe8c1226fb946394e1f16cd840ab500e1282e05617c1201` |
| I2 证据副本 SHA256 | 同上，逐字节一致（无换行符差异） |
| Gogs 业务分支 | `12968fa`（I1/I2/I3 本地提交均未外推） |
| UI / master | `f5354ed` / `e4d12c8`，未变 |
| stash | `backup/v021-original-ui-stash` = `cf7a4a0`，三父对象完好 |
| 未跟踪资产 | `.handoff-backup-3B-1A-R1/`、`.workbuddy-ai/`、`docs/v0.3.0-round4/`，未改动 |
| 数据库 | 测试与探针仅用内存/临时文件测试库；未读写开发库与正式库 |

未发现未审核的产品源码变化或证据缺失。

## 二、完整服务调用流程

```text
read_account_ledger(actor, book_id, account_code, start_date=None, end_date=None)
  ├─ 1. read_ledger_source：授权 → 快照 → 期间 → 日期 → 科目 → 有界读取 → 容量 → 完整性（4 条 SELECT）
  ├─ 2. _calculate_account_ledger(source)：纯计算，0 SQL
  ├─ 3. ledger_warnings(source)：结构化告警，0 SQL
  ├─ 4. check_response_size(result)：真实 UTF-8 字节数检查，0 SQL
  └─ 5. 返回完整 dict（9 个顶层字段）
```

- 成功路径恒为 4 条业务 SELECT，其中 1 条 `LEFT OUTER JOIN`、末条 `LIMIT 22001`。
- 告警与容量检查不重读数据库、不修改 `source`，也不改变任何核算数值。
- 未新增视图、路由、模板或 HTTP 序列化层。

## 三、warnings 契约

- 无父级直接期初：`warnings == []`。
- 存在父级直接期初：恰好一条 `parent_opening_balance_unallocated`：

```json
{
  "code": "parent_opening_balance_unallocated",
  "accounts": [
    {"code": "1000", "debit": "100.00", "credit": "0.00", "net": "100.00", "side": "debit"},
    {"code": "1001", "debit": "50.00", "credit": "0.00", "net": "50.00", "side": "debit"}
  ],
  "total": {"debit": "150.00", "credit": "0.00"},
  "message": "父级科目期初余额未计入末级明细账；汇总核算将在 3B-2B 提供。"
}
```

| 规则 | 实现与证据 |
| --- | --- |
| 码点序 | `accounts` 按科目编码排序（`test_multiple_roots_and_reverse_sides_are_ordered_by_code_point`） |
| 多根与多级 | 任意被引用为父级的科目均纳入；三层层级实测两个父级 |
| 实际借贷与方向 | 逐项保留借、贷、净额与实际方向；反向期初显示 `credit` |
| 合计 | `total.debit/credit` 分别累加原始借方、贷方 |
| 净额为零仍告警 | 父级一借一贷净额为 0 时仍返回告警 |
| 与日期无关 | 默认区间与空明细区间返回同一告警 |
| 不改变数值 | 去掉 `warnings` 后与 I2 内部计算结果逐字段相等 |
| 无写入 | 读取前后凭证、分录、快照行完全一致 |
| 溢出保护 | 告警逐项与合计均走 `serialize_cents`，超限 `ledger_overflow` |
| 显式零金额行 | 初始化后的 0/0 父级期初不产生告警（与 `parent_openings` 既有过滤一致） |
| 不实现汇总 | 仅告警，不提供父级汇总或分摊 |

## 四、响应体序列化与容量保护

- 口径与项目现有 `check_payload_size` 一致：`json.dumps(result, default=str, ensure_ascii=False)`，默认分隔符，UTF-8 编码后取 `len(bytes)`。
- 中文、多字节字符、引号/反斜杠/换行等 JSON 转义均按实际字节计数；测试证明字节数大于字符数时仍以字节判定。
- 上限 `MAX_LEDGER_RESPONSE_BYTES = 8 * 1024 * 1024`；等于上限允许，大于上限整次拒绝。
- 超限抛字段内部 `ValidationError`：

```json
{
  "field": "book",
  "code": "ledger_capacity_exceeded",
  "message": "响应体 1094 字节超过上限 1093 字节（end=2026-12-31）。",
  "params": {"scope": "response", "limit": 1093, "actual": 1094,
             "end": "2026-12-31", "truncated": false, "label": "响应体"}
}
```

- 不裁剪 warnings、不删减明细、不部分返回；告警字节计入容量。
- 8 MiB 是本服务约定的**序列化容量**；未来 HTTP 接入必须使用同一口径（或另行验证真实响应字节），不能以字符数或压缩前长度替代。

## 五、金额与错误码

所有对外的金额均经 `serialize_cents` 校验 `abs(cents) <= 10**19 - 1`：原始期初借贷与净额、范围起始、明细借贷、逐笔余额、本期合计、期末、告警逐项与合计。超限字段为 `book`、代码 `ledger_overflow`、`params={limit, actual}`。

约定错误码实测：`book_snapshot_missing`、`ledger_snapshot_damaged`、`date_invalid`、`date_out_of_period`、`date_range_invalid`、`account_code_invalid`、`account_not_found`、`account_not_postable`、`ledger_damaged_voucher`、`ledger_unbalanced_voucher`、`ledger_capacity_exceeded`（`scope` 为 `vouchers`/`lines`/`entries`/`response`）。全部按字段内部 `code` 断言，不以中文消息判断。

未使用浮点；`money` 不产生 `-0.00`；无静默舍入或截断。

## 六、真实容量边界

全部在隔离数据库中以真实行构造，未下调常量；仅响应体边界按设计允许的下调常量方式验证。

| 维度 | 构造 | 观测 |
| --- | --- | --- |
| 凭证 1999 / 2000 | 每张 2 行 | 接受，明细 1999 / 2000 |
| 凭证 2001 | 每张 2 行 | 拒绝 `scope=vouchers`，limit 2000，actual 2001，`truncated=false` |
| 分录 19999 / 20000 | 2000 张 × 10 行（末张 9/10 行） | 接受，明细 2000 |
| 分录 20001 | 1999×10 + 1×11 | 拒绝 `scope=lines`，actual 20001，`truncated=false` |
| 明细 4999 / 5000 | 1000 张 × 5 明细 | 接受，`entry_count` 与明细一致 |
| 明细 5001 | 1000×5 + 1×1 | 拒绝 `scope=entries`，actual 5001 |
| 联合哨兵（分录） | 11001 张 × 2 行 = 22002 行 | 读取 22001 行即拒绝，`scope=lines`，actual 22001，`truncated=true` |
| 联合哨兵（凭证） | 22001 张零分录凭证 | `scope=vouchers`，actual 22001，`truncated=true` |
| 占位行 | 2 张零分录 + 999 张正常 | 容量放行（rows 2000、lines 1998），进入完整性校验报 `ledger_damaged_voucher` |
| 响应等值/超限 | 以实际字节为界 | 等于允许；少 1 字节拒绝；`scope=response` |
| 告警导致超限 | 有/无 warnings 的字节差为界 | 有告警时拒绝，无告警时等于上限通过 |
| 多字节/转义 | 中文与引号反斜杠换行 | 按 UTF-8 字节计数，超限拒绝 |

所有超限路径均验证错误码、`params` 与凭证/分录行数不变。

**8 MiB 可达性**：合法上限规模（5000 明细、1000 张凭证）的完整响应为 **1 358 505 字节**（约 1.30 MiB），20000 行场景为 546 254 字节。按现有容量契约无法用合法业务数据达到 8 MiB，因此等值/超限路径通过下调常量验证，属于人工边界测试，未虚构数据。

## 七、生命周期核算结果

同一凭证依次经历前七个阶段；放弃草稿、请求键重放与新键创建在独立场景中验证：

| 阶段 | revision | 明细 | 期末 |
| --- | --- | --- | --- |
| 创建草稿 | 0 | 0 | 1000.00 |
| 草稿编辑（150） | 1 | 0 | 1000.00 |
| 晋升 ready | 2 | 1 | 1150.00 |
| 有效修改（250） | 3 | 1 | 1250.00 |
| 显式退回 | 4 | 0 | 1000.00 |
| 退回后编辑（300） | 5 | 0 | 1000.00 |
| 重新提交 | 6 | 1 | 1300.00 |
| 放弃草稿 | 0 | 0 | 1000.00 |
| 丢弃请求键重放 | — | 拒绝 `VoucherDiscarded` | — |
| 新请求键创建 | 0 | 1 | 1100.00 |

每一步均核对原始期初、范围起始、明细数、revision、借贷合计、逐笔余额、期末与 `warnings=[]`；读取前后凭证、分录、快照与会话均未变化。

## 八、并发版本实测

真实线程 + 独立连接 + 明确同步点：

| 场景 | 预期 | 实测 |
| --- | --- | --- |
| 修改在读取前提交 | revision 1、777.00、期末 1977.00 | 一致 |
| 修改在读取后、计算前提交 | 在途为旧版 revision 0/100.00/1300.00；下一次 2199.00 | 一致 |
| 退回在读取前提交 | 仅 DZ-2，期末 1200.00 | 一致 |
| 退回在读取后提交 | 在途保留 DZ-1+DZ-2/1300.00；下一次仅 DZ-2 | 一致 |
| 退回后重新晋升 | revision 2、期末 1550.00 | 一致 |
| 两个并发读者 | 结果完全相同，明细 2 | 一致 |
| 两个账套同科目编码 | 1300.00 / 1050.00，互不串账 | 一致 |
| 读取期间撤销教师组 | 在途成功 1300.00；下一次 `PermissionDenied` | 一致 |
| 读取期间停用账号 | 在途成功 1300.00；下一次 `PermissionDenied` | 一致 |

未出现旧表头配新分录、同一凭证新旧修订混用、退回凭证部分参与、合计与逐笔不一致或期末与合计不一致。教师组与归属在语句 1/2 固定；停用后的下一次请求使用重新读取的用户对象。未宣称跨语句全局快照或 SQLite 以外后端的一致性。

## 九、综合性能

环境：Python 3.10.6、Django 5.2.20、SQLite；预热后重复 5 次取中位数；内存在独立一次执行中测量；完整服务含告警与容量检查。

| 场景 | 凭证 | 分录 | 明细 | 读取 ms | 计算 ms | 告警+容量 ms | 完整 ms | 响应字节 | 峰值 KB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 空账套 | 0 | 0 | 0 | 2.2 | 0.0 | 0.0 | 2.1 | 712 | 34 |
| 100 张 | 100 | 200 | 100 | 5.1 | 0.2 | 0.3 | 5.3 | 27 499 | 472 |
| 1000 张 / 2000 行 | 1000 | 2000 | 1000 | 26.9 | 2.8 | 2.7 | 32.8 | 270 505 | 4 799 |
| 2000 张 | 2000 | 4000 | 2000 | 52.7 | 6.2 | 5.6 | 79.7 | 542 505 | 9 603 |
| 20000 行 | 2000 | 20000 | 2000 | 265.7 | 7.4 | 5.9 | 294.2 | 546 254 | 40 291 |
| 5000 明细 | 1000 | 10000 | 5000 | 118.4 | 15.2 | 13.1 | 161.4 | 1 358 505 | 20 289 |
| 100 个父级告警 | 0 | 0 | 0 | 2.8 | 0.0 | 0.3 | 3.0 | 9 420 | 292 |

- 语句数恒为 4；计算、告警、容量检查 0 SQL。
- 完整服务的 min/median/max 全部记录于 `perf.json`；例如 20000 行为 285.3 / 294.2 / 316.5 ms。
- 文件库（临时 SQLite 文件）与内存库差异在噪声范围内（完整服务中位数：20000 行 299.5 ms、5000 明细 165.5 ms），见 `perf-file.json`。
- 单次运行不代表生产并发性能；本轮未做压力并发与多用户混合负载。

## 十、测试结果

| 检查 | 结果 |
| --- | --- |
| 明细账专项 | **134 项通过**（87 项 I2 + 47 项新增，11–13 s） |
| 全量 Django | **338 项通过**（291 基线 + 47 新增，59.3 s） |
| `manage.py check` | 0 issues |
| `makemigrations --check --dry-run` | No changes detected |
| `py_compile` | 通过 |
| `git diff --check` | 通过 |

原始输出：`full-test-output.txt`、`checks.txt`。未删除、跳过或弱化既有 87 项明细账测试与 204 项业务测试。

新增 47 项分布：告警 8、服务契约 5、响应容量 6、真实容量 6、生命周期 3、并发 9、损坏数据与优先级 10。

## 十一、容量阈值最终建议

| 常量 | 现值 | 建议 | 依据 |
| --- | --- | --- | --- |
| `MAX_LEDGER_VOUCHERS` | 2000 | 保持 | 2000 张完整服务 79.7 ms，2001 张确定拒绝 |
| `MAX_LEDGER_LINES` | 20000 | 保持 | 20000 行 294 ms、峰值约 40 MB，20001 行拒绝 |
| `MAX_LEDGER_ENTRIES` | 5000 | 保持 | 5000 明细响应 1.30 MiB、161 ms，5001 拒绝 |
| `MAX_LEDGER_RESPONSE_BYTES` | 8 MiB | 保持 | 合法上限响应仅约 1.30 MiB，8 MiB 留有充足余量 |

未调整常量，无需额外审核；若未来放宽，须先复核响应体与延迟。

## 十二、提交、证据与哈希

| 提交 | 内容 | 树 | 父 |
| --- | --- | --- | --- |
| `fae5f52ea8948671763941051ca12b8cdfaff29a` | `feat: complete dynamic account ledger service and guards`（2 文件，+977/−11） | `56fb61bb9ed4f7dbf364606a432009aaec95bb12` | `f3c408e` |
| 报告提交 | 仅新增本文档 | 见 `commits.txt` | `fae5f52` |

变更：`teaching/dynamic_ledgers.py` +80/−7；`teaching/test_dynamic_ledgers.py` +897/−4。无迁移、无模型、无凭证服务、无视图变更。

证据目录包含 `probe.py`、`perf.json`、`perf-file.json`、`contract.json`、`concurrency.json`、`sql-log.txt`、`sql-log-file.txt`、`full-test-output.txt`、`checks.txt`、`commits.txt`、`repo-blobs.txt`、本报告副本与 `evidence-manifest.sha256`（不含自身）。

哈希口径：`core.autocrlf=true`，仓库 blob 为 LF，工作区可能为 CRLF；`repo-blobs.txt` 记 blob 哈希，`evidence-manifest.sha256` 记证据文件实际字节哈希，两者不混用。报告自身哈希登记在外部清单，不写入正文。I1、I2 证据目录均保留未改。

## 十三、遗留风险

1. 仅 SQLite 验收；PostgreSQL/MySQL 的排序规则、隔离与并发未验证。
2. 20000 行场景完整服务约 294 ms，线性增长；更大规模需 I4 或另行压测。
3. 8 MiB 是服务层序列化口径，未验证 HTTP 层压缩、分块或代理开销。
4. 告警条数随父级科目数增长，当前由快照科目数间接限制；响应体保护兜底，但未单独设告警条数上限。
5. SQLite `DecimalField` 读取可能量化到两位小数，分位以下原始异常可能被 ORM 掩盖。
6. 不承诺跨语句全局快照，也不把查询包装成事务。
7. 服务层未接入 HTTP/页面；`read_account_ledger` 的调用方尚未存在。

## 十四、独立验收条件

具备独立验收条件：完整契约、告警、容量与并发保护均在隔离库以真实数据验证，成功路径 SQL 数量固定，错误码与 `params` 可机器断言。验收时须接受第十三节的 SQLite 与 HTTP 层限制；若要求生产数据库或 HTTP 字节级验收，需另立阶段。
