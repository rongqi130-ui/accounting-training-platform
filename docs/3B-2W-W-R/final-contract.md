# 3B-2W 最终接口契约与实施勘误

适用产品提交 `5400cb2a1d849fa6b32eb4dcfcc1278fcfc10e40`，Git 树 `4134c2645f73455c93a68e63e57cced251ecf360`。此页汇总最终调用口径。字段和安全边界按 [实施补充契约](../3B-2W-implementation-contract.md)、[W1-R1 勘误](../3B-2W-W1-R1-errata.md)、[W2 补充契约](../3B-2W-W2-implementation.md)、[W3 实现](../3B-2W-W3-implementation.md) 和 [W3 验收勘误](../3B-2W-W3-acceptance-errata.md) 执行。[R1 API 契约原稿](api-contract-R1.md) 保留设计阶段的示例和历史口径。

## 正式路由

下表的 `{book}` 与 `{voucher}` 均为 UUID，附件 ID 为整数。末尾斜杠属于路径。

| 路由 | 方法 | 成功响应 |
| --- | --- | --- |
| `/api/books/` | GET / POST | 列表 `items/pagination`。首次初始化 201，同键同来源重放 200，回执为 `book/replayed` |
| `/api/books/{book}/` | GET | 授权账套详情，含会计期间、科目、期初及快照摘要 |
| `/api/books/{book}/context/` | GET | 会计期间、科目、业务与原始单据，包含可访问附件的元数据 |
| `/api/books/{book}/vouchers/` | GET / POST | 页内凭证摘要，支持 `page/page_size/status/number`。创建 201 或合法重放 200，回执为 `voucher/replayed` |
| `/api/books/{book}/vouchers/{voucher}/` | GET / PATCH | GET 返回凭证与有序分录。PATCH 返回 `voucher` |
| `/api/books/{book}/vouchers/{voucher}/reopen/` | POST | `voucher/already_draft` |
| `/api/books/{book}/vouchers/{voucher}/discard/` | POST | `id/deleted` |
| `/api/books/{book}/attachments/{id}/` | GET | 经账套快照双重绑定的附件二进制 |
| `/ledgers/books/{book}/account/` | GET | 指定科目的动态明细账 |
| `/ledgers/books/{book}/general/` | GET | 动态总分类账 |
| `/ledgers/books/{book}/trial-balance/` | GET | 动态试算平衡表 |

账套初始化请求含 `resource_id`、UUID `request_key`，以及 `draft_revision` 或 `version_id` 二选一。账户须为有效教师 Session，写请求须通过框架 CSRF。账套与案例须同时满足教师归属和账套状态约束。分页上限 200，凭证默认每页 50，超出末页返回 200 与空列表。列表按当前页核验分录边界，详情按目标凭证核验。

## 凭证写入与恢复

- 草稿创建使用 `request_key`，可直接创建 `ready:true` 的正式凭证。创建指纹基于原规范化业务载荷及创建状态。编辑和退回保留原指纹。同键同创建体 POST 返回当前凭证，同键不同创建体返回 409，`field:"request_key"`。
- PATCH 具有完整替换语义，显式传入 `number`、`date`、`business_id`、`memo`、`document_ids`、`lines` 和非负整数 `expected_revision`。可附加 `ready`、`session_id`、`replay`。正式凭证可用 `ready:true` 原地修改。退回用 `reopen`。
- 期望修订等于库修订时正常保存并递增一次。仅在库修订等于期望加一、`replay:true` 且业务内容一致时进行幂等确认，库修订保持原值。
- 退回与废弃请求接受 `expected_revision` 和可选 `session_id`。已是草稿的退回返回 `already_draft:true`。废弃只对草稿执行，重复废弃返回 `deleted:false`。废弃事务保留按账套限定的原创建指纹墓碑；存储字段为 `id/book_id/request_key/creation_fingerprint/discarded_at`。原键重放返回 409 `voucher_discarded`，公开参数为 `same_content` 和 `discarded_at`。
- **WA-D01 撤销**。修订冲突为 409 `voucher_conflict`、`field:"revision"`、`params:{"current":<revision>}`，符合实施补充契约 §10.3。恢复对象 `current` 按 §11 授权和限界，正文损坏或过大时使用重新 GET 的恢复提示。
- 缺失 `Content-Length` 的批准应用层口径是 400 `invalid_payload`。原始请求 65,536 字节封顶，业务载荷预算独立；普通错误体上限 16 KiB，完整授权恢复体上限 64 KiB，附件上限 2 MiB。已登录写锁争用按公共契约映射 503。

## 会计联动与验收勘误

账簿实时纳入当前 `ready` 凭证。草稿、退回及废弃草稿不计入账簿，重新提交后重新计入。发布域在 SQLite 上验收。G-10 已验证容量读写，接近容量的界面提示仍部分验证，按人工裁决非阻塞延期至 UI-06。

W-A 原 A02 使用预置账套执行凭证生命周期，S1 另经正常案例编辑入口完成新案例、初始化、正式凭证和三账簿闭环。W2 最终受验 `c8e10c9`，W3 最终受验 `0c475d8`。W-A 结果为 788/788、87.120 秒，真实 Chrome 27 张截图。Z-01 继承固定版本的实测全量，修正矩阵的 188 条与 788 项自动化分别计数。逐项定位见 [修正追踪表](matrix-trace-final-corrected.json)。
