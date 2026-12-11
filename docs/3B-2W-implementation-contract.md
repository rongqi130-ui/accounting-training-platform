# 3B-2W 实施补充契约

**用途**：登记 W1 起各实施单元必须遵守的、已由人工批准的裁决。
**基线**：`666c8177a5e0e6c268804cdd4b9313c1d26e779f`
**配套**：`3B-2W-D1-R1-design-report.md`、`3B-2W-api-contract-R1.md`、`3B-2W-test-matrix-R1.md`
**原设计文档保持原样，本文件不替代它们，只补充实施期的确定性约定。**

---

## 一、服务层增强（已批准的 M-1 / M-2）

### 1.1 M-1：结果与新建标志

**批准**：新增 `initialize_book_with_result` 与 `create_voucher_with_result`。

**契约**：

```python
def initialize_book_with_result(actor, resource_id, request_key, *,
                                draft_revision=None, version_id=None):
    """返回 (book, created)。created 在事务内确定。"""

def create_voucher_with_result(actor, book_id, request_key, payload, *,
                               ready=False, session_id=None):
    """返回 (result, created)。created 在事务内确定。"""
```

**实现约束**：

| 项 | 要求 |
| --- | --- |
| 返回值形态 | **显式元组** `(result, created)`，不用 contextvars 或全局状态 |
| 阶段 | **账套部分在 W2**，**凭证部分在 W4** |
| **W1 不动业务服务** | W1 只提供 HTTP 安全层，不触碰 `accounting_books.py` / `dynamic_vouchers.py` |
| 原函数兼容 | `initialize_book` / `create_voucher` 签名、返回类型、业务契约**完全不变** |
| 判定位置 | `created` 必须在 `transaction.atomic()` **内部**赋值 |
| 禁止 | 事务外预查询、复制初始化或写入逻辑 |

**HTTP 映射**：`created=True → 201`，`created=False → 200`（同键重放）。

### 1.2 M-2：受保护快照读取复用

**批准**：新 HTTP 读取路径**必须**复用安全读取保护。

**契约**：

| 项 | 要求 |
| --- | --- |
| 落实范围 | **W2–W5 按实际调用路径**逐一落实，不能只保护 `context` 接口 |
| 写入事务内 | 同样**禁止**无保护的完整快照加载 |
| `GuardedSnapshot` | **不接受**调用方任意传入未经绑定或未经授权的对象 |
| 授权前置 | 只能来自 `ledger_api.read_snapshot_guarded(book)`，`book` 必须已经过 `ready_books` 授权 |
| 容量拒绝 | 超限 → **422 `snapshot_capacity_exceeded`**，不截断、不静默跳过 |

---

## 二、PATCH 完整载荷（F01-B）

**PATCH 是整体替换，不是字段级合并。**

### 2.1 六个业务字段必须显式提供

| 字段 | PATCH 时 |
| --- | --- |
| `number` | **必须出现** |
| `date` | **必须出现** |
| `business_id` | **必须出现** |
| `memo` | **必须出现** |
| `document_ids` | **必须出现** |
| `lines` | **必须出现** |

**草稿**允许符合既有服务契约的空值与空数组（如 `memo=""`、`lines=[]`）。

**遗漏字段统一 400 `field_invalid`**，并在 `fields` 中列出缺失字段名。

### 2.2 控制字段

| 字段 | 要求 |
| --- | --- |
| `expected_revision` | **必须提供**，正整数 |
| `ready` | 若提供，**必须是真正的 JSON 布尔值**，不接受 `0`/`1`/`"true"` |
| `replay` | 同上，真布尔 |
| `session_id` | 允许省略（UUID 字符串） |
| `request_key` | **PATCH 不得接受** —— 出现即 400 `field_invalid` |

### 2.3 正式凭证原地修改

**保留**该能力（`PATCH` 带 `ready=true` 对已 `ready` 凭证直接改写，`revision+1`，状态不变）。

