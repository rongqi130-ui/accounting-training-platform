# 3B-2A 动态明细账整体独立验收报告

- 验收对象：3B-2A 动态明细账 I1、I2、I3 完整实现（固定代码提交 `fae5f52`）
- 验收日期：2026-12-10
- 验收性质：只读源码审查、隔离测试、独立核算反证与证据归档；未修改产品源码或既有测试，未推送 Gogs，未开发新功能，未触碰正式及已有开发数据库
- 结论：**源码与自动化层面通过**。固定范围内未发现功能性缺陷；3 项遗留风险已登记（见第十四节）。工单 #21 经只读确认仍为开启状态

## 一、固定基线与实际业务 HEAD

验收开始时先读取实际 HEAD，未把 `fae5f52` 当作 HEAD。

| 项目 | 实际值 | 核对方式 |
| --- | --- | --- |
| 业务分支 | `feature/v0.3.0-resource-center` | `git rev-parse --abbrev-ref HEAD` |
| 业务 HEAD | `3d3658f39ce9877b7314e9ddcc85cf0dcab9f62d` | `git rev-parse HEAD` |
| HEAD 树 | `14f22c986f0534d2525a13f2222c5badf628acd9` | `git rev-parse HEAD^{tree}` |
| I3 最终代码提交 | `fae5f52ea8948671763941051ca12b8cdfaff29a`（树 `56fb61bb9ed4f7dbf364606a432009aaec95bb12`，父 `f3c408e`） | `git log -1` |
| I3 报告提交 | `3d3658f`（树 `14f22c9`，父 `fae5f52`） | `git log -1` |
| `fae5f52..HEAD` 差异 | 仅 `A docs/3B-2A-I3-development-report.md` | `git diff --name-status` |
| P0 基线 | `12968fa2561b06fd5f8cf5b9d4a0e5487b0a7093`（树 `79224096cf7590fca13a422d4d477f7feab65098`，父 `d523eb7`） | `git log -1` |
| I1 最终源码 | `8e662f6dcc6b847f986ff5a31271e91828d1eca1`（树 `2aff892`） | `git log -1` |
| I1 最终交付 HEAD | `52ad17bacc356c1f17356e0e67540ca53a8a225a`（树 `43472f9`） | `git log -1` |
| I2 代码提交 | `36c1495401c79cab2b9f92ba5077760e6666678f`（树 `daac4c5`） | `git log -1` |
| I2 文档提交 | `f3c408ea2871f00f618db1ad05255b7ff8560a83`（树 `b9bc57e`） | `git log -1` |
| Gogs 业务分支 | `12968fa2561b06fd5f8cf5b9d4a0e5487b0a7093` | `git ls-remote` |
| Gogs UI 分支 | `f5354ed228bdfef038ba521b91f09b0072c7ca2a` | `git ls-remote` |
| Gogs `master` | `e4d12c8bce968db5e9a40a20929aae2654ae84b6` | `git ls-remote` |
| UI 工作树 HEAD | `f5354ed228bdfef038ba521b91f09b0072c7ca2a` | `git -C v030-ui rev-parse HEAD` |
| 工作树状态 | 仅三项既有未跟踪资产 | `git status --porcelain` |

I3 报告的三处身份一致，均为 SHA256 `dfa3d5c111a73fe0fd68714964d3a83ef9cfe106cd4554a62f2752d3005f862b`：工作区文件、`git cat-file blob HEAD:docs/3B-2A-I3-development-report.md`、`3B-2A-I3-evidence/` 中的副本。本地报告、Git blob 与外部证据副本三者逐字节相同，未发现换行符差异导致的哈希偏移（该文件 blob 与工作区均为 LF）。

## 二、隔离环境与导出一致性（A01）

隔离目录：`E:/software/kuaiji/audit-3b2a-fae5f52/`，含 `old/`（`12968fa`）、`new/`（`fae5f52`）、`evidence/`、`state-old/`、`state-new/` 与独立 `audit_settings.py`。

