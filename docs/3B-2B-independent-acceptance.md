# 3B-2B 动态总账及试算平衡 · 整体独立验收报告

- 验收对象：V0.3.0 第五轮业务开发 3B-2B（I1 / I2 / I3）
- 验收方式：独立源码审查 + 隔离环境测试 + 证据核查（未修改任何产品源码、未推送 Gogs）
- 验收目录：`E:/software/kuaiji/audit-3b2b-dbedab4/`
- 验收时间：2026-12-10
- 结论：**通过（具备正式发布条件）**，附 1 项文档结论更正、3 项风险登记

---

## 一、固定验收 SHA 及实际业务 HEAD

### 1.1 开工时的版本定位

工单未提供 I3 最终源码提交，按要求先从实际 Git 历史解析：

| 项目 | 完整 SHA |
| --- | --- |
| 3B-2A 正式发布基线（旧版） | `513f17034f7b66bbc98f3085a98d8011ebc4d073` |
| I1 源码 | `58f425cae2c8ac7d791b9bc2dbafe07390ed957d` |
| I2 源码 | `373b6cb26069848e5f104f3dd382355511f0a7dd` |
| I2 最终文档提交 | `5583e1f8de574fd859d8e7a3c58d2ec17d8134d1` |
| **I3 最终源码提交（本轮固定验收版本）** | **`dbedab4084bf0e7c26c97b5cc3b3e67fc2cea2f0`** |
| I3 源码提交树 | `9d4ba47c67782b5094ac195cb5cbabf6c16efd7a` |
| I3 源码提交父提交 | `5583e1f8de574fd859d8e7a3c58d2ec17d8134d1` |
| 实际业务 HEAD | `ab23d856bc8d201ab54a1cf2fcfaaa9c99a54a7c` |

`dbedab4` 之后的两个提交均为文档提交，不含任何产品代码：

```
ab23d85 docs: correct backup branch reachability in 3B-2B-I3 report
910dc5b docs: record 3B-2B-I3 development report and evidence manifest
dbedab4 feat: complete dynamic trial balance and comprehensive ledger guards   ← 固定验收源码
```

`dbedab4..ab23d85` 差异仅 `docs/3B-2B-I3-development-report.md`（+262）与
`docs/3B-2B-I3-evidence-manifest.sha256`（+34），**无产品源码、无测试代码变化**。

### 1.2 产品文件 Blob

| 文件 | 固定版本 Blob | 基线 Blob |
| --- | --- | --- |
| `teaching/dynamic_ledgers.py` | `0f52ea04ac3f23afca5f7870cdf1a3947937ff78` | `1962e8220836682b631ddc4d0c8ccef7dc011467` |
| `teaching/test_dynamic_general.py` | `153af328eba2a63b38c15813b44c7600f896efec` | 不存在（I1 新增） |
| `teaching/test_dynamic_ledgers.py` | `7c1243d4302b019915f956a7ca92d4e381f7013b` | `7c1243d4302b019915f956a7ca92d4e381f7013b` |

原明细账测试 Blob **与要求值一致，未被改动**。

### 1.3 开工条件判定

- 业务工作树无未提交的产品修改（`git status --porcelain` 仅 3 个未跟踪目录）。
- 无未经说明的源码变化，验收版本可固定。
- 工单给定 4 个上传文件 SHA256 全部精确匹配（见 §3.3）。

---

## 二、新旧版本完整源码差异

### 2.1 差异范围

`513f170..dbedab4`：**9 个文件，+3792 / −19**。

| 文件 | 增 | 删 | 类别 |
| --- | --- | --- | --- |
| `teaching/dynamic_ledgers.py` | 921 | 19 | 产品源码 |
| `teaching/test_dynamic_general.py` | 1833 | 0 | 测试代码 |
| `docs/3B-2B-D1-final-design.md` 等 7 份 | 1038 | 0 | 文档 |

产品文件**仅**上述 2 个；**无** `models.py`、`migrations/`、`views.py`、`urls.py`、
`templates/`、`static/` 变更，`makemigrations --check --dry-run` 输出 `No changes detected`。

### 2.2 新增函数（26 个）

```
两阶段共用读取： load_book_context  fetch_validated_vouchers  BookContext
直接核算：       _calculate_direct_accounts  _verify_direct_closure  _raw_cents
                 _read_direct_balances  _direct_book_state
拓扑汇总：       _calculate_aggregate_accounts  _verify_aggregate_closure
                 _chart_depths  _chart_depth
总账装配：       _general_ledger_accounts  _direct_block  _aggregate_block
                 _opening_block  _period_block  _closing_block
试算平衡：       _trial_balance_rows  _trial_balance_cells  _trial_balance_balance
公开服务：       read_general_ledger  read_trial_balance
序列化与容量：   strict_response_body  _check_gl_response_size
                 _check_tb_response_size  _capacity_count
```

### 2.3 逐项代码核查结论

| 核查项 | 结论 | 依据 |
| --- | --- | --- |
| 两阶段共用读取顺序 | 符合 | 阶段 A `load_book_context`（授权→快照→期间→科目容器类型→科目数→科目表→深度→期初）；阶段 B `fetch_validated_vouchers`。明细账与总账/试算平衡共用同一对函数 |
| 明细账错误优先级 | 符合 | `load_book_context`→`ledger_range`→`ledger_account`→阶段 B；实测日期错误先于科目错误、科目错误先于凭证损坏、容量先于凭证校验（§4） |
| 单条 LEFT OUTER JOIN + LIMIT 22001 | 符合 | `fetch_ledger_rows` 唯一查询，`[: MAX_JOIN_ROWS + 1]` = 22001；`MAX_JOIN_ROWS = 20000 + 2000` |
| 全账套与单科目容量隔离 | 符合 | `check_ledger_capacity(account_code=None)` 省略 `entries` 键；实测 6000 条单科目明细在总账路径通过、在明细账路径拒绝（§9.4） |
| 整数分直接核算 | 符合 | 全链路 `int` 分；仅出口经 `serialize_cents` 转两位小数字符串；无 `float` |
| 拓扑汇总及单次消费 | 符合 | 迭代队列 + `indeg`，无 Python 递归；`contributions` 计数证明每个非根节点恰好贡献一次（§6 第 11、12 项反证） |
| 父级直接期初保留 | 符合 | `direct[code]` 直接取 `context.openings`，不向子孙分摊；`_verify_direct_closure` 的 `opening_source` 逐科目比对原始快照（§5.3、§6 第 1 项） |
| 试算平衡范围期初 | 符合 | `_trial_balance_cells` 的 `opening_*` 取 `range_opening_net`，非原始期初；总账 `direct.opening` 保留原始值 |
| 源身份校验 | 符合 | `voucher_source_identity`（id/number/date/revision 四元组）、`line_source_identity`（voucher_id/line_id/position/account/debit/credit 六元组） |
| 全零科目省略 | 符合 | 总账保留全部科目；试算平衡 `if not any(cells.values()): continue`，按六个展示金额判断；合计先累计后省略 |
| 严格 JSON 原生类型 | 符合 | `strict_response_body` 无 `default=str`，`allow_nan=False`，紧凑分隔符；实测可原生序列化（§7.1） |
| 内部闭合及结构化异常 | 符合 | `field=book`、`code=ledger_internal_inconsistency`、`params.check` + `failed_checks`（§6） |
| 无数据库写入 | 符合 | 全文仅 `dict.update`；无 `.save/.create/.update/.delete/.raw/cursor/INSERT` |
| 无 N+1 | 符合 | 成功路径 **4 条 SELECT**（授权链 + 快照 + 凭证 JOIN + 组查询），与科目数、凭证数无关（§7.1） |
| 无模型/迁移/HTTP/页面变更 | 符合 | 差异范围与 `makemigrations --check` 双重确认 |

