# 3B-2H-I1-R2 勘误

> 本文不覆盖、不改写 3B-2H-I1-A 原始独立验收报告与证据。
> 原始报告 `evidence/3B-2H-I1-acceptance-report.md`（SHA256 `ab5337e0…324014ef`）
> 与证据清单（SHA256 `d462c025…6480f38d`，71 条 / 7 369 035 字节）保持原样。
> 本文只登记本轮复核确认的偏差、根因与处置。

修复提交：`be8ff5cc665e10a4f0a17337a231cc8771581be1`
（tree `90c656bb98d73a25a5944ea89fcc4c25b4fd7a96`，父 `a5eddb0b…`）

---

## 1. 敏感金额公开字段与原安全契约的冲突及修复

### 1.1 原状（验收未拦截，属验收遗漏）

原始报告 §7.3 把「敏感金额」一行判为 **OK（params 属契约内公开字段）**。该判定只验证了「没有泄漏路径 / SQL / traceback」，**没有按安全契约逐字段核验**，因此把 `voucher` / `debit` / `credit` / `difference` 的透传误判为合规。

用真实不平衡凭证经完整安全路径复现（`probes/r2_f01_before.py`），修复前对外响应：

```json
{"error":{"code":"ledger_unbalanced_voucher","message":"该账套存在问题凭证。",
 "field":"book",
 "params":{"voucher":"6f05254c-df17-4483-a3da-6fa1099ac6ac",
           "debit":"12345.67","credit":"12000.00","difference":"345.67"}}}
```

凭证 UUID 与三项核算金额全部出现在 500 响应体中。`ledger_overflow` 同时透传 `limit=9999999999999999999`、`actual=10000000000000000000`。

### 1.2 正式裁决后的规则

| 错误类 | 公开字段 |
| --- | --- |
| 500 类（`ledger_unbalanced_voucher` / `ledger_overflow` / `ledger_internal_inconsistency`） | 仅 `code` + 固定中文文案 + `field`，`params` 恒为 `null` |
| 500 类中已批准原因标识（`ledger_snapshot_damaged` / `ledger_damaged_voucher`） | 仅额外公开 `reason_code`（取自固定词表） |
| 422 容量类（`ledger_capacity_exceeded`） | 保留 `scope` / `limit` / `actual` / `end` / `truncated` / `label` |
| 400 类参数/日期类 | 语义不变 |

**不修改**服务层 `ValidationError` 的 code / params / message，也**不修改**任何核算诊断与闭合检查——只收紧 HTTP 投影（`from_validation_error` / `sanitize_params` / `error_response`）。

### 1.3 修复中另外发现的两个真实缺陷

这两个缺陷在原始验收 §7.3 同样被判为 OK，实际均不成立：

**(a) 科目名称原因码被静默丢弃。**
`authorized_context` 产生 `reason="科目名称无效：too_many_chars。"`，而 `public_reason_code` 只按中文片段匹配，`REASON_CODES` 也不含 `too_many_chars` / `too_many_bytes` / `invalid_unicode` / `blank`（它们定义在 `NAME_REASON_CODES`）。结果：**该路径的 500 响应丢失全部 `reason_code`**。原始报告 §8.5 记录的是服务层原始 `params`，未继续验证公共响应，因此未发现。

修复：`PUBLIC_REASON_CODES = REASON_CODES | NAME_REASON_CODES`，并在片段表中补四个标识符。`replaced_between_reads` 等原有标识不受影响。

**(b) 容量 `actual` 无上界约束。**
`sanitize_params` 只校验 `scope`/`limit`/`label` 互相一致，`actual` 可为任意 `int`，10^40 会被原样回显。修复：`actual` 超过 `MAX_PUBLIC_ACTUAL`（`max(8 MiB, MAX_JOIN_ROWS+1) × 64` = 536 870 912）即剔除——该阈值远高于任何真实容量计数，不会影响合法诊断。

### 1.4 错误序列化失败的安全降级

原实现若 `params` 中混入不可 JSON 化的对象，`json.dumps` 会向外抛 `TypeError`。现统一降级为最小固定 `internal_error` / 500，与 16 KiB 超限走同一分支，**降级响应不复用任何原始不安全字段**。

### 1.5 原始日志口径

本轮未新增日志写入。受控诊断仍可留在进程日志，但公共响应不含凭证正文、金额、密码、Cookie 或 CSRF 值——已由 `test_raw_text_path_sql_and_free_form_are_not_echoed` 覆盖（含 `password=`、`csrfmiddlewaretoken=`、`sessionid=` 字样）。

