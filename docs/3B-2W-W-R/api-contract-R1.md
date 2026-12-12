# 3B-2W 教师动态账套及凭证操作 HTTP 接口契约（R1 修订版）

**状态**：设计稿修订。**未实施，未注册路由。**
**基线**：`666c8177a5e0e6c268804cdd4b9313c1d26e779f`
**取代**：`3B-2W-api-contract.md`（D1 版，SHA256 `685edade…`，**未修改**）
**配套**：`3B-2W-D1-R1-design-report.md`、`3B-2W-D1-R1-errata.md`

---

## 〇、通用约定（R1 修订）

### 0.1 处理顺序（更正 D1）

```
【中间件层】SessionMiddleware → CsrfViewMiddleware
    ├─ CSRF 失败 → 403 HTML（不进入视图）
    └─ 通过 ↓
【视图层】
    1. 方法（白名单外 → 405 + Allow）
    2. 身份（未登录 / 停用 → 401）
    3. 教师角色（非教师 → 403）
    4. Content-Type 与原始请求体字节（→ 415 / 413）
    5. JSON 严格解析（→ 400）
    6. 账套/凭证归属（→ 404）
    7. 业务校验（→ 400）
    8. 幂等与 CAS（→ 409 / 503）
    9. 执行（→ 200 / 201）
```

**CSRF 中间件先于视图运行**。不得把视图内的方法检查描述为「始终先于 CSRF」。

### 0.2 权限判定（R1 修订）

```python
user = request.user
if not user.is_authenticated:   -> 401 not_authenticated
if not user.is_active:          -> 401 not_authenticated   # 停用视同会话失效
if not is_teacher(user):        -> 403 not_teacher
```

**双重归属**（源码 `owned_books`）：

```
book.created_by == user  AND  book.resource.creator == user
```

**状态限制**（独立，非第二重归属）：`book.status == "ready"`

### 0.3 四种字节量（R1 新增）

| 量 | 上限 | 检查时机 | 错误码 |
| --- | --- | --- | --- |
| **A** 原始 HTTP 字节 | 65 536 | 访问 `request.body` **之前** | 413 `payload_too_large` |
| **B** 解析后对象 | 无独立（A 兜底） | — | — |
| **C** 规范化载荷 | 65 536 | 解析后、业务校验前 | 400 `payload_too_large_business` |
| **D** 数据库存储 | 受快照 8 MiB | 写入时 | 500 |

**A 与 C 是两个独立上限**，不可混用。

### 0.4 通用响应头

```
Content-Type: application/json; charset=utf-8
Cache-Control: private, no-store
Vary: Cookie
X-Content-Type-Options: nosniff      # 附件接口使用
```

### 0.5 错误响应结构

```json
{
  "error": {
    "code": "voucher_conflict",
    "message": "凭证已更新，请重新加载后保存。",
    "field": "revision",
    "params": {"expected": 3, "current": 4}
  }
}
```

### 0.6 固定错误码表（每个码唯一状态）

| HTTP | code | 触发 |
| --- | --- | --- |
| 400 | `invalid_json` | JSON 语法 / 非 UTF-8 |
| 400 | `duplicate_json_key` | 重复键（含嵌套） |
| 400 | `invalid_payload` | 非对象 / 深度超限 / 代理字符 / NaN |
| 400 | `invalid_parameters` | 查询参数非法或重复 |
| 400 | `field_invalid` | 业务字段校验（带 `fields`） |
| 400 | `payload_too_large_business` | C 超限 |
| 401 | `not_authenticated` | 未登录 / Session 失效 / **停用** |
| 403 | `not_teacher` | 非教师 / 无 teachers 组 |
| 403 | `csrf_failed` | 框架（HTML） |
| 404 | `book_not_found` | 账套无权 / 未知 / 未就绪 |
| 404 | `voucher_not_found` | 凭证无权 / 未知 |
| 404 | `attachment_not_found` | 附件无权 / 未知 / 类型不在白名单 |
| 404 | `resource_not_found` | **来源案例无权 / 未知**（R1 新增） |
| 405 | `method_not_allowed` | + `Allow` |
| 409 | `voucher_conflict` | revision 冲突 |
| 409 | `voucher_locked` | 正式凭证锁定 |
| 409 | `voucher_discarded` | 墓碑 |
| 409 | `book_request_conflict` | 初始化键冲突 |
| 409 | `book_source_changed` | 草稿已更新 / 归档 |
| 413 | `payload_too_large` | A 超限 |
| 415 | `unsupported_media_type` | Content-Type 非 JSON |
| 503 | `book_busy` | 账套写锁争用（来自 `initialize_book`） |
| 503 | `voucher_busy` | 凭证写锁争用（来自 `write_voucher`） |
| 500 | `internal_error` | 未知 |