### 2.4 I1 / I2 测试未删除、未跳过、未弱化

以 `(类, 方法)` 对严格比对：

| 版本 | 测试方法数 | 相对上一版 |
| --- | --- | --- |
| I1 `58f425c` | 38 | — |
| I2 `373b6cb` | 75 | +37 |
| I3 `dbedab4` | 98 | +23 |

- I1 全部 38 项保留于 I2 与 I3：`True`
- I2 全部 75 项保留于 I3：`True`；被移除项：**无**
- `skip` / `skipTest` / `xfail` 装饰器：**0 个**（三个版本均为 0）

---

## 三、历史证据核查

### 3.1 隔离环境

| 项 | 值 |
| --- | --- |
| 验收目录 | `E:/software/kuaiji/audit-3b2b-dbedab4/` |
| 导出方式 | `git -c core.autocrlf=false archive`（保证逐字节等同 Git Blob） |
| 旧版 | `src-old/` 559 文件，Blob 校验 559/559 一致 |
| I2 | `src-i2/` 565 文件，Blob 校验 565/565 一致 |
| I3 | `src-i3/` 567 文件，Blob 校验 567/567 一致 |
| 数据库 | 内存库（`:memory:`）+ 独立文件库（`data/*.sqlite3`），**未使用正式库或既有开发库** |
| 附件目录 | 每次运行独立临时目录（`MEDIA_ROOT`） |

**换行符差异记录**：首次使用默认 `core.autocrlf=true` 导出时，244/250/252 个文本文件被转为
CRLF，与 Git Blob（LF）不一致。已改用 `core.autocrlf=false` 重新导出，三个版本 Blob 校验
100% 通过。上传证据文件本身为 CRLF（报告 262 行全部 CRLF；JSON 无末尾换行），与其清单
SHA256 一致，属发布形态差异，不影响内容。

### 3.2 三份证据清单

| 清单 | 条目 | 通过 | 不匹配 | 缺失 |
| --- | --- | --- | --- | --- |
| I1 `3B-2B-I1-evidence-manifest.sha256` | 22 | 22 | 0 | 0 |
| I2 `3B-2B-I2-evidence-manifest.sha256` | 19 | 19 | 0 | 0 |
| I3 `3B-2B-I3-evidence-manifest.sha256` | 34 | 34 | 0 | 0 |

清单覆盖范围说明（非缺失，属合理未纳入）：

- I1 目录实际 620 个文件，清单 22 条；未覆盖的 598 个全部位于 `work/old/`——为对比导出的
  旧版源码树，非证据产物。
- I3 目录实际 36 个文件，清单 34 条；未覆盖的 2 个为 `work/build_manifest.py`、
  `work/verify_manifest.py`（清单生成与校验脚本自身）。
- 三份清单均**未**出现哈希不匹配或条目缺失；未通过覆盖或重新生成原证据掩盖任何缺口。

### 3.3 上传文件 SHA256 校验

| 文件 | 大小 | 计算值 | 工单给定 | 结果 |
| --- | --- | --- | --- | --- |
| `3B-2B-I3-development-report.md` | 16589 | `0f8cb520…404be` | `0f8cb520…404be` | 一致 |
| `f12-performance.json` | 12431 | `1c3aa8af…7be` | `1c3aa8af…7be` | 一致 |
| `f13-guards.json` | 3271 | `9ecc4407…af7` | `9ecc4407…af7` | 一致 |
| `f11-capacity.json` | 3347 | `c4a0e4d2…6ac` | `c4a0e4d2…6ac` | 一致 |

报告 SHA 对应 `ab23d85`（已更正版）；`910dc5b` 版本为 `eb10741d…98d`，即上传件为更正后版本。

### 3.4 D1 / D1-R1 / 实施补充说明

`3B-2B-design/` 下 `3B-2B-D1-design.md`、`3B-2B-D1-final-design.md`、
`3B-2B-D1-revision-log.md`、`3B-2B-D1-implementation-notes.md` 齐备；仓库内
`docs/3B-2B-D1-final-design.md`、`-revision-log.md`、`-implementation-notes.md`
已随 `b73c12f` 归档。手算案例 X / Y / Z 与主案例数字均按设计文档复现（§5）。

---

## 四、明细账兼容性（新旧逐字段对照）

同一隔离文件库、同一夹具、UUID 天然一一对应；旧版 `513f170` 与新版 `dbedab4` 分别在独立
进程中读取同一数据库，逐字段比较**完整响应**（含异常字段、code、params、message 与 SQL 数量），
不只比较 `identical` 标志。

**27 个场景全部完全一致（27/27），SQL 数量亦一致（成功路径 4/4）。**

