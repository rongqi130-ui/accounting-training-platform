# 3B-2H-D1 实施补充说明（H-I1）

- 依据：`3B-2H-D1-R2-supplement.md`（SHA256 `f5a3ede4…`）为最新契约，本文件记录 H-I1 实施期的人工裁决与实测确认
- 基线：`5dcf29a8ec7e703826c72cdac3a786c9beb41561`
- 本文件中的裁决**优先于** D1、D1-R1、D1-R2 中的对应旧条款

---

## F01-A 方法与认证

| 项 | 裁决 |
| --- | --- |
| 允许方法 | 首版**仅 GET** |
| 已匹配路由 + GET + 未登录 | **401** |
| 已匹配路由 + 其他方法 | **405**，附 `Allow: GET` |
| HEAD | 返回 405，最终 HTTP 正文**为空**（HTTP 语义） |
| 无有效 CSRF 令牌的不安全方法 | **可能由 Django 中间件先行返回 403 HTML** |
| `csrf_exempt` | **禁止**用于改变该行为 |
| `handler403` / `CSRF_FAILURE_VIEW` | 首版**不新增、不修改** |

**关于 R2 实验中的 HEAD 200/401**：那是内存注入原型视图的行为，**不是正式产品行为**。正式产品遵循上表：HEAD 一律 405，正文为空。

**统计口径修正**：R2 认证实验矩阵实际为 **26 项**（R2 验证记录标题写「23 项」是笔误，表格本身有 26 行）。本补充以 26 项为准。

### 未登录判定顺序

```
1. request.method != "GET"  → 405 + Allow: GET（不查库）
2. not request.user.is_authenticated → 401（不查库）
3. 服务层授权 → 403/404 统一为 404
```

**注意**：第 1 步先于第 2 步。匿名 POST 若**带有效 CSRF 令牌**会得到 405（方法优先），若**不带**令牌则被 CSRF 中间件拦为 403 HTML，永远到不了视图。这与 R2 实测一致。

---

## F01-B SQL 数量

| 路径 | 业务 SELECT | 说明 |
| --- | --- | --- |
| 旧公开服务成功路径 | **4** | 保持：教师组、账套归属、快照、凭证 JOIN |
| **HTTP 安全内部路径** | **5** | 见下表 |

HTTP 安全路径的 5 条：

| # | 语句 | 用途 |
| --- | --- | --- |
| 1 | `auth_group ⋈ auth_user_groups` | 教师组 |
| 2 | `teaching_accountingbook` | 账套 + 双重归属 |
| 3 | 快照容量元数据 | 只读 `id` + 五项 `length(CAST(... AS BLOB))` |
| 4 | 带双容量谓词的快照读取 | 取得五项 JSON，绑定 `id` + `book_id` + 两个上限 |
| 5 | 凭证 JOIN | 完整凭证与分录 + 源身份核对 |

**Session 与用户加载另行统计**（各 1 条）。HTTP 全链预计 **7 条**，留待 H-I2 实测确认。

---

## F01-C 竞态及授权证据

| 项 | 说明 |
| --- | --- |
| R2 双连接实验 | 支持安全架构，但用的是探针自写的 SQL，**不是产品函数** |
| H-I1 要求 | 用**实际产品安全读取函数** `read_snapshot_guarded` 重新验证（见 F10） |
| 「未授权 0 条 SQL」 | 明确指 **0 条快照 SQL**（第 3、4 条业务 SELECT 不会执行） |
| 不宣称 | 「完整 HTTP 授权零查询」——第 1、2 条仍会执行 |
| 不宣称 | 「单条条件投影 SQL 已被证明不可行」——R2 只证明了「单条无法同时完成判定与取回且不读超限 JSON」，并非否定所有单查询形态 |
| 本阶段 | **不研究单查询优化** |

---

## F04 新账套初始化容量保护的裁决

Q17 **正式批准实施**。检查点位于 `_initialize_book` 内、`source_payload` / `normalize_money` / `validated_attachments` **之后**、`AccountingBook.objects.get_or_create` **之前**。

检查顺序（同时超限时优先报 accounts）：

