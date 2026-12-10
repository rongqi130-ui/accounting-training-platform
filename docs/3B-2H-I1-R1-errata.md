# 3B-2H-I1-R1 勘误：公共安全层专项修复

- 性质：**勘误与修复记录**。不覆盖原始设计、开发报告与实验记录
- 基线：`74d1d2359ff61db3a4d31745621c5a13eadd70b3`
- 修复对象：H-I1 开发报告及其原始证据中与源码或已批准契约不符的描述

---

## 一、7 项测试夹具调整已获人工批准

**原状态**：H-I1 实施补充说明（`docs/3B-2H-D1-implementation-notes.md`）记录了「F04 与既有 7 项测试冲突，待人工裁决」，开发报告第十四节说明按「方案 A」改造造数据方式。

**问题**：方案 A 在实施时**尚未获得书面批准**，只标注为「经人工批准」。

**本次裁决**：F05 正式批准方案 A。允许调整的七项测试限定为：

1. `test_account_count_boundaries`
2. `test_depth_boundaries`
3. `test_period_damage_beats_account_capacity`
4. `test_account_capacity_beats_tree_damage`
5. `test_depth_capacity_beats_opening_damage`
6. `test_new_caps_do_not_affect_account_ledger`
7. `test_depth_64_accepted_and_65_rejected`

**实测审核**（`f05-fixture-audit.json`）：

| 检查项 | 结果 |
| --- | --- |
| 七项测试的断言行**逐行**比较 | **7/7 完全一致** |
| 全文件断言总数 | `5dcf29a8` 377 → `74d1d235` 377，**不变** |
| 测试方法数 | 98 → 98，**不变** |
| 生产代码是否存在跳过参数 | `skip_ledger_capacity` / `bypass` **均不存在** |
| `test_dynamic_ledgers.py` Blob | 仍为 `7c1243d4…`，**未改动** |

七项测试的方法体确实变化（`body_changed=True`），变化仅限首行 `chart_case(...)` 改为 `self.book_with_accounts(...)`，断言一行未动。

---

## 二、实施补充说明中的「91 通过 / 7 失败」属于早期状态

**原文**（`docs/3B-2H-D1-implementation-notes.md` F04 冲突节）：

> 原总账及试算平衡 98 项 — **91 通过，7 失败**

**说明**：这是**方案 A 尚未实施前**的中间状态记录。方案 A 实施后，98 项全部通过，全量 498 项全部通过。

该记录**保留原样**（作为冲突发现的历史证据），但不应被当作当前状态引用。当前状态以本文与开发报告为准。

---

## 三、原 f10 竞态实验的实际问题与修复结果

### 3.1 原实验的三个探针缺陷

| # | 缺陷 | 证据 |
| --- | --- | --- |
| 1 | **调用两次 `read_snapshot_guarded`**，暂停点在两次调用之间，而非同一次调用内部 | `f01a-reproduce.json → root_cause.old_probe_calls_read_twice = 2` |
| 2 | 用 `execute()` 的返回值判断行数，而它返回 cursor，**永真** | `f01b` 早期输出 `load_rows=1` 出现在所有被拒绝场景 |
| 3 | 用 `cursor.fetchall()` **消费了产品 cursor**，导致产品自己的 `fetchone()` 拿到 `None` | 场景 D 出现 `load_rows=1` 却报 `replaced_between_reads` |

### 3.2 缺陷 1 的后果（最关键）

原实验记录：

| 场景 | 原记录 | 来源 |
| --- | --- | --- |
| A | `ledger_capacity_exceeded` / `snapshot_accounts` | **第 2 次调用的第一次探测** |
| B | `ledger_capacity_exceeded` / `snapshot_total` | 同上 |
| C | `book_snapshot_missing` | 同上 |
| G | `ledger_capacity_exceeded` / `snapshot_accounts` | 同上 |

复现实测：第 2 次调用**只执行 1 条 SQL 就抛错**，`load_statements = 0`——第二条条件读取**从未执行**。

因此原记录**不能证明**「探测通过 → 条件读取零行」这条契约，它只证明了「重新探测会发现超限」。

### 3.3 修复后的正确实验

`f01b-race.json` 使用 `connection.execute_wrapper` 在**单次调用内部**拦截，暂停点位于「第一次探测已返回」与「第二条条件读取 execute 之前」。

实测（WAL 与 delete 两种日志模式一致）：