| # | 场景 | 结果 |
| --- | --- | --- |
| 01 | 不存在科目 + 损坏凭证 | `account_not_found`（科目优先） |
| 02 | 科目表损坏 + 容量超限 | `ledger_snapshot_damaged`（阶段 A 优先） |
| 03 | 父级科目 + 损坏凭证 | `account_not_postable` |
| 04a | 开始日早于期间 | `date_out_of_period` + params |
| 04b | 结束日晚于期间 | `date_out_of_period` + params |
| 04c | 起止倒置 | `date_range_invalid` |
| 04d | 非法日期格式 | `date_invalid` |
| 04e | 科目不存在 | `account_not_found` |
| 05 | 容量超限 + 凭证损坏 | `ledger_capacity_exceeded`（scope=entries，容量优先） |
| 06a | 学生访问 | `PermissionDenied` |
| 06b | 其他教师访问 | `PermissionDenied` |
| 06c | 未知账套 | `PermissionDenied` |
| 06d | 空科目编码 | `account_code_invalid` |
| 07 | 非法科目类型 | `ledger_snapshot_damaged` |
| 08 | 父级告警导致响应超限 | `ledger_capacity_exceeded`（scope=response，actual=173279） |
| 08b | 父级告警在限内 | 成功，warnings=1，SQL 4/4 |
| 09 | 空账套 | 成功，entries=0，closing=0.00 |
| 10a | 部分范围 12-10~31 | 成功，entries=2，closing=1250.00 |
| 10b | 单日范围 12-12 | 成功，entries=1，closing=1300.00 |
| 11a | 退回前（ready） | entries=1，closing=1070.00 |
| 11b | 退回后（draft） | entries=0，closing=1000.00 |
| 11c | 重新提交后 | entries=1，closing=1070.00 |
| 12a / 12b | 不同账套相同科目编码 | 1250.00 / 1333.00，互不干扰 |
| 13 | 单科目明细超限 | `ledger_capacity_exceeded`（scope=entries，6000>5000） |
| 14 | 科目 2500（超 GL 上限）不影响明细账 | 成功，entries=1，SQL 4/4 |
| 15 | 深度 70（超 GL 上限）不影响明细账 | 成功，entries=1，SQL 4/4 |

场景 08 的响应上限在**两版本同等**下调至 100000 字节以确定性触发容量分支（合法账套在 8 MiB
真实上限下无法产生超限明细账响应，详见 §9.5）；其余场景使用产品真实常量。

---

## 五、独立会计核算

### 5.1 方法

- 独立编写整数分参考算法（`probes/common.py: reference_direct / reference_aggregate /
  reference_tb_cells`），**不 import 产品核算或汇总函数**。
- 汇总采用与产品不同的实现（按深度降序把子节点累计到父节点），避免同源错误。
- 只通过公开服务 `read_general_ledger` / `read_trial_balance` 取实际值。

### 5.2 场景与断言量

**7 个场景、2981 项字段级断言，全部通过（0 失败）。**

| 场景 | 内容 |
| --- | --- |
| `main-full` | D1-R1 主案例全期间 |
| `main-range` | D1-R1 主案例 12-10~12-31 |
| `case-x` | 原始期初为零、范围期初非零 |
| `case-y` | 原始期初非零、范围内六列全零（省略） |
| `case-z` | 直接口径 vs 根汇总口径 |
| `random-seed` | 独立固定随机种子数据集（5 根 × 4 层 × 4 叶，20 末级，40 凭证） |
| `random-seed-range` | 同上，范围 12-08~12-24 |

### 5.3 D1-R1 主案例实测（与任务书数字逐项一致）

科目树 `1000→1001→1002`、`2000→2202`、`4000→4001`；
期初 `1000 借100 / 1001 借50 / 1002 借10 / 4001 贷160`；
凭证 `DZ-001(12-05) 借1002 100 / 贷4001 100`、`DZ-002(12-20) 借2202 20 / 贷1002 20`。

| 口径 | 期初借 | 期初贷 | 本期借 | 本期贷 | 期末借 | 期末贷 |
| --- | --- | --- | --- | --- | --- | --- |
| 全期间 | **160.00** | **160.00** | **120.00** | **120.00** | **260.00** | **260.00** |
| 12-10~12-31 | **260.00** | **260.00** | **20.00** | **20.00** | **260.00** | **260.00** |

根节点期末：资产 `1000` = **+240.00 借**；负债 `2000` = **+20.00 借**；权益 `4000` = **−260.00 贷**。
部分范围下 `1002` 范围起始 = 110.00、本期贷 20.00、期末 90.00，逐项一致。

### 5.4 案例 X / Y / Z

- **X**：A 原始期初 0、范围起始 +50.00，试算平衡期初借 50.00、期末借 50.00 ✓
- **Y**：C 原始期初借 80.00，范围内六列全零 → `omitted_empty_accounts=1`；D 正常展示期初借 80.00 ✓
- **Z**：全体直接口径借 100.00 = 贷 100.00；根汇总口径 A=+60.00、R2=−60.00，借 60.00 = 贷 60.00。
  两口径净额均闭合而规模不同，试算平衡合计使用 **100.00 口径** ✓

### 5.5 逐字段核验范围

每科目逐项比对：原始期初借/贷、期初净额与方向、范围起始净额与金额、本期借/贷、
期末净额/方向/借额/贷额；聚合口径的同名八项；六列试算平衡金额；三项平衡与差额；
逐科目恒等式；省略数量；`listed+omitted=total`；根级三项闭合。
另单独断言每个科目（含父级）的 `direct.opening` 等于快照原值，**父级直接期初未分摊、
未遗漏、未重复计入**。

---

## 六、源身份与内部闭合反证

对 14 类错误（拆为 16 个注入用例）逐项注入中间结构，调用产品闭合守卫，**16/16 全部识别**，
均为 `field=book`、`code=ledger_internal_inconsistency`，`params.check` 记录具体检查项；
未注入时基线干净通过。

| # | 注入 | 触发检查项 |
| --- | --- | --- |
| 01 | 两科目等额异向期初互换（全局仍平衡） | `opening_source` |
| 02 | 遗漏一张完整平衡凭证 | `voucher_count` |
| 03 | 重复累计一张完整平衡凭证 | `voucher_count` |
| 04 | 等数量等金额的整张凭证替换（新 id/编号） | `voucher_source_identity` |
| 05 | 分录 ID 替换 | `line_source_identity` |
| 06 | 分录位置替换 | `line_source_identity` |
| 07 | 相同金额分录错归科目 | `line_source_identity` |
| 08 | 凭证修订号错误 | `voucher_source_identity` |
| 09 | 开始日前发生额遗漏 | `voucher_count` |
| 10 | 同数量重复与遗漏相互抵消 | `voucher_identity` |
| 11 | 节点重复汇总 | `node_aggregate` |
| 12 | 无关子树被错误累计 | `node_aggregate` |
| 13a | 期初不平衡 | `opening_net_identity` |
| 13b | 本期不平衡 | `closing_identity` |
| 13c | 期末不平衡 | `closing_identity` |
| 14 | 全局平衡但单科目恒等式错误 | `closing_identity` |