**已移除**：`book_not_ready`（不可达，见勘误 E-7）。

### 0.7 方法白名单

| 路由 | 允许方法 | 其他 → 405 + `Allow` |
| --- | --- | --- |
| `/api/books/` | `GET`, `POST` | `PUT`/`PATCH`/`DELETE`/`HEAD`/`OPTIONS` |
| `/api/books/<id>/` | `GET` | 同上 |
| `/api/books/<id>/context/` | `GET` | 同上 |
| `/api/books/<id>/vouchers/` | `GET`, `POST` | 同上 |
| `/api/books/<id>/vouchers/<vid>/` | `GET`, `PATCH` | `PUT`/`DELETE`/… |
| `.../reopen/` | `POST` | 同上 |
| `.../discard/` | `POST` | 同上 |
| `.../attachments/<int>/` | `GET` | 同上 |

**`HEAD` 与 `OPTIONS` 一律 405**（本项目未启用自动 OPTIONS/HEAD 派生）。

---

## 一、`GET /api/books/` — 账套列表

| 项 | 内容 |
| --- | --- |
| 权限 | `is_teacher` |
| 查询参数 | `page`（≥1，默认 1）、`page_size`（1–100，默认 20） |
| 排序 | `created_at DESC, id`（稳定） |

**响应 200**

```json
{
  "items": [
    {
      "id": "c914996c-0ae1-4a86-a6b8-2c05725c6f94",
      "resource_id": 12,
      "title": "D09",
      "source_version_id": null,
      "source_revision": 4,
      "status": "ready",
      "period": {"start": "2026-12-01", "end": "2026-12-31"},
      "voucher_counts": {"draft": 2, "ready": 1},
      "created_at": "2026-12-11T21:00:00Z"
    }
  ],
  "pagination": {"page": 1, "page_size": 20, "total": 3, "pages": 1}
}
```

**归属过滤**：`owned_books(request.user)`，即 `created_by AND resource__creator` 双条件。
**不返回** `updated_at`（模型无该字段）。

---

## 二、`POST /api/books/` — 账套初始化

| 项 | 内容 |
| --- | --- |
| 权限 | `is_teacher` + 来源案例 `creator == user` |
| 请求体上限 | A: 65 536；C: 65 536 |

**请求 JSON**

```json
{"resource_id": 12, "request_key": "6f1e…", "draft_revision": 4}
```

或

```json
{"resource_id": 12, "request_key": "6f1e…", "version_id": 7}
```

**规则**：`draft_revision` 与 `version_id` **恰好一个**；`request_key` 必须 UUID。

**响应 201（新建）**

```json
{"book": {"id": "…", "status": "ready", "source_revision": 4,
          "period": {"start": "2026-12-01", "end": "2026-12-31"},
          "created_at": "…"},
 "replayed": false}
```

**响应 200（同键重放）**：同上结构，`replayed: true`。

**错误**

| HTTP | code | 触发 |
| --- | --- | --- |
| 400 | `field_invalid` | 参数类型/范围；两者都缺或都给 |
| **404** | **`resource_not_found`** | 来源案例不存在或非本人（R1 修正，原为留空） |
| 409 | `book_request_conflict` | 同键不同来源 |
| 409 | `book_source_changed` | 草稿已更新或归档 |
| 503 | `book_busy` | 写锁争用 |