| 场景 | probe | load | load 行数 | 结果 |
| --- | --- | --- | --- | --- |
| **A** accounts 超 4 MiB | 1 | 1 | **0** | `ledger_snapshot_damaged` / `replaced_between_reads` |
| **B** 总超 8 MiB | 1 | 1 | **0** | 同上 |
| **C** 解除归属 | 1 | 1 | **0** | 同上 |
| **D** 替换为合法内容 | 1 | 1 | **1** | **成功**，30 科目 |
| **G** 双超 | 1 | 1 | **0** | 同上 |
| **I** 归属变更 | 1 | 1 | **0** | 同上 |
| **J** 删除后新 ID | 1 | 1 | **0** | 同上 |
| **E** 其他教师 | — | — | — | 授权失败，**快照 SQL 0 条**（总 2 条） |
| **F** 未知账套 | — | — | — | 同上 |
| **H** 探测前已双超 | — | — | — | `ledger_capacity_exceeded` / `snapshot_accounts` |

**结论**：产品实现**正确**，无需修改。修复的只是探针与证据。

### 3.4 小时序差异（delete 模式）

`delete`（rollback journal）模式下事件顺序为：

```
reader_enter → probe_completed → writer_begin → reader_resume
→ guarded_select_begin → writer_committed → guarded_select_end → reader_result
```

`writer_committed` 晚于 `reader_resume`——这是 SQLite 锁语义的真实表现（写者需等读者释放读事务），**不是异常**。WAL 模式下 `writer_committed` 在 `reader_resume` 之前。两种模式下最终结果完全一致。

---

## 四、案例发布路径的真实源码依据

### 4.1 原报告的表述

H-I1 开发报告第十五节：

> `case_design.py` 未改的原因：F03 要求的「案例发布/版本生成」写入最终都经 `initialize_book` 落地

### 4.2 实际源码事实

**产品中不存在「正式发布 → 生成 Case 版本」的服务函数。** 实测：

| 检查 | 结果 |
| --- | --- |
| `teaching/resource_views.py`、`case_editor_views.py`、`case_design.py`、`accounting_books.py` 中 `Case.objects.create` / `versions.create` / `def publish(` | **均为 0 次** |
| 编辑器步骤 | 仅 `company / accounts / businesses / documents / answers / check` 六步 |
| `check` 步骤行为 | 只渲染 `completeness_issues`，**不保存任何对象** |
| `Case`（版本）记录来源 | 数据迁移或外部导入；代码库无创建路径 |

### 4.3 准确的表述

F02 要求的「正式发布入口」实际落在 `initialize_book` 的两条来源路径：

| 路径 | 校验结果（实测） |
| --- | --- |
| `version_id`（版本快照）+ 120 字符名称 | **成功** |
| `version_id` + 121 字符名称 | **拒绝**，`invalid_book_source` |
| `draft_revision` + 孤立代理字符 | **拒绝**，`invalid_book_source` |
| `draft_revision` + 全空格名称 | **拒绝**（「名称、类型或余额方向无效」） |
| 直接服务调用 + 200 字符名称 | **拒绝**（绕过表单仍受校验） |
| 历史超长草稿打开 + 复制 | **允许**，200 字符原样保留 |
| 修正历史名称后初始化 | **成功** |
| 拒绝后 | **无新增账套** |

因此 **`case_design.py` 确实无需修改**，但原报告的理由表述不够准确：不是「发布必然经 `initialize_book`」，而是「**产品里没有独立的版本生成写入路径**，两条真实来源路径都已受校验」。

---

## 五、J 场景与原任务要求的差异

### 5.1 原报告

H-I1 开发报告第七节：

> **J** 超限快照直接读取 — 拒绝 `snapshot_accounts`

### 5.2 与原任务的差异

F01-D 对 J 的要求是「**探测后删除快照并重新创建新 ID**」，并「必须确认绑定旧 `snapshot_id` 能够拒绝错误读取新快照」。

原报告记录的 J 只是「提前构造超限快照后读取」，**未覆盖删除重建与旧 ID 绑定**。

### 5.3 修复后的 J（`f01b-race.json`）

```
探测（旧 snapshot_id）→ 通过
→ 写线程：旧行 book_id 置空 + 预置新 ID 行挂到同一账套
→ reader_resume
→ 条件读取（绑定旧 id + book_id + 双谓词）→ 0 行
→ ledger_snapshot_damaged / replaced_between_reads
```

实测 `load 行数 = 0`，证明**绑定旧 `snapshot_id` 确实拒绝了新 ID 快照**。

---

## 六、资源无关参数与账套授权的边界

### 6.1 已确认的边界

| 层 | 是否使用 `book_id` | 对自有/他人/未知账套 | 结论 |
| --- | --- | --- | --- |
| 方法判定（非 GET → 405） | 否 | 完全相同 | 不构成探测通道 |
| 查询串字节（4096） | 否 | 完全相同 | 同上 |
| 参数重复 / 单值长度 | 否 | 完全相同 | 同上 |
| 授权（`load_book`） | **是** | 未授权一律 404 | 参数错误不会抢先 |