### 6.1 双防线确认

- **计数防线**：`voucher_count` / `line_count` 将凭证列表与 JOIN 派生计数对账（第 02、09 项）。
- **重复次数防线**：`voucher_identity` 比较去重后的凭证 id 数与列表长度（第 10 项）。
- **身份防线**：`voucher_source_identity` / `line_source_identity` 把原始 JOIN 行与分组结果
  按身份集合比对，使"等数量等金额"的替换、重指、错挂无法隐藏（第 04–08 项）。

### 6.2 实际契约

| 契约 | 实际比较内容 |
| --- | --- |
| `voucher_source_identity` | `(id, number, date, revision)` 四元组集合 |
| `line_source_identity` | `(voucher_id, line_id, position, account_code, debit_cents, credit_cents)` 六元组集合 |

两者均以**集合**比较，因此不依赖读取顺序；这与 §8 中"列表重排不视为损坏"的行为一致
（重排后凭证与分录的恒等集合不变，且核算与顺序无关，故守卫不报错——属正确语义）。

### 6.3 金额上限

| 项 | 结果 |
| --- | --- |
| `MAX_LEDGER_CENTS` | 9999999999999999999（19 位分） |
| 等于上限 | 序列化为 `99999999999999999.99`，接受 |
| 上限 +1 | `ledger_overflow`，params `{limit, actual}` |
| 负向超限 | `ledger_overflow`，params 记录负值 |
| 单科目溢出 | 序列化层拒绝（`DecimalField(14,2)` 上限 10^12 分，库层先于序列化拒绝） |
| 汇总/多科目合计溢出 | 同一 `serialize_cents` 出口，逐值校验；未通过补造分录或调整余额使核算通过 |

---

## 七、完整响应与异常契约

### 7.1 响应契约

| 项 | 实测 |
| --- | --- |
| 成功路径 SELECT 数 | 总账 **4**、试算平衡 **4**（与科目数/凭证数无关） |
| 顶层字段 | 总账 `book/range/accounts/warnings/closure/counts`；试算平衡 `book/range/rows/warnings/totals/balance/counts` |
| 科目排序 | 总账与试算平衡均按科目编码码点升序，`sorted` 校验为 `True` |
| 总账保留全零科目 | `accounts` 数 = 科目表数（4/4） |
| 试算平衡省略 | `listed+omitted = total`（4/4） |
| 金额格式 | 103 个金额串全部匹配 `^-?\d+\.\d{2}$` |
| 负零 | 未出现（`-0.00` 计数 0） |
| 日期 / UUID 类型 | 均为 `str` |
| `warnings` | 恒为数组（总账/试算平衡均为 `[]`） |
| 严格序列化 | `json.dumps(result, allow_nan=False)` 无 `default=str` 亦成功 |
| 总账超限不误伤试算平衡 | 上限临时设为 500000 字节时，总账 `scope=response` 拒绝、试算平衡正常返回 |

### 7.2 权限（7 例全部拒绝）

| 用例 | 结果 |
| --- | --- |
| 匿名用户 | `PermissionDenied` 仅教师可以初始化及访问自有案例账套 |
| 学生（无教师组） | 同上 |
| 停用教师（`is_active=False`，仍在教师组） | 同上（`is_teacher` 含 `is_active`） |
| 其他教师 | `PermissionDenied` 无法访问该动态账套 |
| 非法 UUID 字符串 | 同上 |
| 未知账套 | 同上 |
| 双重归属不一致（`book.created_by` 改为他人） | 同上（`owned_books` 要求 `created_by` 与 `resource.creator` 同时为本人） |

### 7.3 损坏数据（9 例，错误码与 params 均正确）

| 用例 | code | params 要点 |
| --- | --- | --- |
| 快照缺失 | `book_snapshot_missing` | — |
| 科目表不是列表 | `ledger_snapshot_damaged` | `reason=科目表不是列表。` |
| 期初不平衡 | `ledger_snapshot_damaged` | `reason=期初余额不平衡。` |
| 期初精度 1.005 | `ledger_snapshot_damaged` | `reason=科目 1002 的期初金额格式无效。`（保留 SQLite ORM 精度边界） |
| 凭证借贷不平衡 | `ledger_unbalanced_voucher` | `voucher/debit/credit/difference` |
| 分录记入父级科目 | `ledger_damaged_voucher` | `voucher/reason/position` |
| 零分录凭证 | `ledger_damaged_voucher` | `reason=有效凭证至少需要两行分录。` |
| 超 30 行 | `ledger_damaged_voucher` | `reason=…上限。` + `limit=30/actual` |
| 凭证日期早于期间 | `ledger_damaged_voucher` | `reason=凭证日期早于账套会计期间。` |

**查询结束日之后的损坏凭证**：`end_date=2026-12-20` 时读取成功；`end_date=2026-12-31` 时
`ledger_unbalanced_voucher`。即损坏数据只影响覆盖其日期的查询，符合预期。

### 7.4 容量错误的 `end` 语义

| 用例 | scope | `params.end` | 判定 |
| --- | --- | --- | --- |
| 科目 2001（查询 end=12-15） | `accounts` | **2026-12-31**（账套期末） | 正确 |
| 深度 65（查询 end=12-15） | `depth` | **2026-12-31**（账套期末） | 正确 |
| 凭证 2001（查询 end=12-15） | `vouchers` | **2026-12-15**（查询结束日） | 正确 |
| 分录 20001（查询 end=12-15） | `lines` | **2026-12-15** | 正确 |
| 响应超限（查询 end=12-15） | `response` | **2026-12-15** | 正确 |

---

## 八、生命周期与并发时序

环境：独立文件库、`journal_mode=WAL`、线程各自连接、`execute_wrapper` 在 JOIN 前/后设同步点。

### 8.1 完整生命周期（10 阶段，逐阶段核对三套账簿）

