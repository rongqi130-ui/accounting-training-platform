# 3B-2W-W3 教师凭证读取接口实施补充契约

对应 W3 产品提交见开发报告。配套 `3B-2W-api-contract-R1.md`、`3B-2W-implementation-contract.md` 与 `3B-2W-W1-R1-errata.md`。

## 正式路由与范围

| 路由 | 方法 | 实现 |
| --- | --- | --- |
| `GET /api/books/<uuid:book_id>/context/` | GET | `voucher_views.context` |
| `GET /api/books/<uuid:book_id>/vouchers/` | GET | `voucher_views.collection` |
| `GET /api/books/<uuid:book_id>/vouchers/<uuid:voucher_id>/` | GET | `voucher_views.detail` |
| `GET /api/books/<uuid:book_id>/attachments/<int:attachment_id>/` | GET | `voucher_views.attachment` |

四条路由注册在 `teaching/book_urls.py`，`app_name = "books"` 不变。路由白名单均为 `METHODS_GET`，`Allow` 为 `GET`；`HEAD` 与 `OPTIONS` 一并 405，与 W2 账套接口一致。

身份、教师角色、方法、查询串与错误投影全部复用 `book_api`（W1 公共层）。业务授权复用 `dynamic_vouchers.ready_books`，即 `created_by AND resource__creator` 双归属加 `status=ready`。`PermissionDenied` 按路由 scope 映射为 `book_not_found`、`voucher_not_found`、`attachment_not_found`，同层级越权与不存在文案相同。

## 受保护快照读取（M-2）

`context` 与 `attachment` 都不加载完整快照正文作为授权前置。两条路径先经 `ready_books` 取得已授权账套，再调用 `book_views._validated_context`，后者把校验回调传给 `ledger_api.authorized_context`，最终由 `read_snapshot_guarded` 完成：

1. `PROBE_SQL` 只读五个字段的存储字节数和总量；
2. 存储超限在不读正文的前提下抛 `SnapshotStorageExceeded`，映射 422 `snapshot_capacity_exceeded`；
3. 正文 `LOAD_SQL` 重复绑定快照 ID、账套 ID、科目 4 MiB 与整体 8 MiB 两项条件；
4. 解码后先跑共有结构校验，再跑本条路由的额外校验，最后才计算重新序列化容量。

`GuardedSnapshot` 新增 `content_id` 与 `source_documents_storage` 两个只读槽位，用于把附件查询绑定到同一次受保护读取取得的快照身份。构造点只有 `read_snapshot_guarded` 一处，属性仍在 `__slots__` 内，不新增可触发查询的属性访问。

`context` 的额外校验覆盖经济业务编号与类型、日期与金额、单据归属业务、单据类型与公开字段集；`source_documents` 的结构损坏与编码异常一律固定 500，不吞掉、不截断、不回显原值。

## 凭证列表

分页沿用 `book_api.parse_pagination`：`page` 默认 1、上限 2 147 483 647，`page_size` 默认 50、上限 200，超出上限返回 400 `invalid_parameters`，合法但超过末页返回 200 空列表。排序 `created_at DESC, id`，与 R1 契约一致。

`status` 只接受模型枚举值，`number` 为精确匹配，空串按空串精确匹配，不做前缀或大小写折叠。两条过滤都作用在数据库层。

分录统计在同一条语句内完成：分页子查询先取当前页凭证，再与 `FilteredRelation` 限定的分录做 `LEFT OUTER JOIN`，位置限定 `BETWEEN 1 AND 30`。同一条语句里的 `EXISTS` 子查询检测该凭证是否存在范围外分录；一旦存在即判定为结构损坏并返回固定 500，不返回部分统计。行数受 `MAX_ENTRY_ROWS` 约束，`(voucher, position)` 唯一约束把每张凭证的 JOIN 上限固定在 30 行。

金额经 `StoredVoucherAmount` 在 SQL 内先验证 SQLite 实际存储形态（`typeof` 为 `integer`/`real`、正数、小于 10^12、`round(x, 2)` 等于自身），再 `CAST` 为十进制文本。Python 侧用 `Decimal` 累加得到 `debit_total`、`credit_total`，不经浮点。非法存储形态标记为 `invalid`，由投影层拒绝为固定 500，而不是四舍五入后发布。

列表不返回 `lines` 与 `session_id`。查询数与 `page_size` 无关，实测 7 条语句。

## 凭证详情

`dynamic_vouchers.read_voucher_with_positions` 与原 `read_voucher` 共用同一条单语句 JOIN，额外加 `LIMIT MAX_ENTRY_ROWS + 1` 哨兵，用来识别超出范围的第 31 行。guarded 路径先对 `ready_books` 结果取账套，未授权账套在读取凭证行之前即返回 404，保证越权请求不触达凭证正文。

响应含 `book_id`、`session_id`、`revision`、`created_at`、`updated_at`，不含 `request_key`、`creation_fingerprint`。`session_id` 只作为编辑提示，不参与授权。草稿空值语义保留：`number`、`memo` 为空串，`date`、`business_id`、`session_id` 为 `null`，`document_ids` 为空数组。

## 原始单据附件

只服务 `application/pdf`、`image/png`、`image/jpeg`。容量上限取 `attachment_validation.ATTACHMENT_LIMIT`，即 2 MiB（2 097 152 字节），等值接受、超 1 字节即拒绝。类型不在白名单返回 404 而非 415，避免泄露存在性。

权限、归属、类型与容量检查全部内联在返回二进制的**同一条 SQL** 中：账套双归属加 ready、`content_id`、`document_id` 属于受保护快照、快照正文存储文本相等（防止检查与读取之间快照被替换）、`content_type IN (…)`、`typeof(data) = 'blob'`、`LENGTH(data) BETWEEN 1 AND 2097152`。因此在检查与读取之间扩容，该语句直接取不到行，不会返回超限字节。实测并发扩容到 2 097 668 字节后请求仍只返回原 532 字节。

响应头保留 `Content-Disposition`（`inline; filename*=UTF-8''…`）、`Content-Length`、`X-Content-Type-Options: nosniff`，并叠加公共 `Cache-Control: private, no-store` 与 `Vary: Cookie`。文件名经 `ntpath.basename` 去路径、按 Unicode `C*` 类别去控制字符、长度上限 180，退化输入统一回落到 `attachment`；非字符串输入同样回落，不向上抛异常。响应不提供任何服务器路径。

## 测试责任

W3 主归属编号：A-08、A-15、C-09、C-10、C-11、E-02、E-05、G-02、G-03、G-06、G-09、N-04、N-05、N-07、N-13、N-14、X-01 至 X-05。

新增 `teaching/test_voucher_views.py`，48 个测试方法，全部经生产 URLConf 与公共安全层，不 monkeypatch 视图返回。分组覆盖路由形态、身份与双归属、方法与查询参数、排序与金额精度、分录读取有界性、快照容量与结构编码、附件边界与响应头、附件竞态、只读不改数据。

本轮未开放任何写操作，未实现凭证创建、修改、提交、退回或废弃。

## 本轮发现并修复的缺陷

1. `read_voucher_with_positions` 原先在越权请求上仍执行凭证与分录的 JOIN 读取（虽然结果为 404）。已改为先取账套再读凭证，越权请求不触达凭证行。
2. `_safe_filename` 对非字符串输入调用 `ntpath.basename` 抛 `TypeError`。已改为先做类型判断并回落 `attachment`。

两处均已用回退修复的方式复测：回退后对应测试失败，恢复后通过。