**201 / 200 的区分依据**：见 `3B-2W-D1-R1-design-report.md` §4，
需要 M-1 包装函数在**事务内**确定 `created` 标志。

---

## 三、`GET /api/books/<uuid:book_id>/` — 账套详情

**响应 200**

```json
{
  "id": "…", "resource_id": 12, "title": "D09", "status": "ready",
  "period": {"start": "2026-12-01", "end": "2026-12-31"},
  "company": {"name": "D09 企业", "industry": "零售", "scope": "商品",
              "background": "D09"},
  "accounts": [{"code": "1002", "name": "银行存款", "kind": "asset",
                "normal_side": "debit", "parent_code": "1000", "postable": true}],
  "opening_balances": [{"account": "1002", "debit": "1000.00"}],
  "counts": {"accounts": 3, "businesses": 1, "documents": 1,
             "vouchers": {"draft": 2, "ready": 1}},
  "created_at": "…"
}
```

**容量要求（R1 新增）**：**必须**通过 `read_snapshot_guarded` 读取，
不得直接 `get_snapshot(book)` 加载整个 JSON。需要 M-2。
超限历史数据 → **安全拒绝**（422 `snapshot_capacity_exceeded`，附修复指引），**不静默截断**。

**错误**：401、403、404 `book_not_found`、405、422、500。

---

## 四、`GET /api/books/<uuid:book_id>/context/` — 凭证上下文

映射 `read_voucher_context(actor, book_id)`。

**响应 200**

```json
{
  "book_id": "…",
  "period_start": "2026-12-01", "period_end": "2026-12-31",
  "accounts": [{"code": "1002", "name": "银行存款", "kind": "asset",
                "normal_side": "debit", "parent_code": "1000", "postable": true}],
  "businesses": [{"id": "…", "number": "YW-001", "date": "2026-12-05",
                  "kind": "receipt", "description": "收款", "amount": "200.00"}],
  "documents": [{"id": "…", "business_id": "…", "kind": "receipt",
                 "fields": {...},
                 "attachment": {"id": 3, "document_id": "…", "name": "d.pdf",
                                "content_type": "application/pdf"}}]
}
```

**容量要求（R1 新增）**：现 `read_voucher_context` 内部 `get_snapshot(book)`
**绕过**安全双查询。**必须**改为接受 `GuardedSnapshot`（M-2）。
**错误**：401、403、404、405、422、500。

---

## 五、`GET /api/books/<uuid:book_id>/vouchers/` — 凭证列表

| 查询参数 | 规则 |
| --- | --- |
| `page` | ≥1，默认 1 |
| `page_size` | 1–200，默认 50 |
| `status` | `draft` / `ready`，精确匹配 |
| `number` | 精确匹配（不模糊） |

**响应 200**

```json
{
  "items": [
    {"id": "…", "number": "DZ-001", "date": "2026-12-10",
     "business_id": "…", "memo": "投入资本",
     "status": "ready", "revision": 3,
     "line_count": 2,
     "debit_total": "200.00", "credit_total": "200.00",
     "created_at": "…", "updated_at": "…"}
  ],
  "pagination": {"page": 1, "page_size": 50, "total": 3, "pages": 1}
}
```

**列表不含 `lines`，不含 `session_id`。**

**精确金额（R1 建议）**：`debit_total` / `credit_total` 优先用
**整数分聚合**（`SUM(CAST(ROUND(debit*100) AS INTEGER))`）或分页内 `Decimal` 累加。
实测 SQLite `SUM` 未观察到误差，但整数分可保证跨库一致。

**避免 N+1**：用 `annotate(Count("lines"), Sum(...))` 单次查询完成。
**错误**：400、401、403、404、405、500。

---