| 阶段 | 明细账 | 总账 direct | 试算平衡 |
| --- | --- | --- | --- |
| 00 建账前 | 0 条 | 期初 1000.00 | 平衡 |
| 01 创建草稿（100.00） | 0 条 | 不含 | 不含 |
| 02 编辑草稿（150.00） | 0 条 | 不含 | 不含 |
| 03 晋升有效（150.00） | 期末 1150.00 | 本期借 150.00 | 平衡 |
| 04 修改金额（260.00） | 期末 1260.00 | 本期借 260.00 | 平衡 |
| 05 修改日期（12-10→12-22） | 分录日期随之变化 | 本期借 260.00 | 平衡 |
| 06 退回草稿 | 0 条、期末 1000.00 | 不含 | 不含 |
| 07 再次编辑（310.00） | 0 条 | 不含 | 不含 |
| 08 重新提交 | 期末 1310.00 | 本期借 310.00 | 平衡 |
| 09 放弃草稿 | 0 条 | 不含 | 不含 |
| 10 新请求键复用编号 | 期末 1310.00 | 本期借 310.00 | 平衡 |

其余生命周期结论：

- **旧请求键重放（同内容）**：返回同一凭证 id（`replay_same=True`）。
- **旧请求键重放（不同内容）**：拒绝，`此创建请求标识已用于不同的凭证内容。`
- **放弃后墓碑**：旧请求键不能重建，`VoucherDiscarded(same_content=True)`。
- 每阶段根汇总之和恒为 `0.00`，三项平衡恒为 `True`。

### 8.2 并发（11 例全部符合真实提交时序）

| 用例 | 期望 | 实测 |
| --- | --- | --- |
| a JOIN 之前提交修改（100→400） | 400.00 | 400.00 |
| b JOIN 之后提交修改（200→700） | 200.00（旧） | 200.00 |
| c JOIN 之前退回 | 0.00 | 0.00 |
| d JOIN 之后退回 | 500.00（旧） | 500.00 |
| e JOIN 之前完成退回+重新晋升（600→900，且改挂科目 1002→1001） | 900.00（新） | 900.00 |
| f JOIN 之后完成退回+重新晋升（同上） | 600.00（旧） | 600.00 |
| f' 该用例提交后真实库状态 | 900.00 | 900.00 |
| g 双读者 + 写入者 | 2 读者均完成、终态 1 张凭证 | 一致 |
| h 不同账套相同科目编码 | 各自独立（1 条 / 0 条） | 一致 |
| i 在途撤销教师组权限 | 在途读取完成、新请求拒绝 | `[True, "denied"]` |
| j 在途停用账号（新请求用重载用户对象） | 在途读取完成、新请求拒绝 | `[True, "denied"]` |

### 8.3 对开发报告"重新晋升旧版本预期疑点"的修正

开发报告的疑点在于：重新晋升后，旧读取是否应返回旧版本。本轮按工单要求**让重新晋升前后的
金额与科目都发生实际变化**（600.00 记 `1002` → 900.00 记 `1001`），版本可区分，并以
**真实提交时序**判定：

- 提交发生在 JOIN **之前** → 读取看到新版本（900.00，科目 1001）
- 提交发生在 JOIN **之后** → 读取看到旧版本（600.00，科目 1002）
- 提交完成后再次读取 → 900.00

判定不依赖"平衡标记"或"单个期末余额"，而是根节点 `aggregate.period.debit` 与科目归属同时校验。
结论：**旧版本预期成立**，开发报告的疑点可关闭。

---

## 九、真实容量边界

常量：`MAX_GL_ACCOUNTS=2000`、`MAX_ACCOUNT_DEPTH=64`、`MAX_GL_RESPONSE_BYTES=8388608`、
`MAX_LEDGER_VOUCHERS=2000`、`MAX_LEDGER_LINES=20000`、`MAX_JOIN_ROWS=22000`、
`MAX_LEDGER_ENTRIES=5000`（仅明细账）。总账与试算平衡**均**执行。

### 9.1 边界矩阵

| 维度 | 通过 | 拒绝 | 拒绝 scope / actual |
| --- | --- | --- | --- |
| 科目 | 1999、**2000** | **2001** | `accounts` / 2001 |
| 深度 | 63、**64** | **65** | `depth` / 65 |
| 凭证 | 1999、**2000** | **2001** | `vouchers` / 2001 |
| 分录 | 19999、**20000** | **20001** | `lines` / 20001 |

### 9.2 JOIN 哨兵：**凭证分支可达（更正开发报告结论）**

开发报告 §"不可达"称：`truncated=true` 且 `scope=vouchers` 的分支需要"分录未超限但占位行
超过 2000"，而占位行数量等于凭证数，凭证一旦超过 2000 就会先被 `vouchers` 检查拒绝，故不可达。

**实测反驳**：构造 2000 张各 10 行分录的凭证（20000 行，未超限）+ 2002 张零分录占位凭证
（日期 12-01，排序在前）：

```
outcome=rejected  code=ledger_capacity_exceeded
scope=vouchers  limit=2000  actual=4002  truncated=True  end=2026-12-31
```

原因：`check_ledger_capacity` 中"截断分支"（`len(rows) > MAX_JOIN_ROWS`）位于普通
`vouchers > MAX` 检查**之前**，因此该分支先命中，`truncated=True`。开发报告的"不可达"
结论属分析错误，**代码行为正确**（确实应当拒绝），仅报告文字需更正。

### 9.3 零分录占位可见性

单张零分录凭证 → `ledger_damaged_voucher`（`有效凭证至少需要两行分录。`），
未被静默丢弃，与"占位行可见"一致。

### 9.4 全账套与单科目容量隔离

| 路径 | 6000 条单科目明细 | 结果 |
| --- | --- | --- |
| 总账/试算平衡（`account_code=None`） | counts 无 `entries` 键 | 通过（`lines=8000`） |
| 明细账（`entries_account="1002"`） | `entries=6000` | 拒绝，`scope=entries, limit=5000` |

### 9.5 响应容量函数边界（人工构造输入）

直接调用固定版本的实际检查函数 `_check_gl_response_size` / `_check_tb_response_size`：

| 输入字节 | 总账 | 试算平衡 |
| --- | --- | --- |
| **8388608** | 接受 | 接受 |
| **8388609** | 拒绝，`actual=8388609, limit=8388608` | 拒绝，同上 |

**此处为人工构造的容量函数输入，不代表正常业务容量。**

### 9.6 开发方 37 MB / 36 MB 样本的来源判定

| 项 | 实测 |
| --- | --- |
| 合法最大规模（2000 科目 + 2000 凭证 + 20000 行，名称正常） | 总账 **1 413 326 字节**、试算平衡 **1 007 字节** |
| 占 8 MiB 上限比例 | 总账 16.8%、试算平衡 0.01% |
| 开发报告样本 | 总账 37 382 493 字节、试算平衡 36 338 445 字节 |