**UI-06 默认流程**：显式**退回 → 编辑 → 重新提交**，把原地改写作为高级操作并显著提示。

---

## 三、容量裁决（F01-C）

| 对象 | 上限 | 计算口径 |
| --- | --- | --- |
| 普通错误响应 | **16 384 字节** | 整个最终响应体 |
| **授权后的 409 完整恢复响应** | **65 536 字节** | **整个最终响应体**（含 `error` 与 `current`） |
| 附件 | **2 MiB** | 附件 `data` 长度 |
| 原始 HTTP 请求体 | **65 536 字节** | `Content-Length`，解析前 |
| 现有业务载荷 | **65 536 字节** | `check_payload_size`（`ensure_ascii=False`） |
| 账簿读取容量 | **不变** | 沿用已发布的 8 MiB / 2000 科目等 |

**不改变**账簿原有读取容量。
**不新增**凭证总数硬性写入限制。

**W2–W5 落实要求**：各类容量须明确**计数方式**（字节 vs 条数）与**超限提示**（错误码 + 可操作建议）。

---

## 四、测试矩阵勘误（F01-D）

### 4.1 编号总数

原 R1 矩阵实际 **188 个测试编号**。其中 `M-1`、`M-2` 是**服务增强编号**，
**不计入测试场景数**。

### 4.2 正文实际标记统计（脚本核对）

| 标记 | 数量 |
| --- | --- |
| 实测 | **69** |
| 覆盖 | **20** |
| 推断 | **26** |
| 待实施 | **70** |
| 未显式标记 | **3**（`Z-01`、`Z-03`、`Z-04`） |
| **合计** | **188** |

> 原 D1-R1 报告声称「实测 41 / 覆盖 23 / 推断 34 / 待实施 90」，**与正文标记不符**，
> 且原「逐组实测分布求和为 61」也不等于 41。**以本表为准。**

### 4.3 标记只是文档计数

以上仅为**文档标记统计**，不等于真实证据归属。真实归属见
`3B-2W-W1-evidence` 的测试追踪表。

### 4.4 实施单元映射（原映射有缺口）

| 单元 | 原映射展开 | 补充后 |
| --- | --- | --- |
| W1 | 36 | **36** |
| W2 | 28 | **31**（补 A-09、A-10、A-11） |
| W3 | 18 | **18** |
| W4 | 44 | **47**（补 C-09、C-10、C-11） |
| W5 | 51 | **53**（补 E-03、E-08） |
| W-A | 4 | **4** |

**原缺口**：
- `A-09`、`A-10`、`A-11` 无明确单元 → **W2**
- `C-09`、`C-10`、`C-11` 无明确单元 → **W4**
- `E-03`、`E-08` 无明确单元 → **W5**
- `E-05` **重复归属** → 主归属 **W3**，W4 只做复验

**约束**：
- 每项必须有**唯一主实施单元**
- 跨单元复验与综合 HTTP 验收须**单独记录**，不重复计入场景数
- **不得**把预估自动化测试方法数与场景数混用

---

## 五、公共模块（F02）

新增：

| 文件 | 职责 |
| --- | --- |
| `teaching/book_api.py` | 写接口安全层（方法/身份/参数/请求体/JSON/错误/409 投影） |
| `teaching/test_book_api.py` | 专项测试 |
| `teaching/book_api_test_urls.py` | **测试专用** URLConf |

**边界**：
- 与 `ledger_api` **职责清晰**：`ledger_api` 管**只读核算**，`book_api` 管**写入业务**
- 允许复用稳定工具（`_apply_common_headers`、`is_teacher`、`MESSAGES` 风格），
  **不修改**已发布账簿接口的行为
- **不实现**凭证核算、创建、提交或废弃逻辑
- **不注册**正式 URL

---

## 六、方法、身份与教师检查（F03）

### 6.1 中间件边界