## 六、`GET /api/books/<uuid:book_id>/vouchers/<uuid:voucher_id>/` — 凭证详情

**响应 200**

```json
{
  "id": "…", "book_id": "…", "number": "DZ-001", "date": "2026-12-10",
  "business_id": "…", "memo": "投入资本", "document_ids": ["…"],
  "status": "ready", "revision": 3,
  "session_id": "…",
  "lines": [
    {"position": 1, "account": "1002", "debit": "200.00", "credit": null},
    {"position": 2, "account": "4001", "debit": null, "credit": "200.00"}
  ],
  "created_at": "…", "updated_at": "…"
}
```

**`session_id`（R1 裁决 Q10 补充）**：**返回**，仅供 UI 判断「是否本标签页编辑」。
**不参与授权**，不可作为身份证明。

**错误**：401、403、404 `voucher_not_found`、405、500。

---

## 七、`POST /api/books/<uuid:book_id>/vouchers/` — 创建凭证

**请求 JSON**

```json
{
  "request_key": "8a2f…",
  "ready": false,
  "session_id": "b13c…",
  "number": "DZ-001", "date": "2026-12-10", "business_id": "…",
  "memo": "投入资本", "document_ids": ["…"],
  "lines": [
    {"account": "1002", "debit": "200.00"},
    {"account": "4001", "credit": "200.00"}
  ]
}
```

**白名单**：`request_key`、`ready`、`session_id` + `VOUCHER_FIELDS`；
行级 `LINE_FIELDS`（`account`、`debit`、`credit`）。

**响应 201（新建）**：`{"voucher": {...}, "replayed": false}`
**响应 200（重放）**：`{"voucher": {...}, "replayed": true}`

**错误**

| HTTP | code | 触发 |
| --- | --- | --- |
| 400 | `field_invalid` | 字段/会计校验 |
| 400 | `payload_too_large_business` | C 超限 |
| 404 | `book_not_found` | 账套无权/未知/未就绪 |
| 409 | `voucher_discarded` | **墓碑命中**（`params.same_content`） |
| 409 | `voucher_conflict` | **同键不同内容**（R1 明确用 `voucher_conflict`，不用 `request_key` 字段错误） |
| 503 | `voucher_busy` | 写锁争用 |

> **R1 说明**：服务层抛的是 `ValidationError({"request_key": ...})`，
> HTTP 层映射为 **409 `voucher_conflict`** + `field: "request_key"`，
> 以便与「revision 冲突」区分（后者 `field: "revision"`）。

---

## 八、`PATCH /api/books/<uuid:book_id>/vouchers/<uuid:voucher_id>/` — 保存凭证

**语义：整体替换**（不是字段级部分更新）。前端必须提交**完整凭证**。

**请求 JSON**

```json
{
  "expected_revision": 3,
  "ready": false,
  "replay": false,
  "session_id": "b13c…",
  "number": "DZ-001", "date": "2026-12-10", "business_id": "…",
  "memo": "投入资本（修订）", "document_ids": ["…"],
  "lines": [
    {"account": "1002", "debit": "210.00"},
    {"account": "4001", "credit": "210.00"}
  ]
}
```

### 8.1 `ready` 语义（R1 实测补充）

| 当前状态 | 请求 `ready` | 结果 |
| --- | --- | --- |
| draft | `false` | ✓ 保存草稿 |
| draft | `true` | ✓ 升级为正式凭证 |
| **ready** | **`true`** | **✓ 允许，直接修改正式凭证**（`revision +1`，`status` 仍 `ready`） |
| ready | `false` | ✗ `voucher_locked` |

**必须向 UI-06 明确**：`ready=true` 对已生效凭证的 PATCH 是**原地改写**，
会直接改变账簿，且不留退回痕迹。**UI 应默认走「退回 → 编辑 → 重新提交」**。

### 8.2 `replay` 语义

| 条件 | 结果 |
| --- | --- |
| `revision == expected + 1` 且内容一致 | ✓ 返回当前结果，**不写、不改 revision** |
| 内容不同 | `voucher_conflict` |