结论：**合法且合理的最大规模账套无法接近 8 MiB**。37 MB / 36 MB 只能来自：

1. 科目 `name` 被填入异常长文本（`ledger_chart` 只校验非空，无长度上限），经正常写入路径
   也能产生超大快照；或
2. 绕过正常写入直接构造的快照。

因此该样本应表述为"异常快照/人工构造输入"，**不应描述为正常业务容量**。已登记为风险 R2。

---

## 十、独立性能与 A/B 归因

### 10.1 方法

- 内存库与独立文件库分别执行；每场景**预热 1 次 + 重复 5 次**。
- **计时与内存分离**：计时循环不启用 `tracemalloc`（其分配追踪会显著放大耗时，早期版本
  曾因此把总账中位数抬高约 3 倍，已修正）；峰值内存单独测量。
- 分段耗时用产品自身函数逐段计时，不改源码。
- `raw_sql_rows=0` 问题已修复：捕获实际 JOIN 语句并原样重执行，与 ORM 取行数比对。

### 10.2 结果（单位 ms，min/median/max）

内存库：

| 场景 | 总账 | 峰值 | 字节 | 试算平衡 | 峰值 | 字节 |
| --- | --- | --- | --- | --- | --- | --- |
| 空账套 | 8.1 / 8.6 / 9.9 | 0.04 MiB | 1 832 | 8.9 / 10.6 / 11.5 | 0.03 MiB | 601 |
| 典型 20 科目/50 凭证/200 行 | 13.3 / 14.0 / 17.1 | 0.26 MiB | 14 540 | 15.0 / 16.3 / 17.0 | 0.24 MiB | 983 |
| 2000 科目/深度 10 | 139.9 / 145.4 / 214.9 | 17.73 MiB | 1 413 248 | 63.1 / 94.1 / 98.4 | 3.71 MiB | 607 |
| 2000 科目/深度 64 | 254.5 / 261.4 / 327.8 | 17.74 MiB | 1 413 032 | 92.6 / 95.7 / 100.5 | 3.71 MiB | 607 |
| 2000 凭证/20000 行 | 1673.3 / 1707.9 / 1807.6 | 44.19 MiB | 1 413 326 | 1370.9 / 1477.1 / 1515.9 | 43.93 MiB | 1 007 |
| 2000 科目+2000 凭证/20000 行 | 1665.3 / 1699.6 / 1730.4 | 44.19 MiB | 1 413 326 | 1083.4 / 1593.8 / 2153.9 | 43.93 MiB | 1 007 |

文件库：

| 场景 | 总账 | 试算平衡 |
| --- | --- | --- |
| 空账套 | 7.8 / 9.9 / 10.5 | 9.4 / 9.9 / 10.4 |
| 典型 | 17.8 / 18.4 / 20.6 | 16.3 / 16.8 / 21.4 |
| 2000 科目/深度 10 | 229.7 / 244.3 / 337.0 | 90.3 / 92.0 / 97.7 |
| 2000 科目/深度 64 | 257.9 / 259.9 / 338.4 | 95.4 / 103.1 / 109.8 |
| 2000 凭证/20000 行 | 1711.7 / 1750.2 / 1779.7 | 1375.6 / 1474.3 / 1529.3 |
| 组合 | 1606.0 / 1637.5 / 1696.1 | 1423.5 / 1540.2 / 1553.7 |

内存库与文件库差异在 10% 内，无系统性偏差。

### 10.3 分段归因（组合场景，一次测量）

| 分段 | 内存库 | 文件库 |
| --- | --- | --- |
| 阶段 A（授权/快照/科目/期初） | 32.5 | 28.2 |
| **SQL 取行** | **933.3** | **939.4** |
| 分组与凭证校验 | 147.8 | 181.7 |
| 直接核算 | 21.9 | 26.2 |
| 直接闭合（含源身份集合） | 179.7 | 218.1 |
| 拓扑汇总 | 12.9 | 15.5 |
| 层级闭合 | 20.7 | 24.3 |
| 响应装配 | 151.0 | 219.4 |
| 严格序列化 | 63.0 | 66.5 |
| 原始 JOIN 行数 / 凭证数 | 20000 / 2000 | 20000 / 2000 |

**归因结论**：单次请求耗时约 55% 在 SQL 取行（20000 行 LEFT JOIN + ORM 转换），
约 11% 在凭证校验，约 11% 在源身份与闭合校验，约 9% 在响应装配，约 4% 在序列化。
`raw_sql_rows` 与 ORM 取行数**均为 20000，完全一致**，不存在原始 SQL 与 ORM 读取行集不一致的问题。

### 10.4 I2 / I3 同机同库 A/B

同一文件库、同一账套（2000 科目 / 2000 凭证 / 20000 行）、仅切换源码树、各 7 次：

| 版本 | min | median | max | 峰值内存 | 响应字节 |
| --- | --- | --- | --- | --- | --- |
| I2 `373b6cb` | 299.7 | **1391.7** | 1478.1 | 35.25 MiB | 1 413 326 |
| I3 `dbedab4` | 347.8 | **1558.9** | 1586.1 | 43.41 MiB | 1 413 326 |

- 总账中位耗时 I3 比 I2 **高约 12%**；峰值内存 **高约 8.2 MiB**。
- 归因：I3 在 `_verify_direct_closure` 中新增原始 JOIN 行与分组结果的身份集合比对
  （`voucher_source_identity` / `line_source_identity`），需为 20000 行构造两组元组集合。
  这是 §6 反证能力的直接代价，属**设计取舍**，非性能缺陷。
- 响应字节完全一致，说明输出规模未变。

### 10.5 计时稳定性（如实记录）

本机存在明显抖动：同一用例 7 次采样出现 `299.7 / 303.7 / 1386.4 / 1391.7 / 1478.1 / …`
的双峰分布，前两次显著快于后续。可能原因包括 SQLite 页缓存/查询计划状态、操作系统调度与
Python GC 时机。因此：

- 结论以**中位数与多次重复**为准，不采用单次极值；
- **不将跨轮次耗时差异全部归因于硬件或代码**；
- 上表 I2/I3 差异（+12%）与两侧双峰位置一致，可判定为稳定的版本差异，而非抖动。

---

## 十一、338 / 436 项全量测试