```
1. 科目名称（120 字符 / 480 字节）
2. 科目数量 ≤ MAX_GL_ACCOUNTS (2000)
3. 层级深度 ≤ MAX_ACCOUNT_DEPTH (64)
4. accounts 存储字节 ≤ 4 MiB
5. 五项总存储字节 ≤ 8 MiB
```

存储字节用 `ledger_guards.json_storage_bytes`，即 `json.dumps(value, cls=encoder)`——与 Django SQLite 后端 `adapt_json_value` 完全一致（含默认 `ensure_ascii=True`），**不用紧凑 UTF-8 大小替代**。

**原子性**：检查在任何 `save()` 之前；拒绝时不创建 `AccountingBook`、`CaseContent`、`CaseAssessment`、`CaseDocumentAttachment`，也不占用请求键。

**幂等重放保护**：

- 已存在同请求键且来源一致 → 第 5 行 `if book:` 分支直接返回，**不经过新校验**（历史账套不受影响）
- 同请求键不同来源 → `book_request_conflict`，行为不变
- 并发初始化 → 原有的 `UPDATE ... SET revision = revision` 写锁与唯一约束不变

---

## ⚠ F04 与既有 7 项专项测试的冲突（待人工裁决）

### 冲突事实

`teaching/test_dynamic_general.py` 中 **7 项测试**通过 `initialize_book` 构造 **2001 科目**或 **65 层**的账套，用于验证**读取侧**的容量拒绝与异常优先级。F04 落地后，这些账套在初始化阶段即被拒绝，测试无法造出目标数据。

| # | 测试 | 类 | 造的数据 |
| --- | --- | --- | --- |
| 1 | `test_account_count_boundaries` | `CapacityTests` | 2001 科目 |
| 2 | `test_depth_boundaries` | `CapacityTests` | 65 层 |
| 3 | `test_period_damage_beats_account_capacity` | `CapacityTests` | 2001 科目 |
| 4 | `test_account_capacity_beats_tree_damage` | `CapacityTests` | 2001 科目 |
| 5 | `test_depth_capacity_beats_opening_damage` | `CapacityTests` | 65 层 |
| 6 | `test_new_caps_do_not_affect_account_ledger` | `CapacityTests` | 2001 科目 + 65 层 |
| 7 | `test_depth_64_accepted_and_65_rejected` | `HierarchyStructureTests` | 65 层 |

### 源码依据

```python
# teaching/test_dynamic_general.py:513
book = chart_case(self.owner, f"GL-N{count}", self.wide_accounts(count), [])

# chart_case 内部（:74）
return initialize_book(owner, resource.pk, uuid4(), draft_revision=resource.revision)
```

```python
# teaching/accounting_books.py:315（本轮新增）
_check_new_book_capacity(snapshot)
  → raise invalid(f"会计科目 {len(accounts)} 个，超过上限 {ledgers.MAX_GL_ACCOUNTS} 个。")
```

### 冲突性质

**不是产品缺陷**，是**测试造数据方式**与新写入规则冲突：

- 被测行为（读取侧对超限账套返回 `ledger_capacity_exceeded`、异常优先级顺序）**未改变**；
- 变的只是「如何造出一个超限账套」——过去走服务层，现在只能在服务层之后直接改库。

### 处理决定（按 F15）

**未修改任何测试**，未删除、未跳过、未弱化断言。当前状态：

| 测试 | 结果 |
| --- | --- |
| 原明细账 134 项 | 全部通过 |
| 原总账及试算平衡 98 项 | **91 通过，7 失败** |
| 账套初始化专项 27 项 | 全部通过 |

### 候选解决方案（待裁决，本轮未实施）

| 方案 | 做法 | 影响 |
| --- | --- | --- |
| **A** | 冲突测试改为「初始化 2000 科目 → 直接改库加 1 个科目」再测读取侧 | 只改测试造数据方式，断言原样保留；需修改 7 项测试的 3 行前置代码 |
| **B** | 在 `accounting_books` 加内部参数 `skip_ledger_capacity=False`，测试传 `True` | 生产可被误用绕过保护；不推荐 |
| **C** | F04 只加名称与存储字节检查，不加科目数与层级检查 | 与「避免产生不可读账套」的目标冲突（超 2000 科目的账套总账仍不可读） |