- 两棵树均由 `git -c core.autocrlf=false archive` 导出，避免工作区换行转换污染。
- 逐文件按 Git blob 算法（`sha1("blob <len>\0" + data)`）复核：`old` **548 个 blob，548 个文件校验，0 缺失、0 不匹配、0 多余**；`new` **555 个 blob，555 个文件校验，0 缺失、0 不匹配、0 多余**。差异恰为 7 个新增文件。
- `audit_settings.py` 以 `AUDIT_SOURCE` 选择被测树，以 `AUDIT_STATE` 隔离状态；测试库为共享缓存内存库，`AUDIT_DB_MODE=file` 时改用临时文件库。正式库与开发库从未连接。
- 未修改、未覆盖任何历史证据目录；全部历史清单以只读方式校验。

历史证据核查（`sha256sum -c` 逐项通过，路径无重复、清单不含自身）：

| 证据目录 | 清单条目 | 文件数 | 重复路径 | 换行符 | 校验 |
| --- | --- | --- | --- | --- | --- |
| `3B-2A-I1-evidence` | 6 | 6 | 0 | 混合 | OK |
| `3B-2A-I1-final-evidence` | 7 | 7 | 0 | 混合 | OK |
| `3B-2A-I2-evidence` | 9 | 9 | 0 | 混合 | OK |
| `3B-2A-I3-evidence` | 12 | 12 | 0 | 混合 | OK |

裁决与设计文档哈希：D1-R1 `3B-2A-D1-final-design.md` = `81bf27b592516dc4c336c12bdc30767aad142c3e466dcedab1c64cc76d0397ad`（与 D1-R2 引用一致）；D1-R2 = `5050991abb7e726ba662d0f2e2bbe472a5cb74f21a4656a782cffe47a1cc11a5`；修订记录 = `a7c87b6d1b0bf99f7f6890af754960fcd6394b1ab418ac638d3046eb59bfb3e2`。S1–S4 裁决记录位于 I1 报告第十六节，实现与之一致（S1 有界读取、S2 授权与事务、S3 父级闭合、S4 数据完整性字段）。

I2 报告副本与 `f3c408e` blob 均为 SHA256 `85c0e25c5eacfe6a1fe8c1226fb946394e1f16cd840ab500e1282e05617c1201`，一致。

## 三、完整源码差异审查（A02）

`12968fa..fae5f52` 共 7 个文件、+4790/−0：

- 产品代码仅新增 `teaching/dynamic_ledgers.py`（661 行）与 `teaching/test_dynamic_ledgers.py`（2343 行）。
- 其余 5 个为设计/开发文档（D1-R2、D1 定稿、修订记录、I1 报告、I2 报告）。
- 无迁移、无模型、无 HTTP 视图/路由、无模板、无凭证服务改动。

16 项核查结论：