---

## 2. 非 SQLite 后端缺少显式守卫及修复

原 `read_snapshot_guarded` 直接执行 SQLite 专属 `length(CAST(x AS BLOB))`，全文无 `connection.vendor` 判断（原始报告 §3.2 缺陷 D-1，P2）。

修复后：

- `SUPPORTED_VENDORS = frozenset({"sqlite"})`；入口第一行调用 `_vendor_guard()`。
- 非支持后端在**任何 SQL 执行之前**抛 `internal_error`，对外为固定 500 最小响应（`code=internal_error`，`params=null`）。
- **最终采用的错误码：`internal_error`**（已登记的固定分类，不新增对外词汇）。
- 不传播数据库异常、连接串或 SQL；**不存在**回退到无容量保护的 ORM 读取。
- 未修改任何全局数据库配置。

验证（`BackendGuardTests`，用 vendor 替身，未搭建 PostgreSQL）：

| 用例 | 结果 |
| --- | --- |
| SQLite 正常读取 | 通过 |
| `vendor="postgresql"` 拒绝 | 抛 `internal_error` |
| 拒绝路径实际快照 SQL 条数 | **0** |
| 最终响应是否含内部信息 | 不含 `postgresql` / `length(CAST` / `teaching_casecontent` / `psycopg` / `Traceback` |
| 不回落 ORM | 拒绝后无任何 `teaching_casecontent` 查询 |

**本轮不宣称已完成 PostgreSQL 兼容性验收。** 仅完成「不支持时安全拒绝」。

---

## 3. 写入容量预测与实际存储相差 295 字节的原因

### 3.1 原报告数字

原始报告 §5.4 记录：139 万字符预测 **8 340 533**、实际 **8 340 828**；140 万字符预测 **8 400 533**。两组差值均为 295 字节。

### 3.2 根因：报告 §5.4 的「预测」不是对真实快照算的

查阅 `probes/a03_write_capacity.py`：该节的 `probe_values` 用 `opening_balances: []`、`source_documents: []` 两个**空列表占位**，而真实 `prepare_source` 写入的是 2 条期初（`opening_balances`）+ 1 张原始凭证（`source_documents`）。因此该「预测」只是同名占位值，不是即将落库的快照。

**295 的构成**（`probes/r2_f03_capacity.py` 实测，139 万字符样本）：

| 字段 | 占位预测 | 真实标准化后 | 差 |
| --- | --- | --- | --- |
| `company` | 189 | 189 | 0 |
| `accounts` | 192 | 192 | 0 |
| `opening_balances` | **2**（`[]`） | **118** | **+116** |
| `transactions` | 8 400 148 | 8 400 148 | 0 |
| `source_documents` | **2**（`[]`） | **297** | **+295**… 中的 179 |
| 合计 | 8 400 533 | 8 400 828 | **+295** |

精确拆解：`opening_balances` 由 `[]`（2 字节）变为 2 行期初（118 字节）净增 **116**；`source_documents` 由 `[]`（2 字节）变为 1 张凭证（297 字节）净增 **295** − 116 = **179**；116 + 179 = **295**。

### 3.3 三段字节对照（139 万 / 140 万字符，真实 initialize_book）

| 阶段 | 139 万字符 | 140 万字符 | 说明 |
| --- | --- | --- | --- |
| A 原始来源预测（草稿原值） | 8 340 909 | 8 400 909 | 草稿的五字段 `json_storage_bytes` 之和 |
| B 标准化后快照预测 | **8 340 944** | **8 400 944** | `source_payload` → `validated_assessment` → `normalize_money` → `validated_attachments` 之后 |
| C 真实数据库存储 | **8 340 944** | **未落库**（已拒绝） | 落库后 `length(CAST(x AS BLOB))` 之和 |
| B − A | **+35** | **+35** | 全部来自 `opening_balances`：83 → 118 |
| C − B | **0** | — | 预测与真实存储逐字节相等 |

**结论**：`ledger_guards.json_storage_bytes` 的预测是准确的（C − B = 0）；295 字节差额**完全来自原始报告用空列表占位代替真实字段**，不是产品缺陷，也不是字段补全、金额标准化或附件元数据引起的。A→B 的 35 字节来自期初余额的金额标准化（`normalize_money` 把 `1000.00` 规整为两位小数字符串）。