**建议 A**，但按 F15「不得直接弱化断言，须单独提交审核」，**本轮不实施**。

---

## F07 参数防护的边界

| 项 | 裁决 |
| --- | --- |
| 原始查询串上限 | 4096 字节，**在访问 `request.GET` 之前**检查 |
| 已知参数单值上限 | 256 字符 |
| 已知参数重复 | 400 `invalid_parameters` |
| 未知参数 | 忽略，但计入查询串容量 |
| `DATA_UPLOAD_MAX_NUMBER_FIELDS` | **不修改全局配置** |

**「访问 `request.GET` 之前」的实现**：`len(request.META.get("QUERY_STRING", "").encode("utf-8"))`。这是在 Django 解析 `QueryDict` 之前，避免为超长查询串分配解析结构。

**Django 字段数量限制异常边界**：Django 的 `TooManyFieldsSent` 在 `request.GET` 解析时抛出，属 `SuspiciousOperation`，由 Django 转 400 HTML。本层**不捕获、不改写**，因为它只在前端服务器未限制查询串时触发，且我们的 4096 字节前置检查已先行拦截。

---

## F08 `error.fields` 结构定义

参数错误带多字段明细时：

```json
{
  "error": {
    "code": "invalid_parameters",
    "message": "请求参数有误。",
    "field": null,
    "params": null,
    "fields": {
      "start_date": {"code": "duplicate_parameter", "message": "参数 start_date 重复提供。"}
    }
  }
}
```

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `fields` | `object` | 键为**已知参数名**（`account_code` / `start_date` / `end_date`），不出现其他键 |
| `fields.<name>.code` | `str` | 固定枚举：`duplicate_parameter`、`value_too_long` |
| `fields.<name>.message` | `str` | 固定中文文案，不含参数原值 |

**禁止**把参数原值放进 `fields`。实测：`account_code` 传入 300 个 `A`，`fields` 中不出现该值。

---

## F08 布尔与整数区分

`bool` 是 `int` 的子类，`isinstance(True, int)` 为 `True`。参数校验必须用**精确类型**：

```python
def _is_int(value):
    return type(value) is int          # 不是 isinstance
```

实测：`{"limit": True}` 被判为类型不符并丢弃，不会通过数值校验。

---

## F09 响应与缓存

| 项 | 裁决 |
| --- | --- |
| 成功响应序列化 | 明细账 `ledger_response_body`（**保留 `default=str`**）；总账/试算平衡 `strict_response_body` |
| 最终字节检查 | `len(bytes)` > 8 388 608 → **422** `scope=response` |
| 禁止 | 返回截断账簿 |
| Content-Type | `application/json; charset=utf-8` |
| 错误体上限 | 16 384 字节；超出 → 最小 `internal_error` + 500 |
| 缓存头 | `Cache-Control: private, no-store`；`Vary` **追加** `Cookie` |
| ETag / Last-Modified | **不添加** |

`Vary` 追加使用 `django.utils.cache.patch_vary_headers`，保留既有值及其语义。

---

## F10 竞态复验要求

必须使用**产品函数** `read_snapshot_guarded`，在**独立文件 SQLite + 独立连接**下用 `threading.Event` 复现 A–J 共 10 个场景。WAL 模式先验证，再在产品实际日志模式（默认 `delete`）下复验。受 SQLite 锁约束无法复现的时序，如实记录，不强称全部可复现。

---

## F12 兼容性口径

旧版 `5dcf29a8` 与新版的对照必须区分：

| 差异 | 归类 |
| --- | --- |
| HTTP 安全路径新增的名称 / 科目数 / 层级 / 快照存储限制 | **有意新增**，不是旧服务回归 |
| 旧直接明细账不限科目数与深度 | **保留** |
| 旧总账/试算平衡保留 2000 科目与 64 层 | **保留** |
| 明细账日期与目标科目校验在 JOIN 之前 | **保留** |
| `ledger_response_body` 的 `default=str` | **保留** |