| # | 核查点 | 结论 | 位置 / 证据 |
| --- | --- | --- | --- |
| 1 | 教师与账套双重授权 | 成立：`ready_books`→`owned_books` 同时校验教师组、`created_by` 与 `resource.creator` | `dynamic_ledgers.py:52-62`、`dynamic_vouchers.py:74-75`、`accounting_books.py:281-283`；A10 权限矩阵 |
| 2 | 快照及科目校验 | 成立：快照缺失、企业资料、期间、科目结构、父子链、期初均结构化校验 | `65-158` |
| 3 | 日期参数及错误优先级 | 成立：快照/期间→科目表→期初→日期范围→目标科目；实测快照优先于科目、日期优先于科目、容量优先于凭证校验 | `331-346`；A10 优先级断言 |
| 4 | 单条凭证与分录 LEFT OUTER JOIN | 成立：`.values(lines__…)` 单语句连接，保留零分录凭证 | `193-214`；A07 捕获 SQL 含 `LEFT OUTER JOIN` |
| 5 | `LIMIT 22001` 哨兵 | 成立：`[: MAX_JOIN_ROWS + 1]`，实测 SQL `LIMIT 22001` | `212`；A07 `sql.limit_22001=true` |
| 6 | 真实分录与占位行计数 | 成立：`lines` 仅计 `line_id` 非空；`vouchers` 取去重 id；`entries` 限目标科目且在范围内 | `217-246`；A07 各维度独立触发 |
| 7 | 完整凭证借贷校验 | 成立：全部分录、位置、金额、未知/父级科目、借贷平衡均校验 | `270-322` |
| 8 | 整数分转换与余额累计 | 成立：`Decimal.scaleb(2)` 精确转换，累计全程整数分，无浮点 | `634-661`、`445-510`；A04 手算与随机数据集 |
| 9 | 确定性排序 | 成立：SQL 只保证截断稳定，输出按 `(date, number, created_at, id, position)` 在 Python 排序 | `427-442`；A04 同日 `DZ-10`/`DZ-2` |
| 10 | 原始期初与范围起始分离 | 成立：`opening_balance` 与 `range_opening_balance` 分开计算 | `445-510`；A04 标准例题 |
| 11 | 父级期初告警 | 成立：非零父级期初逐项告警、码点序、合计；显式 0/0 不告警；净额为零不抑制 | `524-554`；A06 |
| 12 | 响应体容量检查 | 成立：按项目既有 `json.dumps(..., default=str, ensure_ascii=False)` 后 UTF-8 字节数判断，等值通过、超 1 字节拒绝 | `557-577`；A07 |
| 13 | 异常错误码及 params | 成立：`book_snapshot_missing`、`ledger_snapshot_damaged`、`ledger_damaged_voucher`、`ledger_unbalanced_voucher`、`ledger_capacity_exceeded`、`ledger_overflow`、`date_invalid`、`date_out_of_period`、`date_range_invalid`、`account_code_invalid`、`account_not_found`、`account_not_postable` | `595-631`；A10/A11 逐项 |
| 14 | 公开服务 | 成立：`read_account_ledger` 依次完成授权读取、纯计算、告警与容量检查 | `580-592` |
| 15 | 无意外数据库写入 | 成立：模块内无 `save/update/create/delete`；成功路径 4 条 SELECT，失败路径亦无写入 | A08 只读指纹（凭证/分录/快照/会话/`updated_at`/墓碑全等）；A11 SQL 计数 |
| 16 | 无 HTTP/页面/迁移/模型变更 | 成立：差异清单仅两个 Python 文件与文档；`makemigrations --check` 无变化 | `a02-name-status.txt`、`a03-checks.txt` |

旧版 204 项测试未被删除、跳过或弱化：差异为纯新增；两棵导出树的既有文件逐字节相同（`diff -rq old new` 仅显示 7 个新增文件与新生成的 `__pycache__`）；新测试文件无 `skip`/`expectedFailure`/`xfail` 标记。

## 四、历史证据核查结论

四套历史清单全部通过，未发现文件缺失、重复路径或哈希不匹配。历史证据的换行符并不统一：日志、JSON、探针与多数数据文件为 CRLF（部分日志还含孤立 `\r`），`commits.txt`、`repo-blobs.txt` 与各清单为 LF；清单按磁盘原始字节计算，因此校验结果不受换行符影响，本次也未改写任何历史文件。I3 报告副本与 blob 一致；I2 报告副本与 `f3c408e` blob 一致；D1-R1/D1-R2 哈希与引用一致。未重建或覆盖任何历史证据。

## 五、全量自动化独立回归（A03）

在隔离导出上以 `audit_settings` 运行，未使用开发库：

| 对象 | 命令要点 | 结果 | 耗时 |
| --- | --- | --- | --- |
| 旧版 P0 `12968fa` | `manage.py test --settings=audit_settings` | **Ran 204 tests, OK**，退出码 0 | 46.026 s |
| 新版 I3 `fae5f52` | 同上 | **Ran 338 tests, OK**，退出码 0 | 57.451 s |
| 明细账专项 | `manage.py test teaching.test_dynamic_ledgers` | **Ran 134 tests, OK**，退出码 0 | 10.755 s |

无失败、无错误、无跳过。338 − 204 = 134，与专项数量一致，说明新增测试全部来自 `test_dynamic_ledgers.py`。

静态检查（新版导出，均退出码 0）：`manage.py check` 无问题；`makemigrations --check --dry-run` 输出 `No changes detected`；`py_compile` 通过；`git diff --check 12968fa..fae5f52` 无空白错误。