**replay 不覆盖 `session_id`，不是身份证明。**

### 8.3 必需字段（防遗漏清空）

`ready=true` 时**必须**提供：`number`、`date`、`business_id`、`memo`、`lines`（≥2 行）。
缺失 → 400 `field_invalid`，**明确列出缺失字段**，**不静默清空**。

### 8.4 409 响应（R1 容量修正）

```json
{
  "error": {"code": "voucher_conflict",
            "message": "凭证已更新，请重新加载后保存。",
            "field": "revision",
            "params": {"expected": 3, "current": 4}},
  "current": {
    "id": "…", "revision": 4, "status": "draft",
    "updated_at": "2026-12-11T21:05:00Z",
    "number": "DZ-001", "date": "2026-12-10", "business_id": "…",
    "memo": "投入资本", "document_ids": ["…"],
    "lines": [{"position": 1, "account": "1002",
               "debit": "200.00", "credit": null}]
  }
}
```

**`current` 字段固定 10 个**：`id`、`revision`、`status`、`updated_at`、
`number`、`date`、`business_id`、`memo`、`document_ids`、`lines`。

**`current` 不含**：`session_id`、`request_key`、`creation_fingerprint`、`book_id`、`created_at`。

**容量（R1 实测）**：

| 项 | 值 |
| --- | --- |
| 30 行最坏合法 `current` | **2 832 字节** |
| 典型 2 行 `current` | **416 字节** |
| **独立上限** | **64 KiB** |

**降级协议**（若未来超限）：仅返回 `revision`，`message` 改为
「凭证已更新，请重新加载」。**不截断 `current`。**

**`current` 仅当已授权且确有当前凭证时返回。** 墓碑冲突无当前凭证，**不伪造**。

---

## 九、`POST …/reopen/` — 退回草稿

**请求 JSON**：`{"expected_revision": 4, "session_id": "b13c…"}`

**响应 200**

```json
{"voucher": {"id": "…", "revision": 5, "status": "draft", …}, "already_draft": false}
```

### 9.1 检查顺序（R1 实测更正）

**权限 → 状态（是否已 draft）→ revision**

| 场景 | 结果 |
| --- | --- |
| ready + revision 正确 | ✓ `revision +1`，`status=draft`，`already_draft: false` |
| ready + revision 过期 | ✗ `voucher_conflict`（带 `current`） |
| **已是 draft + revision 过期** | **✓ 成功返回**，`revision` **不变**，`already_draft: true` |
| 已是 draft + revision 正确 | ✓ 同上 |

**明确**：草稿状态**跳过** revision 校验。这是幂等无操作的设计，**不是缺陷**。
但**不能**推广为「所有过期请求都成功」——ready 凭证的过期 revision **一定**冲突。

**错误**：401、403、404、409 `voucher_conflict`、415、503。

---

## 十、`POST …/discard/` — 废弃草稿

**请求 JSON**：`{"expected_revision": 0, "session_id": "b13c…"}`

**响应 200（首次）**：`{"id": "…", "deleted": true}`
**响应 200（重复/不存在）**：`{"id": "…", "deleted": false}`

### 10.1 两层行为（R1 明确区分）

| 层 | 行为 |
| --- | --- |
| **账套未授权** | **404 `book_not_found`** |
| **已授权账套内**，凭证不存在/已废弃/属其他账套 | **200 `{"deleted": false}`** |

**这是刻意的幂等设计**（重复放弃可安全重试，不泄露其他账套的凭证归属）。
**不得**宣称「所有凭证操作行为相同」。

**错误**：401、403、404（**仅账套层**）、409 `voucher_locked`、409 `voucher_conflict`、415、503。

---

## 十一、`GET …/attachments/<int:attachment_id>/` — 附件

**响应 200**

```
Content-Type: application/pdf          # 或 image/png、image/jpeg
Content-Disposition: inline; filename*=UTF-8''d.pdf
X-Content-Type-Options: nosniff
Content-Length: <n>
```