实测（`f04-guard.json`）：

| 查询串 | 4095 | 4096 | 4097 |
| --- | --- | --- | --- |
| 结果 | 通过 | 通过 | **400** |

| 参数值字符数 | 255 | 256 | 257 |
| --- | --- | --- | --- |
| 结果 | 通过 | 通过 | **400** |

### 6.2 一个必须澄清的点

**4096 字节限制与 Django 字段数量限制是两条独立防线，前者不必然阻止后者。**

- `check_query_guards` 在访问 `request.GET` **之前**测原始查询串字节；
- Django 的 `DATA_UPLOAD_MAX_NUMBER_FIELDS` 在**解析阶段**生效；
- 实测：2269 字节、340 个短字段的查询串**通过**本层检查（未超 4096），随后由 Django 正常解析；
- 若字段数超过 Django 上限，会抛 `TooManyFieldsSent`（`SuspiciousOperation` → 400）。

**不宣称**「4096 字节限制必然阻止字段数量超限」。本轮**未修改** `DATA_UPLOAD_MAX_NUMBER_FIELDS`。

---

## 七、旧公开服务与安全内部路径的区别

| 项 | 旧公开服务 | HTTP 安全内部路径 |
| --- | --- | --- |
| 入口 | `read_*`（公开签名） | `ledger_response` → `load_book` + `authorized_context` + `ledger_from_context` |
| 业务 SELECT | **4** | **5**（多一次快照容量探测） |
| 快照读取 | `load_snapshot` → ORM | 探测 + 带双谓词的条件读取（裸游标） |
| 名称 120/480 限制 | **不施加** | **施加** |
| 科目数 2000 / 深度 64（明细账） | **不施加** | **施加** |
| 快照存储 4/8 MiB | **不施加** | **施加** |
| 响应 8 MiB | 施加 | 施加（在 API 层对实际字节再判一次） |
| 核算、汇总、闭合 | 同一套函数 | **完全复用**（实测返回值一致） |

**实测确认复用完整**（`f06b-reuse.json`）：

| 检查 | 结果 |
| --- | --- |
| 公开服务 SELECT | 4 |
| 内部路径 SELECT | 5 |
| 内部路径写语句 | 0 |
| 授权失败时快照 SQL | 0 |
| 三接口调用前后凭证/分录计数 | 不变（只读） |
| 内部与公开的总账返回值 | **完全相同** |

---

## 八、其他与实际不符的描述

| # | 位置 | 原描述 | 实际 |
| --- | --- | --- | --- |
| 1 | H-I1 报告 §14.1 | 七项测试「经人工批准，方案 A」 | 当时为**待裁决**，本次 F05 才正式批准 |
| 2 | H-I1 报告 §20-4 | 「A–J 十场景用产品函数复现」 | 十场景**名称**正确，但 A/B/C/G/I/J 的暂停点错了（见第三节） |
| 3 | H-I1 报告 §17 | `ledger_response` 顺序描述为 `load_book → authorized_context → ledger_from_context → success_response` | 正确，无变化 |
| 4 | 实施补充 §F03 | 「案例发布/版本生成经由初始化路径覆盖」 | 应表述为「产品无独立版本生成路径」（见第四节） |

---

## 九、不通过修改历史证据消除矛盾

原始 `3B-2H-I1-evidence/` 下的 `f10-race.json`、`f02-f15-summary.json`、开发报告**全部保留原样**，不修改、不删除。

本勘误与 `3B-2H-I1-R1-evidence/` 下的新证据**并存**，由本文件说明二者的关系：

- 原始证据记录的是「当时探针的实际行为」；
- 本勘误指出该行为**不能支撑**其声称的契约；
- 新证据用正确方法支撑了契约。

---

## 十、本轮修复清单

| 项 | 类型 | 是否改产品代码 |
| --- | --- | --- |
| F01 竞态探针（三个缺陷） | **探针/证据修复** | **否**（产品正确） |
| F02 案例发布路径核查 | 源码事实澄清 + 文档勘误 | **否**（无独立发布入口） |
| F03 初始化安全补核 | 验证（11 项全部通过） | 否 |
| F04 参数与响应反证 | 验证 + 证据补齐 | 否 |
| F05 七项夹具审核 | 审核（断言逐行一致） | 否 |
| F06 双版本兼容对照 | 验证（20/20 一致） | 否 |
| F07 本勘误 | 文档 | 否 |