独立探针共 **247 项断言**（A04–A06 107 项、A08 43 项、A09 22 项、A10–A11 75 项），与 338 项 Django 测试分别统计，不重复累计。

## 六、独立会计核算反证（A04，52 项）

参考算法为独立整数分实现：按契约从原始期初、范围起点、`(date, number, created_at, id, position)` 排序、逐笔余额、发生额到期末重算，未调用 I3 的计算函数生成预期值。

标准例题（手算对照，全部一致）：

| 项目 | 预期 | 实测 |
| --- | --- | --- |
| 范围 12-08 至 12-15 起始 | 1500.00 | 1500.00 |
| 逐笔余额 | 1300.00、1600.00 | 1300.00、1600.00 |
| 借方合计 / 贷方合计 | 300.00 / 200.00 | 300.00 / 200.00 |
| 期末 | 1600.00 | 1600.00 |

覆盖并全部通过：空账套；借方期初；贷方期初；显式 0/0 期初；连续借贷变化；借方转贷方；贷方转借方；最后一笔归零；六种科目类别（资产、负债、权益、成本、收入、费用）；正常方向与实际方向不同（负债呈借方余额）；同一凭证同一科目多条分录；目标科目同时出现在同一凭证借贷双方；同日 `DZ-10` 先于 `DZ-2`；相同科目编码的不同账套无串账；0.01/0.02 精确小数；累计期末 1,999,999,999,999.98 元（单条分录最多 999,999,999,999.99 元，累计已超出单条存储上限但仍在序列化上限内）。

固定随机数据集：种子 `20261210`，7 个科目（含父级 1000）、6 个末级科目、40 张凭证、日期 12-01 至 12-28，按 4 个范围（全期间、12-10..12-20、单日 12-15、12-26..12-31）分别比对 6 个末级科目，共 24 组完整响应逐一相等；数据集本身校验 40 张凭证全部借贷平衡。

## 七、日期与响应契约（A05，37 项）

- 顶层字段恰为 9 个：`book`、`account`、`range`、`opening_balance`、`range_opening_balance`、`entries`、`totals`、`closing_balance`、`warnings`。
- `json.dumps(result, ensure_ascii=False, allow_nan=False)` 在不提供 `default` 时成功；递归类型扫描未发现 UUID、Decimal、date、datetime、Django 模型等隐式转换对象。
- 金额全部为两位小数字符串（正则 `^-?[0-9]+\.[0-9]{2}$`），无负零；借贷侧未填为 `null`，且每行恰有一侧非空；`side` 仅取 `debit`/`credit`/`balanced`。
- 日期矩阵：`None` 与 `""` 均默认全期间且 `defaulted=true`；显式全期间 `defaulted=false`；仅给一侧时另一侧取期间边界且 `defaulted=true`；单日查询、无发生额范围、两端包含、起始日前累计、结束日后排除均与参考一致。
- 非法输入：`2026-1-1`、`2026-13-01`、`2026-02-30`、`not-a-date`、`20261201`、`datetime`、`True`、整数均得到 `start_date/date_invalid` 且 `params.field=start_date`；早于期间、晚于期间分别为 `date_out_of_period`，反向区间为 `date_range_invalid`，参数逐项匹配。

## 八、父级期初与闭合（A06，18 项）

- 无父级科目、父级无直接期初、显式 0/0 父级期初：`warnings` 为空数组或按规则为空。
- 父级与子级同时有期初：父级只告警、不分摊，末级期初与期末不受影响。
- 三级科目树：`1000`、`1001` 两条告警按码点序排列；多根节点、父级反方向期初、多父级净额互相抵消（合计净额为 0 仍保留两条告警）全部符合裁决。
- 告警结构为 `{code, accounts[], total, message}`，账户项为 `{code, debit, credit, net, side}`，逐项与合计金额精确。
- 闭合等式实测为 0：全部末级净余额之和 + 全部父级直接期初净额之和 = 0（三级树、多根、净额抵消三个账套）。

## 九、真实容量与性能（A07）