### 3.4 拒绝样本的口径更正

`params.actual = 8 400 944` 是**拒绝时的预测字节数**，该快照**从未写入数据库**。原始报告把「8 400 828」与「实际存储」并列容易误读为已持久化字节；正确表述为「拒绝时的预测字节数」。

### 3.5 整体超 8 MiB 拒绝的原子性（本轮补齐）

真实 `initialize_book`，140 万字符样本（`probes/r2_f03b_atomicity.py`）：

| 指标 | 拒绝前 | 拒绝后 | Δ |
| --- | --- | --- | --- |
| `AccountingBook` | 0 | 0 | **0** |
| 账套 `CaseContent` | 0 | 0 | **0** |
| `CaseAssessment` | 1 | 1 | **0** |
| `CaseDocumentAttachment` | 1 | 1 | **0** |
| 媒体文件 | 0 | 0 | **0** |
| 请求键行 | — | 不存在 | — |

拒绝后修正来源（描述改为 139 万字符），用**同一请求键**重新初始化：**成功**，落库 8 340 944 字节，该键 1 行账套。

结论：**未发现初始化代码缺陷，`accounting_books.py` 未作任何修改。**

---

## 4. 报告首页 3 项风险与正文 4 项风险的统计差异

原始报告存在前后不一致：

- 首页「结论」写「1 项 P2 + **3** 项风险」；
- 正文 §14.2 实列 **4** 项（R-1 高 / R-2 中 / R-3 低 / R-4 低）。

**正确数字为 4 项。** 首页的「3 项」是撰写时的笔误，遗漏了 R-4（`transactions` / `source_documents` 服务层无字段长度上限）。正文 §14.2 与 §14.4 的 4 项为准。

---

## 5. 旧测试断言数量 343 / 361 / 377 的统计方法

三个数字来自三种不同的统计口径，**不可混用**：

| 数字 | 统计方法 | 覆盖范围 | 出处 |
| --- | --- | --- | --- |
| **343** | 仅 `test_*` 方法内部：`assert` 语句 302 + `self.assert*` 调用 41 | 98 个测试方法 | `probes/a08_fixtures.py`，修复前后均为 343 |
| **361** | 全文件 AST 遍历：`assert` 语句 + `self.assert*` 调用，含夹具函数与 `book_with_accounts` 内的断言 | 整个 `test_dynamic_general.py`（150 个函数） | 同一探针的 `old_assertions` / `new_assertions` |
| **377** | 更早轮次（3B-2B）口径，统计对象与当前文件版本不同 | — | 工单引用值，本轮固定版本**不适用** |

本轮口径：以 **343（仅测试方法）** 比较修复前后，两者相等；新测试文件另计。

---

## 6. 2 个科目与 2 001 个科目的 SQL 数量

原始报告 §11.1 的「5 条业务 SELECT」来自**成功路径**（2 个科目的正常账套）。不能套用于失败路径。

| 场景 | 业务 SELECT | 说明 |
| --- | --- | --- |
| 2 科目，成功总账 | **5** | 教师组 + 账套归属 + 容量探测 + 条件读取 + 凭证 JOIN |
| 2 科目，成功试算平衡 | **5** | 同上 |
| 2 科目，成功明细账 | **5** | 同上 |
| 2 001 科目，安全上下文阶段被拒 | 授权 2 条已执行，**凭证 JOIN 未执行** | `accounts` 容量检查发生在 `fetch_validated_vouchers` 之前 |
| 授权失败（他人 / 未知账套） | **0** 条快照 SQL（共 2 条语句：教师组 + 账套归属） | 未进入快照读取 |

**本轮复验**（`probes/r2_verify.py`，修复后）：

- 三账簿成功路径仍为 **5 / 5 / 5**，且均含容量探测；
- 授权失败：2 条语句，快照 SQL **0** 条。

关于「2 001 科目时 JOIN 是否执行」：2026 年 3B-2B 轮已由 `test_new_caps_do_not_affect_account_ledger` 与 `evidence/a06-bytes.json` 的 `http_limits.accounts_2001` 记录拒绝发生在 `authorized_context` 阶段；本轮未重新逐条抓取该失败路径的 SQL 快照，因此**只陈述「拒绝点在 JOIN 之前」这一代码事实**（`ledger_api.py` 中 `authorized_context` 先于 `ledger_from_context`），不给出该路径的 SELECT 条数。