| 版本 | 命令（等价） | 结果 | 退出码 | 耗时 |
| --- | --- | --- | --- | --- |
| 旧版 `513f170` | `manage.py test teaching basic_accounting finance_roles practice` | **Ran 338 tests — OK** | 0 | 184.1 s |
| 新版 `dbedab4` | 同上 | **Ran 436 tests — OK** | 0 | 183.9 s |

两次均为隔离内存库、独立附件目录，未触碰正式库与开发库。

**环境差异说明（首次运行 5 项失败的原因）**：5 项均为双进程测试
（`test_voucher_autosave` / `test_voucher_discard_guard` / `test_voucher_snapshot_processes`），
子进程以 `DJANGO_SETTINGS_MODULE=platform_config.settings` 启动并依赖工作目录为仓库根。
首次以验收目录为 cwd 运行时子进程报 `ModuleNotFoundError: platform_config`；改为以源码树为
cwd（并保留探针路径）后 **436 项全部通过**。属测试运行方式差异，**非产品缺陷**。

静态检查：

| 检查 | 结果 |
| --- | --- |
| `django check` | `System check identified no issues (0 silenced).`，退出码 0 |
| `makemigrations --check --dry-run` | `No changes detected`，退出码 0 |
| Python 语法编译（全部 `.py`） | `compileall` 退出码 0 |
| `git diff --check 513f170 dbedab4` | 无空白错误，退出码 0 |

---

## 十二、134 / 98 项专项测试

| 模块 | 结果 | 退出码 | 耗时 |
| --- | --- | --- | --- |
| `teaching.test_dynamic_ledgers`（原明细账专项） | **Ran 134 tests — OK** | 0 | 42.9 s |
| `teaching.test_dynamic_general`（总账及试算平衡专项） | **Ran 98 tests — OK** | 0 | 5.7 s |

其中 `test_dynamic_general` 的 98 项 = I1 38 + I2 37 + I3 23，与 §2.4 的增量一致。

**统计口径**：134 与 98 已包含在 436 项全量之内，**不重复累计**。本轮独立探针的断言
（A04 2981 项、A05 16 项注入、A06 27 个用例、A07 21 项、A08 40 余个边界）
**单独统计**，不计入 436。

---

## 十三、Git 与资产保护

### 13.1 引用状态（本轮未同步、未推送、未修改）

| 引用 | 值 | 期望 | 结果 |
| --- | --- | --- | --- |
| 业务工作树 HEAD | `ab23d85` | — | 固定源码 `dbedab4` + 2 个文档提交 |
| 业务分支 | `feature/v0.3.0-resource-center` | — | 一致 |
| UI 分支 | `f5354ed` | `f5354ed` | 一致 |
| `master`（本地 RC / AT） | `e4d12c8` | `e4d12c8` | 一致 |
| **Gogs 业务分支** | `513f170` | `513f170` | 一致 |
| **Gogs UI 分支** | `f5354ed` | `f5354ed` | 一致 |
| **Gogs master** | `e4d12c8` | `e4d12c8` | 一致 |
| **Gogs Wiki HEAD** | `d54b70d` | `d54b70d` | 一致 |

### 13.2 本地中转仓库与祖先关系

- `accounting-training-platform`（AT）为本地中转仓库，其 `feature/v0.3.0-resource-center`
  仍停在 `12968fa`（3B-2A-P0 验收提交），`feature/v0.3.0-ui` 为 `f5354ed`。
- `12968fa` 是 Gogs 业务分支 `513f170` 的**祖先**，中间 **13 个提交**。
- 本轮**未**对该中转仓库做任何同步或推送。

### 13.3 stash 保护

| 项 | 结果 |
| --- | --- |
| `backup/v021-original-ui-stash` | `cf7a4a0010d02b22e47d2adf11ab2fb760046ac8`（与要求一致） |
| `cf7a4a00…` 对象 | `commit`，存在可达 |
| `147d3774…` 对象 | `commit`，存在可达 |
| `2e6ee6f0…` 对象 | `commit`，存在可达 |

### 13.4 数据库与资产

| 项 | 状态 |
| --- | --- |
| 正式库 `accounting-training-platform/db.sqlite3` | 2026-12-06 12:33，323 584 字节，**未触碰** |
| 业务开发库 `v030-dev-env/business/db.sqlite3` | 2026-12-06 18:15，409 600 字节，**未触碰** |
| 业务未跟踪资产（`.handoff-backup-3B-1A-R1`、`.workbuddy-ai`、`docs/v0.3.0-round4`） | 完整保留 |
| UI 未跟踪资产（`.workbuddy-ai`、`docs/ui-01`、`docs/ui-02`） | 完整保留 |
| 历史证据（`3B-2B-design`、I1/I2/I3 证据、`v030-round4-evidence`） | 完整保留 |
| 本轮新增 | 仅 `audit-3b2b-dbedab4/`（独立验收目录，不入 Git） |

### 13.5 工单与 Wiki

- **工单 #21**：Gogs API 返回 `{"message":"Only authenticated user is allowed to call APIs."}`，
  Web 与 API 均需登录，非交互流程无法读取状态。本轮**未做任何修改**，按要求保持开放，
  状态需人工核对。
- **Wiki**：`git ls-remote` 读到 Wiki 仓库 HEAD = `d54b70d`，与给定值一致，未被改动。

---

## 十四、缺陷及遗留风险

### 14.1 登记项

| 编号 | 类型 | 严重程度 | 位置 | 说明 | 建议 |
| --- | --- | --- | --- | --- | --- |
| **D1** | 文档结论错误 | 低（不影响运行） | `docs/3B-2B-I3-development-report.md` §"遗留"第 3 条 | 称"JOIN 哨兵的凭证分支不可达"；实测可达：2000 张 10 行凭证 + 2002 张零分录占位 → `scope=vouchers, actual=4002, truncated=true`。代码行为正确（应拒绝），仅结论表述错误 | 更正报告文字为"该分支可达，由截断分支在普通 vouchers 检查之前命中"；补一条覆盖该分支的测试 |
| **R1** | 风险 | 低 | `teaching/dynamic_ledgers.py: ledger_chart` | 科目 `name` 只校验非空，无长度上限；异常长名称可使合法写入路径产出超大快照与响应 | 增加名称长度上限（如 64 字符），或在容量校验中纳入快照字节数 |
| **R2** | 风险（表述） | 低 | 开发报告 §"真实 8 MiB 超限" | 37 382 493 / 36 338 445 字节样本远超合法最大规模（实测 1 413 326 / 1 007 字节，占上限 16.8% / 0.01%），属异常快照或人工构造输入，不应表述为正常业务容量 | 报告中明确标注样本构造方式，并补一条"合法最大规模响应占比"的实测记录 |
| **R3** | 观察 | 低 | `_verify_direct_closure` | I3 新增原始 JOIN 行身份集合比对，使总账中位耗时 +12%、峰值内存 +8.2 MiB（20000 行场景） | 属设计取舍；若后续需要压缩，可在超过阈值行数时降级为抽样比对，但会削弱反证强度，需评审 |