容量常量：`MAX_LEDGER_VOUCHERS=2000`、`MAX_LEDGER_LINES=20000`、`MAX_LEDGER_ENTRIES=5000`、`MAX_LEDGER_RESPONSE_BYTES=8388608`、`MAX_JOIN_ROWS=22000`。全部使用真实凭证/分录行，无伪造数据。

真实边界：

| 场景 | 实际行数 | 结果 |
| --- | --- | --- |
| 凭证 1999 / 2000 | 3998 / 4000 行 | 成功，明细 1999 / 2000 条 |
| 凭证 2001 | 4002 行 | 拒绝：`scope=vouchers, limit=2000, actual=2001, truncated=false` |
| 分录 19999 / 20000 | 2000 张凭证 | 成功 |
| 分录 20001 | 2000 张凭证 | 拒绝：`scope=lines, limit=20000, actual=20001, truncated=false` |
| 明细 4999 / 5000 | 5999 / 6000 行 | 成功 |
| 明细 5001 | 6001 行 | 拒绝：`scope=entries, limit=5000, actual=5001, truncated=false` |
| JOIN 哨兵 | 构造 22002 行 | 实际加载 22001 行，拒绝：`scope=lines, actual=22001, truncated=true`（`actual` 为观测下限） |
| 零分录凭证 2001 张 | 2001 占位行 | 拒绝：`scope=vouchers, actual=2001, truncated=false` |
| 零分录凭证 22002 张 | 22002 占位行 | 截断为 22001 行后拒绝：`scope=vouchers, actual=22001, truncated=true` |
| 零分录凭证小账套 | 1 张正常 + 2 张零分录 | 通过容量后按损坏凭证拒绝（`ledger_damaged_voucher`，至少两行） |

`actual`、`limit`、`scope`、`end`、`truncated`、`label` 的结构与语义均逐项核对；超限整次抛出，不返回部分明细。实际 SQL 为 1 条含 `LEFT OUTER JOIN` 的语句，含 `LIMIT 22001`。

性能（5 次，单位 ms；峰值内存为单次 `tracemalloc` 追踪；响应字节为真实 `json.dumps` 结果）：

| 场景 | 内存库 中位数（最小–最大） | 文件库 中位数（最小–最大） | 峰值 | 响应字节 | SELECT |
| --- | --- | --- | --- | --- | --- |
| 空账 | 1.971（1.826–2.383） | 2.225（2.040–2.786） | 30 KB | 712 | 4 |
| 100 张 | 4.771（4.692–5.456） | 5.490（5.191–6.650） | 475 KB | 27 802 | 4 |
| 1000 张 | 33.898（31.728–50.074） | 34.968（34.571–48.782） | 4.8 MB | 273 508 | 4 |
| 2000 张 | 70.309（66.052–83.019） | 77.663（71.316–89.587） | 9.9 MB | 548 508 | 4 |
| 20 000 行 | 292.299（283.896–303.463） | 292.128（290.819–319.116） | 40.3 MB | 546 254 | 4 |
| 5000 明细 | 111.724（99.263–117.429） | 115.867（102.003–126.050） | 13.9 MB | 1 358 505 | 4 |
| 100 条父级告警 | 未计时 | 未计时 | — | 9 414 | 4 |

所有场景 `selects=4`、`join_selects=1`，无 N+1。

响应体容量分三层记录：

1. **已实测样本**：5000 明细、120 字中文摘要、30 位编号的最大合法样本为 **3 208 505 字节**。
2. **可证明上界**：未证明 8 MiB 不可达。凭证/分录/明细维度均有上限，但父级期初告警的账户数量来自快照，未受首批容量常量约束；账户名称等字段长度亦未在核算层设限，因此不能给出严格上界。
3. **防御性边界**：以下调常量方式验证，等值（3 208 505）通过，超 1 字节（3 208 504）被拒绝，参数为 `{scope:"response", limit:3208504, actual:3208505, end:"2026-12-31", truncated:false, label:"响应体"}`；容量检查本身 0 条 SQL。

## 十、生命周期完整核算（A08，43 项）

通过真实动态凭证服务执行完整序列，每一步用独立参考算法核对完整响应（修订号、逐笔余额、发生额、期末、告警）：