---

## 7. 原有数据保护证据的局限与本轮补正

### 7.1 原始证据的局限（如实记录）

`audit-3b2h-i1-74d1d23/evidence/a11-protection.json` 对三个数据库**只保存了 `mtime` 与文件大小**，并以「`mtime < 验收开始时间`」推断未被触碰。**该证据不足以证明内容未变**：一次 `touch`、一次读写不改 mtime 的映射写入，或保存点回滚，都可能绕过 mtime 判据。

原始 `a11-protection.json` 中 `databases[].sha256` 字段确实存在，但其语义是「验收收尾时的哈希」，**缺少开工时的对应哈希**，无法自证。

### 7.2 本轮补正

本轮对以下资产执行**开工与收尾两次 SHA256 比对**：

- 正式库 `accounting-training-platform/db.sqlite3`
- 业务开发库 `v030-dev-env/business/db.sqlite3`
- UI 开发库 `v030-dev-env/ui/db.sqlite3`
- 五份历史证据清单（D1 / D1-R1 / D1-R2 / H-I1 / H-I1-R1）

结果见本轮 `evidence-manifest.sha256` 与开发报告 §保护资产。**开工 = 收尾**即视为未修改；任何一项不等即列为未通过。

---

## 8. 独立验收明确确认的四项风险

原始报告 §14.2 登记的 4 项风险，本轮处置如下：

| 编号 | 内容 | 本轮状态 |
| --- | --- | --- |
| **R-1**（高） | 教师正式发布服务缺失，未来发布路径可能绕过名称/容量守卫 | **未开发**。登记为 3B-3C 前置安全要求：发布路径必须复用 `check_account_name` / `account_name_problem` / `check_snapshot_storage` / `MAX_GL_ACCOUNTS` / `MAX_ACCOUNT_DEPTH`，否则会出现「已发布版本可读、新初始化账套不可读」的双口径 |
| **R-2**（中） | 公共层无 `PermissionDenied → 404` 映射 | **必须在 H-I2 完成**：视图层用单一分支同时处理「他人账套」与「未知账套」，状态码 / 错误体 / 响应头必须完全一致，并补回归测试。本轮未实现（不注册正式路由） |
| **R-3**（低） | `self_safe_accounts` 为无调用方死代码 | **暂不清理**（工单要求不清理无关测试代码） |
| **R-4**（低） | `transactions` / `source_documents` 服务层无字段长度上限 | **未修改**。8 MiB 上限兜底生效；字段级提示属可用性改进，留待后续 |

另外，原始报告的缺陷 **D-1（P2，非 SQLite 守卫）** 已由本轮 §2 修复并关闭。

---

## 9. 本轮对原始报告的修订汇总

| 原报告位置 | 原文 | 更正 |
| --- | --- | --- |
| 首页「结论」 | 1 项 P2 + **3** 项风险 | **4** 项风险（见 §4） |
| §7.3「敏感金额」 | 判为 OK | **实际泄漏借方/贷方/差额与凭证 UUID**，已修复（见 §1） |
| §7.3「超大整数」 | 判为 OK | **实际回显 10^40**，已修复（见 §1.3b） |
| §8.5「名称 121 字符」 | 记录服务层 `params.reason` | 公共响应当时**丢失 reason_code**，已修复（见 §1.3a） |
| §5.4「实际 8 400 828」 | 与「预测」并列 | 应为「拒绝时的预测字节数」，该快照未落库（见 §3.4） |
| §5.4「预测」 | 8 340 533 / 8 400 533 | 为**空列表占位预测**，真实快照预测为 8 340 944 / 8 400 944（见 §3.2） |
| §14.2 / 首页风险数 | 不一致 | 以正文 4 项为准 |
| §12.3 断言论 | 343 / 361 混用 | 见 §5，343 与 361 分属两种口径 |
| §13 数据库保护 | 仅 mtime + 大小 | 证据局限，本轮补双端 SHA256（见 §7） |

---

## 10. 未解决事项

1. `PermissionDenied → 404` 仍待 H-I2 实现（R-2）。
2. 教师发布服务仍未开发，其安全前置要求已登记（R-1）。
3. PostgreSQL 兼容性**未验收**，本轮只做到「不支持时安全拒绝」。
4. `self_safe_accounts` 死代码按工单要求保留（R-3）。
5. `transactions` / `source_documents` 字段级长度上限未加（R-4）。