```
【中间件】CSRF 失败 → 403 HTML（先于视图，不可改变）
    ↓
【视图】方法 → 身份 → 教师角色 → 资源无关检查 → 业务授权
```

### 6.2 状态裁决

| 情形 | 状态 | 码 |
| --- | --- | --- |
| 未登录 / 无效 Session | **401** | `not_authenticated` |
| **停用用户** | **401** | `not_authenticated`（视同无效身份） |
| 已认证但非教师 | **403** | `not_teacher` |

**复用** `services.is_teacher`，**不重新发明角色体系**。

### 6.3 方法白名单

| 常量 | 内容 |
| --- | --- |
| `METHODS_GET` | `{GET}` |
| `METHODS_GET_POST` | `{GET, POST}` |
| `METHODS_GET_PATCH` | `{GET, PATCH}` |
| `METHODS_POST` | `{POST}` |

- 未登记方法 → **405**，`Allow` 由**该路由自身的白名单**生成
- `Allow` 必须与白名单**完全一致**，由最终安全响应边界保证
- **HEAD 最终响应正文为空**
- **不自动支持 OPTIONS**

---

## 七、查询参数安全（F04）

| 项 | 值 |
| --- | --- |
| 原始查询串上限 | **4 096 字节** |
| 已知参数单值上限 | **256 字符** |
| 重复已知参数 | **拒绝**，含 URL 编码后的重复名（`page=1&%70age=2`） |
| 未知参数 | **忽略**，但仍计入原始容量 |

**分页工具**：

| 资源 | 默认 | 最大 |
| --- | --- | --- |
| 账套 | 20 | 100 |
| 凭证 | 50 | 200 |

- `page` 范围 **1 至 2 147 483 647**
- 超出实际最后一页的**合法** `page` → 由业务列表接口返回 **200 空列表**
- `TooManyFieldsSent` 保留**安全 400** 边界，**不得转 500**
- **匿名请求不得提前解析 `request.GET`**

**W1 不开发实际列表查询。**

---

## 八、原始请求体安全（F05）

| 项 | 要求 |
| --- | --- |
| 上限 | **65 536 字节** |
| `Content-Type` | 仅 `application/json`，charset 仅 UTF-8 |
| `Content-Encoding` | 非 `identity` → **415**，本层**不自行解压** |
| 检查顺序 | **先查声明长度**，再有界读取 |
| 禁止 | 先完整读 `request.body` 再查长度 |

### 8.1 Content-Length 分类（实测依据）

| 输入 | 判定 |
| --- | --- |
| 合法数字 | 通过 |
| 65 535 / 65 536 | 通过 |
| 65 537 | **413 `payload_too_large`** |
| 缺失 | **400 `invalid_payload`** |
| 空值 | **400 `invalid_payload`** |
| 负数 | **400 `invalid_payload`** |
| 非数字 | **400 `invalid_payload`** |
| 超长数字串 | **413 `payload_too_large`** |
| 声明长度 ≠ 实际可读 | **400 `invalid_payload`** |
| `request.body` 已缓存 | 读缓存，长度仍校验 |
| 请求流已被读取 | **400 `invalid_payload`** |

**不保留模糊的 411/413 二选一**：缺失或非法长度统一 **400**。

**应用层可控范围内**：415 媒体类型、413 超限、400 读取不完整。
**框架/服务器先行拒绝**的情况**单独记录**，不宣称应用能检测全部原始传输字节。

**不修改** `DATA_UPLOAD_MAX_MEMORY_SIZE` 或任何全局配置。

---

## 九、严格 JSON 解析（F06）