| 步骤 | 服务结果 | 明细账预期 / 实测 |
| --- | --- | --- |
| 创建草稿 | draft, rev 0 | 空 |
| 编辑草稿 100→200 | draft, rev 1 | 空 |
| 晋升 ready | ready, rev 2 | 1 笔 200.00，期末 200.00 |
| 有效凭证修改（日期 12-06、250） | ready, rev 3 | 1 笔 250.00，期末 250.00 |
| 显式退回 | draft, rev 4 | 空 |
| 退回后编辑 300 | draft, rev 5 | 空 |
| 重新提交 | ready, rev 6 | 1 笔 300.00，期末 300.00 |
| 放弃草稿 | deleted=true，墓碑 1 条 | 不变（300.00） |
| 废弃请求键重放（同内容 / 不同内容） | `VoucherDiscarded`，`same_content=true/false` | 墓碑不重复，账套不变 |
| 新请求键创建并复用编号 `DZ-2` | ready, rev 0 | 350.00 |
| 查询只读 | — | 凭证、分录、快照、会话、`updated_at`、墓碑前后完全相等；4 条 SELECT |

范围语义：查询 12-05..12-31 时，退回日期为 12-02 的凭证使范围起始由 100.00 降为 0.00，重新晋升后恢复 100.00；范围内凭证改期至 12-25 后移出窗口、改回 12-12 后移入，退回后再次移出，均与参考一致。

## 十一、并发一致性（A09，22 项）

真实线程、独立连接与显式同步点；同步点分别位于“联合查询完成、进入纯计算前”与“快照语句执行前”。每次比较均为完整响应，不只比较期末。

| 场景 | 观察 | 时间线证据 |
| --- | --- | --- |
| 修改在读取前提交 | 完整等于新版本（rev 1，1199.00） | — |
| 修改在联合查询后、纯计算前提交 | 在途结果完整等于旧版本（rev 0，300.00）；下次读取为新版本（1199.00） | `join_complete < update_committed < calculation_resumed` |
| 退回在读取前提交 | 仅剩 DZ-2，期末 200.00 | — |
| 退回在联合查询后提交 | 在途含 DZ-1（rev 0，300.00）；下次读取不含（200.00） | `reopen_join_complete < reopen_committed < reopen_calculation_resumed` |
| 退回后重新晋升 | rev 2，期末 550.00 | — |
| 两个并发读者 | 两次完整响应逐字段相等，并与参考一致 | 屏障同步 |
| 不同账套并发读取 | 30.00 / 901.00，互不串账 | — |
| 查询期间撤销教师组 | 在途按入口授权完成，下次读取 `PermissionDenied` | `snapshot_paused < group_cleared < snapshot_resumed` |
| 查询期间停用账号 | 在途完成；重新加载用户对象后下次读取 `PermissionDenied` | 停用事件记录于时间线 |

一致性范围说明：单条 JOIN 内凭证表头与分录属于同一语句结果，模块据此构建不可变的应用层快照并在其上纯计算；图书账套、快照、期间、科目与期初来自其前的独立语句，**不构成跨语句全局快照**。入口授权在调用开始时判定，因此撤销/停用不影响在途结果，只影响下一次调用。以上均为 SQLite（共享缓存）实测，**不扩大为 PostgreSQL/MySQL 已验证**。

## 十二、权限与损坏数据（A10，51 项）

权限：匿名、学生、停用教师、其他教师、未知账套、非法 UUID（字符串与数字）、账套创建者与资源所有者不一致，全部得到 `PermissionDenied`，无信息泄露。

损坏快照：缺失快照、企业资料非对象、期间无效、科目表非列表、科目行非对象、非法编码、缺名称、非法类型/方向、大小写重复、父级缺失/自引用/循环、期初表非列表、期初行非对象、期初引用未知科目、期初重复、非法格式（`abc`、负数、三位小数）、双方同时填列、期初不平衡，均得到字段 `book` 与对应 code/params，`reason` 精确匹配。

