# 3B-2A-P0 正式发布记录

- 日期：2026-12-09
- 分支：`feature/v0.3.0-resource-center`
- 范围：仅发布凭证生命周期安全收尾专项（移除 `allow_downgrade` 兼容参数）；不包含动态明细账、总账、试算平衡实现，不包含 UI-06
- 状态：独立验收通过，发布文档归档；最终发布 SHA 以 Git 历史与实际远端回读为准

## 一、基线

| 项目 | 值 |
| --- | --- |
| 第四次双线共同基线 | `f5354ed228bdfef038ba521b91f09b0072c7ca2a` |
| 已验收 P0 代码提交 | `84404b7b281ebf7fde0c6a366f6d0e730be566c8` |
| P0 代码提交树 | `81c96d1c1e3d631636f43109fb5b5c1ac7c29e85` |
| 发布前业务 HEAD | `d523eb71e828097f5fa654e4d30b76c6054dd103`（树 `087a6f3f53618f0dae4f78c2cfd6d565344d352e`） |
| UI 分支 | `f5354ed228bdfef038ba521b91f09b0072c7ca2a` |
| 稳定版 `master` | `e4d12c8bce968db5e9a40a20929aae2654ae84b6`（V0.2.2） |

`84404b7..d523eb7` 只有 `docs/3B-2A-P0-development-report.md` 一处新增；全部产品源码、迁移、模板与测试与 P0 提交一致。

## 二、独立验收结论

- 验收报告：`3B-2A-P0-independent-acceptance.md`（本目录，复制自外部验收目录）
- 原始外部证据：`E:/software/kuaiji/audit-3b2a-p0-84404b7/`
- 结论：**通过**，无阻塞缺陷
- 证据清单：30 份，路径唯一、无缺失、SHA-256 全部一致
- 旧版 Django 测试 **201/201**；新版 **204/204**；新版凭证安全专项 **21/21**
- 生命周期矩阵 18 场景通过；并发与墓碑 9 项通过
- 无新增迁移；`manage.py check`、`makemigrations --check --dry-run`、`git diff --check` 均正常

## 三、发布前补充核查

针对独立验收报告中证据覆盖不足的 7 个点，使用隔离数据库补充探针（`release_probe_p0.py`，5 项全部通过），未修改产品源码或测试断言：

1. 同修订号退回与有效保存竞争：5 轮中有效保存胜 4 轮、退回胜 1 轮；负方均为 `VoucherConflict`，最终 revision 均为 1。
2. 并发结束状态：胜方为保存时 `ready`/「竞争校验」，胜方为退回时 `draft`/原摘要；两种结果均为 4 条分录且与竞争前逐行一致。
3. 省略 `expected_revision`：`ValidationError: {'revision': ['请提供有效的凭证修订号。']}`，凭证状态、修订号、会话与分录不变。
4. 废弃键 `ready=True` 重放：合法表头 → `VoucherDiscarded`（指纹状态不同，`same_content=False`）；`ready=False` → `VoucherDiscarded`；不合法表头 → `ValidationError`。三种均不创建凭证，墓碑保持 1 条。
5. 新请求键复用释放编号：既有专项测试 `test_discarded_number_is_reusable_with_a_new_request_key` 直接覆盖。
6. 幂等重放与会话：会话 A 创建、B 接受、C 重放后，返回值与数据库会话仍为 B，`updated_at` 不变；创建重放同样保留原会话。
7. 失败操作副作用：降级、自动保存、放弃有效凭证、越权退回、陈旧修订号、墓碑重放六类失败后，(凭证 1, 分录 4, 墓碑 1) 与凭证快照完全不变。

## 四、当前接口契约

| 起点 | 动作 | 结果 |
| --- | --- | --- |
| `draft` | `update_voucher(..., ready=True)` 校验通过 | `ready`，修订号 +1 |
| `ready` | `update_voucher(..., ready=True)` | `ready`，修订号 +1 |
| `ready` | `update_voucher(..., ready=False)` | `VoucherLocked`，状态与分录不变 |
| `ready` | 显式传 `allow_downgrade` | `TypeError`（参数已移除） |
| `ready` | `save_draft` / `discard_draft` | `VoucherLocked` |
| `ready` | `reopen_voucher`（修订号匹配） | `draft`，修订号 +1，内容与分录不变 |
| `draft` | `reopen_voucher` | 幂等返回当前版本 |
| `draft` | `discard_draft`（修订号匹配） | 删除并写入墓碑 |
| 任意 | 陈旧修订号写入 | `VoucherConflict` |
| 任意 | 越权账套或凭证 | `PermissionDenied` |

`reopen_voucher` 是有效凭证退回草稿的唯一合法服务入口。仓库内无视图、路由或管理命令调用这些服务，本次变更不产生运行时破坏；未来接入页面必须处理 `VoucherLocked` 并引导显式退回。

## 五、归档与证据

| 文件 | 说明 |
| --- | --- |
| `docs/3B-2A-P0-independent-acceptance.md` | 独立验收报告副本，与外部原件哈希一致 |
| `docs/3B-2A-P0-evidence-manifest.sha256` | 30 份证据的 SHA-256，注明原始外部目录 |
| `docs/3B-2A-P0-development-report.md` | 开发报告（随 `d523eb7` 归档） |
| `docs/development-log.md` | 追加本轮发布记录 |

发布补充证据保留在外部目录 `E:/software/kuaiji/release-3b2a-p0-84404b7/`，不随仓库提交。

## 六、遗留风险与前置条件

- 接口收缩属有意行为：任何旧调用方传 `allow_downgrade` 会在开发期立即 `TypeError`，应改用 `reopen_voucher`。
- 明细账若按当前 `status="ready"` 实时派生，退回会改变本期账簿；当前无过账表、状态历史或修订快照。
- 科目保存于 `CaseContent.accounts` JSON，分录只存 `account_code`，无科目外键；父子层级需在查询层构建。
- 一个账套仅一个会计期间，期间来自快照 `company`；跨期与期末结转不在本阶段范围。
- 仅在 SQLite 上验证并发与迁移，未覆盖 PostgreSQL 与正式部署库。

进入 3B-2A 明细账设计前必须先定稿：实时派生还是持久化过账、已过账凭证能否退回、冲销与审计轨迹、报表重算边界。

## 七、发布边界

- 仅发布 P0；未启动动态明细账、总账、试算平衡实现与 UI-06。
- 仅对业务分支执行普通快进推送；不推送 UI 分支、`master`、历史整合分支或 stash 保护分支。
- 不修改工单状态之外的业务数据；`#21` 保持开放。
- 本文档不写入自身提交 SHA，不提前宣称远端推送成功；最终 SHA 与远端状态以 `git ls-remote` 及已登录页面回读为准。