| 保护 | 要求 |
| --- | --- |
| 编码 | 严格 UTF-8，失败 → **400 `invalid_json`** |
| 顶层 | 必须为**对象**，否则 **400 `invalid_payload`** |
| 重复键 | 所有嵌套层级都拒绝 → **400 `duplicate_json_key`** |
| `NaN` / `Infinity` / `-Infinity` | 拒绝 → **400 `invalid_payload`** |
| `1e999` 等非有限浮点 | 拒绝 → **400 `invalid_payload`** |
| 嵌套深度 | **上限 20**；根对象深度为 1，第 **21** 层拒绝 |
| `RecursionError` | 捕获 → **400**，**不得 500** |
| 超大整数转换失败 | **不得 500** |
| 孤立代理字符 | 键和值都拒绝 → **400 `invalid_payload`** |

### 9.1 严格类型工具

| 工具 | 规则 |
| --- | --- |
| `expect_bool` | `type(v) is bool`，拒绝 `0`/`1`/字符串 |
| `expect_int` | `type(v) is int`，**拒绝 `bool`**，明确上下界 |
| `expect_str` | `type(v) is str` |
| `expect_uuid` | 仅接受 UUID **字符串**，长度 32/36；**禁止先把任意对象 str 化** |
| `expect_decimal_string` | 符合已批准十进制契约；**禁止浮点** |

**未知字段名不得原样回显。**

**两种载荷大小分别检查**：原始体（F05）与 `check_payload_size`（业务载荷）。

**不修改**现有凭证输入服务的校验规则。

---

## 十、固定错误状态与安全响应（F07）

### 10.1 错误码与状态（每个码唯一）

见 `teaching/book_api.py` 的 `ERROR_STATUS`，共 **24 个公开码**：

| 状态 | 码 |
| --- | --- |
| 400 | `invalid_json`、`duplicate_json_key`、`invalid_payload`、`invalid_parameters`、`field_invalid`、`payload_too_large_business` |
| 401 | `not_authenticated` |
| 403 | `not_teacher` |
| 404 | `book_not_found`、`voucher_not_found`、`attachment_not_found`、`resource_not_found` |
| 405 | `method_not_allowed` |
| 409 | `voucher_conflict`、`voucher_locked`、`voucher_discarded`、`book_request_conflict`、`book_source_changed` |
| 413 | `payload_too_large` |
| 415 | `unsupported_media_type` |
| **422** | **`snapshot_capacity_exceeded`**（正式登记） |
| 503 | `book_busy`、`voucher_busy` |
| 500 | `internal_error` |

**CSRF 失败由框架处理**，**不伪造** `csrf_failed` JSON。

**`book_not_ready` 不发布。**

**所有未知错误码降级为 500 `internal_error`。**

### 10.2 投影规则

| 槽位 | 规则 |
| --- | --- |
| `field` | 白名单；非白名单 → `null` |
| `fields` | 固定结构 `{name: {code, message}}`；**仅 400 类**发布；字段名过滤控制字符 |
| `params` | **按错误码独立白名单 + 类型检查**；`bool` 不通过 `int` 槽 |
| 文案 | **全部来自固定词表** `MESSAGES` |

**禁止回显**：SQL、内部路径、堆栈、数据库连接信息、任意未知字段名、
密码 / Session / CSRF 秘密、其他账套的身份与会计数据。

### 10.3 异常映射

| 源 | 目标 |
| --- | --- |
| `error_list` 与 `error_dict` 两种结构 | 均识别 |
| `book_busy` / `voucher_busy` | **503** |
| `voucher_conflict` | 409，`params={"current": <revision>}`，`field="revision"` |
| 同键不同内容（`request_key`） | 409 `voucher_conflict`，**`field="request_key"`** —— 与 revision 冲突**用字段区分** |
| `voucher_locked` | 409 |
| `voucher_discarded` | 409，带 `same_content`/`discarded_at` |
| 未知 `ValidationError` | 400 `field_invalid` |
| `PermissionDenied` | 由**路由上下文**决定 404 层级，**不读异常文案** |

**依靠机器可读 `code`，不匹配中文文案。**

**如服务缺少稳定错误码**，登记 W2 / W4 的最小增强方案，本阶段不实施。