凭证错误：未知科目、父级记账、零分录、空分录、早于期间、目标科目之外的损坏分录、超过 30 行均得到 `ledger_damaged_voucher`，`position`/`limit`/`actual` 正确；借贷不平衡单独得到 `ledger_unbalanced_voucher`，`voucher`/`debit`/`credit`/`difference` 为 100.00/90.00/10.00。结束日之后的损坏凭证被正确排除（查询 12-15 前成功，全期间才报错）。

错误优先级：快照先于科目（`book_snapshot_missing`）；科目表先于期初（重复科目先报）；日期先于目标科目（`date_invalid`）；容量先于凭证校验（2001 张含损坏凭证仍报 `ledger_capacity_exceeded`）。

SQLite 量化边界：绕过 ORM 直接写入 3 位小数 0.005 后，读取得到 `ledger_damaged_voucher`（“分录金额不是有效的正两位小数”），未被静默四舍五入。该结论只覆盖 SQLite 存储与 Django 转换路径。

本查询不是全账套健康检查：只校验查询结束日之前的 ready 凭证；草稿与更晚凭证不参与；账套其余科目仅在其所在凭证被加载时一并校验。

## 十三、精度、溢出与只读性（A11，24 项）

- `abs(cents) == 10**19 - 1` 序列化为 `±99999999999999999.99`；正负方向超限均被拒绝，`exc.error_dict["book"][0].code == "ledger_overflow"`，`params={limit, actual}` 精确。
- 分别触发：原始期初（`opening_balance`）、范围起始（`range_opening_balance`）、逐笔余额（第二条累计超限）、借贷合计（负期初抵消后合计超限）、告警逐项金额、告警累计金额、告警贷方金额。期末余额与最后一条逐笔余额使用同一序列化函数，无法在其未超限时单独超限，已在探针中说明。
- 成功路径（A07 空账与多种规模、A11 1 张与 100 张）均为 **4 条 SELECT**，无写语句；缺失快照失败路径为 3 条 SELECT，匿名失败路径为 0 条；纯计算、告警、序列化、响应体检查均为 **0 条 SQL**。

## 十四、缺陷与遗留风险

固定范围内未发现功能性缺陷，未登记缺陷。

遗留风险（均为已记录边界，不阻塞本轮结论）：

1. **8 MiB 不可达未被证明**：父级期初数量来自快照，未受容量常量约束；已用下调常量验证等值与超限，但严格理论上界未建立。
2. **响应序列化使用 `default=str`**：当前返回对象无隐式转换类型（已递归验证），但该默认值会掩盖未来新增的非 JSON 原生类型；属防御性风险。
3. **一致性与数据库范围**：并发结论仅来自 SQLite；单条 JOIN 一致、应用层快照不可变，但跨语句不构成全局快照。容量检查在拒绝前最多加载 22001 行（20 000 行场景峰值约 40 MB）。

另有两点行为记录（与设计一致，非缺陷）：零分录 ready 凭证在容量检查中占位、随后按损坏凭证拒绝；截断场景的 `actual` 是观测下限并以 `truncated=true` 标识。

## 十五、最终保护检查（A12）

| 项目 | 结果 |
| --- | --- |
| 业务 HEAD | 仍为 `3d3658f39ce9877b7314e9ddcc85cf0dcab9f62d`，验收未改动 |
| `dynamic_ledgers.py` | 工作区 blob（按路径过滤）= `fae5f52` blob = HEAD blob = `1962e8220836682b631ddc4d0c8ccef7dc011467` |
| `fae5f52..HEAD` | 仅新增 I3 报告；产品源码零差异 |
| Gogs 业务分支 | `12968fa`，未推送 |
| Gogs UI 分支 / 本地 UI | `f5354ed`，一致 |
| Gogs `master` / 本地 | `e4d12c8`，一致 |
| stash 保护分支 | `cf7a4a0`，树 `2463f74`，三个父提交 `f1cff9e`/`147d377`/`2e6ee6f` 均为可达 commit |
| 正式数据库 | `accounting-training-platform/db.sqlite3` 323 584 字节，mtime `2026-12-06 12:33:01.682059900 +0800`，未变 |
| 开发数据库 | `v030-dev-env/business/db.sqlite3` 409 600 字节（2026-12-06 18:15:50）、`v030-dev-env/ui/db.sqlite3` 462 848 字节（2026-12-08 23:51:29），未变 |
| 历史证据 | I1 原始 6 项、I1 最终 7 项、I2 9 项、I3 12 项清单全部校验通过，未覆盖 |
| 既有未跟踪资产 | 三个目录保留，共 16 个文件 |
| 工单 #21 | 开启中；标题「3B-2 动态账簿核算」，标签「业务/开发中」，里程碑「V0.3.0 开发与验收」；仅浏览与快照，未评论、未关闭 |