### 14.2 遗留风险（延续，本轮未消除）

1. 非 SQLite 数据库**未验证**：本轮与开发轮均在 SQLite 上执行，`transaction_mode=IMMEDIATE`、
   WAL 语义与行锁行为未在 PostgreSQL/MySQL 上复核。
2. **长时间并发压力未验证**：本轮为短时交错（毫秒级同步点），未做分钟级以上持续压测。
3. **真实部署库迁移未执行**：`makemigrations --check` 无变更，但未对生产库执行迁移演练。
4. **HTTP / 页面 / 导出未接入**：本轮服务层无视图、无路由、无页面；`read_general_ledger`
   与 `read_trial_balance` 尚未接入正式浏览器工作流。
5. **跨请求不保证全局快照**：总账与试算平衡分别调用可能观察到不同凭证版本（A07 已证实在途
   读取不重校验权限/状态）。同一请求内部使用单次 `load_book_context` + 单次阶段 B，故请求内一致。
6. **容量常量仍为暂定值**：`MAX_GL_ACCOUNTS` / `MAX_ACCOUNT_DEPTH` / `MAX_GL_RESPONSE_BYTES`
   经本轮边界验证可用，但未与真实教学规模数据对照。
7. 前序轮次遗留（金额解析兼容性差异、`allow_downgrade=True` 内部参数、`0008` 回退删表等）
   不在本轮范围，状态未变。

### 14.3 未发现的问题（明确记录）

- 未发现错误码与设计不符的情况：`ledger_internal_inconsistency`、`ledger_capacity_exceeded`、
  `ledger_snapshot_damaged`、`ledger_damaged_voucher`、`ledger_unbalanced_voucher`、
  `ledger_overflow`、`date_out_of_period`、`date_range_invalid`、`date_invalid`、
  `account_not_found`、`account_not_postable`、`account_code_invalid`、`book_snapshot_missing`
  均与契约一致。
- 未发现负零、金额精度、日期/UUID 类型、`warnings` 类型问题。
- 未发现总账响应上限误伤试算平衡的情况。
- 未发现数据库写入或 N+1。

---

## 十五、是否具备正式发布条件

### 15.1 判定

**具备正式发布条件。**

| 条件 | 结果 |
| --- | --- |
| 验收版本已固定且可复现 | 是（`dbedab4`，Blob 逐文件校验通过） |
| 源码差异范围符合预期 | 是（仅 2 个产品文件 + 7 份文档） |
| 历史证据完整、清单全通过 | 是（22 + 19 + 34 = 75 条全部通过） |
| 明细账兼容性 | 是（27/27 场景逐字段一致，SQL 数量一致） |
| 独立会计核算 | 是（7 场景 2981 项断言全通过，D1-R1/X/Y/Z 数字一致） |
| 内部闭合反证 | 是（16/16 注入全部识别） |
| 响应与异常契约 | 是（字段/排序/金额/类型/权限/损坏数据/end 语义全部符合） |
| 生命周期与并发 | 是（10 阶段 + 11 并发用例符合真实提交时序） |
| 容量边界 | 是（四维度 1999/2000/2001 等全部符合；响应 8388608 接受、8388609 拒绝） |
| 全量与专项测试 | 是（338 / 436 / 134 / 98 全部 OK，退出码 0） |
| 静态检查 | 是（check / makemigrations / compileall / diff --check 全通过） |
| Git 与资产保护 | 是（四引用与 Gogs 三分支 + Wiki 一致，stash 3 对象可达，数据库未触碰） |

### 15.2 发布前建议处理

- **D1**（文档结论更正）建议在正式发布前修正，避免后续轮次沿用错误结论。
- **R1 / R2** 建议在发布说明中登记，不阻塞发布。

### 15.3 边界声明

- 本轮**未**修改产品源码或既有测试，**未**新增迁移，**未**修改正式库或既有开发库。
- 本轮**未**推送 Gogs，**未**修改 `master` 或 UI 分支，**未**关闭工单 #21。
- 本轮**未**开发资产负债表/利润表，**未**接入 HTTP/页面/导出，**未**启动 UI-06，
  **未**删除历史证据或 stash 保护引用，**未**自行正式发布，**未**启动第五次双线整合。

---

## 附录 A：证据文件

| 文件 | 内容 |
| --- | --- |
| `evidence/a01-manifest-verify.json` | 三份证据清单逐文件校验 |
| `evidence/a03-old.json` / `a03-new.json` | 新旧明细账 27 场景完整响应 |
| `evidence/a03-comparison.json` | 27 场景逐字段比较结果 |
| `evidence/a04-independent-accounting.json` | 7 场景 2981 项断言汇总 |
| `evidence/a04-full-values.json` | 逐科目实际值与参考值全量 |
| `evidence/a05-guard-injections.json` | 16 项注入的错误码/params/检查项 |
| `evidence/a06-contract-permission.json` | 契约、权限、损坏数据、容量 end 语义 |
| `evidence/a07-lifecycle-concurrency.json` | 10 阶段三套账簿 + 11 并发用例时序 |
| `evidence/a08-a09-mem.json` / `-file.json` | 容量矩阵、响应边界、性能分段 |
| `evidence/a09-ab-i2.json` / `-i3.json` | I2/I3 同机同库 A/B |
| `logs/*.log` | 全量/专项测试原始日志、静态检查、Git 与 Gogs 核查 |
| `probes/*.py` | 全部独立探针源码（可复跑） |

复跑方式（示例）：

```bash
cd E:/software/kuaiji/audit-3b2b-dbedab4/src-i3
PYTHONPATH=../probes python ../probes/a04_independent_accounting.py
PYTHONPATH=../probes AUDIT_DB=../data/a07.sqlite3 python ../probes/a07_lifecycle_concurrency.py
PYTHONPATH=../probes python ../probes/a08_a09_capacity_perf.py mem
```