### 10.4 最终响应边界

- **重新投影**，防止直接构造异常绕过状态码与字段保护
- 普通错误响应 **≤ 16 384 字节**，超限或序列化失败 → 安全降级
- `Cache-Control: private, no-store`
- `Vary` **正确追加** `Cookie`，**保留已有值**
- JSON 使用 UTF-8
- **不添加** ETag 或 Last-Modified

---

## 十一、授权后的 409 冲突恢复（F08）

### 11.1 `current` 固定 10 字段

`id`、`revision`、`status`、`updated_at`、`number`、`date`、
`business_id`、`memo`、`document_ids`、`lines`

`lines` 采用明确投影：`position`、`account`、`debit`、`credit`。

### 11.2 绝不返回

`request_key`、`creation_fingerprint`、`session_id`、`book_id`、`created_at`，
以及其他未知或内部字段。

### 11.3 授权边界

- `current` **仅允许来自已经授权的目标凭证**
- **不能**把任意异常携带的 `current` 直接当作授权证明
- 公共适配层提供**可信调用边界**：`current` 由已授权查询单独取得后**显式传入**，
  不通过异常对象注入

### 11.4 容量与降级

| 项 | 规则 |
| --- | --- |
| 上限 | **65 536 字节**（整个最终响应体） |
| 等值 | **接受** |
| 超 1 字节及以上 | **降级** |
| 降级后状态 | **仍为 409** |
| 降级内容 | 安全 `revision` + 明确重新 GET 提示 |
| 禁止 | **截断凭证**、**伪造 revision** |

**墓碑冲突不返回 `current`。**
**请求键不同内容冲突不伪造 revision 数据。**

---

## 十二、SQLite 争用处理（F09）

**保持**现有事务模式、连接配置与 `retry_sqlite_write`。

**计算纠正**：5 次单次 5 秒等待 + 0.375 秒退避 = **名义 25.375 秒**。
实测 28.023 秒**不能**作为严格上界。

**本轮范围**：
- 只完成 `book_busy` / `voucher_busy` 的安全**错误映射**（→ 503）
- **不实施** HTTP 层伪超时
- **禁止**在事务仍可能写入时提前宣告失败
- **不修改**全局 `timeout`

**后续请求级总预算**须另行设计能在事务与数据库操作层**实际生效**的机制。

---

## 十三、开发自测要求（F10）

必须实际执行并记录：

| 检查 | 基线 |
| --- | --- |
| 全量 Django 测试 | 568 → **634**（新增 66） |
| `test_book_api` 专项 | **66** |
| `test_ledger_api` | 72 |
| `test_ledger_views` | 40 |
| `test_ledger_guards` | 20 |
| 账套及凭证既有专项 | 14 + 13 + 15 |
| 原明细账 | 134 |
| 原总账及试算平衡 | 98 |
| `manage.py check` | 无问题 |
| `makemigrations --check --dry-run` | 无变更 |
| Python 语法检查 | 通过 |
| `git diff --check` | 干净 |

**统计口径**：
- 测试场景数
- 实际自动化测试方法数
- 人工断言数

**三者分别统计，不得混用。**
**不得为达到预估数量减少边界覆盖。**
**尚未实现的正式业务接口不能标记为通过。**

---

## 十四、提交边界

| 提交 | 内容 |
| --- | --- |
| 1 | 本文件 `docs/3B-2W-implementation-contract.md` |
| 2 | `teaching/book_api.py` + `teaching/test_book_api.py` + `teaching/book_api_test_urls.py` |
| 3（如需） | 设计及开发勘误 |

**预期不修改**：`accounting_books.py`、`dynamic_vouchers.py`、`dynamic_ledgers.py`、
`ledger_api.py`、`ledger_views.py`、`models.py`、正式 URLConf。

**如需修改已发布公共模块，必须先说明必要性，不得自行扩大范围。**