## 十六、是否具备正式发布条件

- 固定代码 `fae5f52` 的源码、错误契约、独立核算、容量、生命周期、并发与只读性均通过本轮独立验收；旧版 204 项与新版 338 项测试全部通过。
- 遗留风险集中在“8 MiB 严格上界未证明”“`default=str` 防御性序列化”“SQLite 并发范围”三点，均不影响当前首批容量与契约结论。
- 本轮不执行正式发布，不推送、不合并、不关闭工单。是否发布由人工审核决定；建议在人工审核通过后再进入后续阶段（3B-2B 或 HTTP 接线），并在该阶段补充 HTTP 字节级响应验证与目标数据库的并发复核。

## 十七、交付物与复现

交付根目录 `E:/software/kuaiji/audit-3b2a-fae5f52/`：

- `3B-2A-independent-acceptance.md`（本报告）
- `evidence-manifest.sha256`（逐文件 SHA256，不含自身）
- `audit_settings.py`（独立设置）
- `evidence/a01-export-old.json`、`a01-export-new.json`、`a01-history.json`
- `evidence/a02-name-status.txt`、`a02-diffstat.txt`、`a02-production-diff.txt`、`a02-test-diff.txt`
- `evidence/a03-suite-old.log`、`a03-suite-new.log`、`a03-suite-ledger.log`、`a03-checks.txt`、`a03-diff-check.txt`
- `evidence/audit_common.py`、`probe_reference.py`、`probe_capacity.py`、`probe_lifecycle.py`、`probe_concurrency.py`、`probe_edges.py`
- `evidence/a04-a06-reference.json`、`a07-capacity.json`、`a07-capacity-file.json`、`a08-lifecycle.json`、`a09-concurrency.json`、`a10-a11-edges.json`
- `evidence/verify_export.py`
- `evidence/a12-protection.txt`、`a12-ticket-21.txt`

复现命令（在 `E:/software/kuaiji/audit-3b2a-fae5f52` 下，Windows 使用分号分隔 `PYTHONPATH`）：

```bash
cd old
AUDIT_SOURCE="E:/software/kuaiji/audit-3b2a-fae5f52/old" \
AUDIT_STATE="E:/software/kuaiji/audit-3b2a-fae5f52/state-old" \
PYTHONPATH="E:/software/kuaiji/audit-3b2a-fae5f52" \
"E:/software/kuaiji/accounting-training-platform/.venv/Scripts/python.exe" \
manage.py test --settings=audit_settings
```

```bash
cd ../new
AUDIT_SOURCE="E:/software/kuaiji/audit-3b2a-fae5f52/new" \
AUDIT_STATE="E:/software/kuaiji/audit-3b2a-fae5f52/state-new" \
PYTHONPATH="E:/software/kuaiji/audit-3b2a-fae5f52" \
"E:/software/kuaiji/accounting-training-platform/.venv/Scripts/python.exe" \
manage.py test --settings=audit_settings
```

```bash
cd "E:/software/kuaiji/audit-3b2a-fae5f52"
PY="E:/software/kuaiji/accounting-training-platform/.venv/Scripts/python.exe"
"$PY" evidence/probe_reference.py
"$PY" evidence/probe_capacity.py
AUDIT_DB_MODE=file "$PY" evidence/probe_capacity.py
"$PY" evidence/probe_lifecycle.py
"$PY" evidence/probe_concurrency.py
"$PY" evidence/probe_edges.py
```

以上探针各自建立并销毁独立测试库；`AUDIT_STATE` 之外不写入任何状态。