**类型白名单**：`application/pdf`、`image/png`、`image/jpeg`。
不在白名单 → **404 `attachment_not_found`**（不返回 415，避免泄露存在性）。

**文件名处理**：去除路径分隔符（`/`、`\`）与控制字符（`\x00-\x1f`），
用 RFC 5987 `filename*=UTF-8''` 编码。

**大小上限**：建议 **8 MiB**，超限 404。

**归属**：账套 `ready_books` + `attachment.document_id ∈ source_documents`。
**禁止**返回磁盘路径。

**错误**：401、403、404 `attachment_not_found`、405、500。

---

## 十二、业务区别（R1 保持）

| 操作 | 方法 | 幂等键 | 改变状态 | 改变账簿 | 可逆 |
| --- | --- | --- | --- | --- | --- |
| 创建草稿 | `POST`（`ready=false`） | `request_key`+指纹 | 新建 `draft` | 否 | 废弃 |
| 创建正式 | `POST`（`ready=true`） | 同上 | 新建 `ready` | **是** | 退回 |
| 保存草稿 | `PATCH`（`ready=false`） | `expected_revision` | draft→draft | 否 | — |
| **升级正式** | `PATCH`（`ready=true`） | `expected_revision` | draft→ready | **是** | 退回 |
| **原地改正式** | `PATCH`（`ready=true`） | `expected_revision` | ready→ready | **是（原地）** | 退回 |
| 退回 | `POST /reopen/` | `expected_revision`（**草稿状态跳过**） | ready→draft | **是（移除）** | 重提 |
| 废弃 | `POST /discard/` | `expected_revision` | draft→删除 | 否 | **不可逆** |

**硬约束**：
- 正式凭证退回**只能**走 `POST /reopen/`
- 不提供 `DELETE`
- `PATCH` 不得承担退回语义

---

## 十三、成功与失败示例

### 13.1 创建草稿 201

```
POST /api/books/c914996c…/vouchers/
Content-Type: application/json
X-CSRFToken: …
```

```json
{"request_key":"8a2f4c1e-…","number":"DZ-001","date":"2026-12-10",
 "business_id":"…","memo":"投入资本","document_ids":["…"],
 "lines":[{"account":"1002","debit":"200.00"},{"account":"4001","credit":"200.00"}]}
```

```
HTTP/1.1 201 Created
{"voucher":{"id":"…","revision":0,"status":"draft",…},"replayed":false}
```

### 13.2 借贷不平 400

```json
{"error":{"code":"field_invalid","message":"凭证输入有误。","field":null,"params":null,
          "fields":{"lines":{"code":"unbalanced",
                             "message":"借贷不平衡，借方 100.00，贷方 99.00。"}}}}
```

### 13.3 修订号过期 409（带 current）

见 §8.4。

### 13.4 墓碑命中 409

```json
{"error":{"code":"voucher_discarded",
          "message":"该创建请求已被放弃，不会重新生成凭证；如需新建请使用新的请求标识。",
          "field":"request_key",
          "params":{"same_content":true,"discarded_at":"2026-12-11T21:00:00Z"}}}
```

**无 `current`**（墓碑无当前凭证）。

### 13.5 他人账套 404（与未知完全一致）

```json
{"error":{"code":"book_not_found","message":"账套不存在或无权访问。",
          "field":null,"params":null}}
```

### 13.6 请求体超限 413

```
HTTP/1.1 413 Payload Too Large
{"error":{"code":"payload_too_large","message":"请求体超过 65536 字节上限。",
          "field":null,"params":null}}
```

### 13.7 规范化载荷超限 400

```
HTTP/1.1 400 Bad Request
{"error":{"code":"payload_too_large_business","message":"凭证内容超过 65536 字节上限。",
          "field":"payload","params":null}}
```

**两者错误码不同**，便于区分是 A 还是 C 超限。
