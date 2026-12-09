# 3B-2A-P0 独立验收报告

- 验收对象：移除正式凭证降级兼容参数（`update_voucher.allow_downgrade`）
- 验收日期：2026-12-09
- 验收性质：只读独立复核；未推送、未发布、未改工单状态、未触碰正式库
- 结论：**通过（源码与测试层面）**，无阻塞缺陷；工单 #21 经只读确认仍为开启中

## 一、验收对象与基线

开始验收时先读取实际 HEAD，未把 P0 提交当作 HEAD。

| 项目 | 实际值 | 核对方式 |
| --- | --- | --- |
| 业务分支 | `feature/v0.3.0-resource-center` | `git rev-parse --abbrev-ref HEAD` |
| 业务 HEAD | `d523eb71e828097f5fa654e4d30b76c6054dd103` | `git rev-parse HEAD` |
| HEAD 树 | `087a6f3f53618f0dae4f78c2cfd6d565344d352e` | `git rev-parse HEAD^{tree}` |
| 第四次整合基线 | `f5354ed228bdfef038ba521b91f09b0072c7ca2a`（树 `e8a636e600e0add19316a0e83cd62a40fa293762`） | `git rev-parse` |
| P0 代码与测试提交 | `84404b7b281ebf7fde0c6a366f6d0e730be566c8`（树 `81c96d1c1e3d631636f43109fb5b5c1ac7c29e85`） | `git rev-parse` |
| Gogs 业务分支 | `f5354ed228bdfef038ba521b91f09b0072c7ca2a` | `git ls-remote` |
| Gogs UI 分支 | `f5354ed228bdfef038ba521b91f09b0072c7ca2a` | `git ls-remote` |
| Gogs `master` | `e4d12c8bce968db5e9a40a20929aae2654ae84b6` | `git ls-remote` |
| UI 工作树 HEAD | `f5354ed228bdfef038ba521b91f09b0072c7ca2a` | `git -C v030-ui rev-parse HEAD` |
| stash 保护分支 | `backup/v021-original-ui-stash` → `cf7a4a0010d02b22e47d2adf11ab2fb760046ac8` | `git rev-parse` |
| stash 关联对象 | `147d377`、`2e6ee6f` 均为 `commit` 且可达 | `git cat-file -t` |
| 正式数据库 | `accounting-training-platform/db.sqlite3`，323,584 字节，mtime 2026-12-06 12:33:01.682059900 +0800 | `stat` |
| 工单 #21 | **开启中（open）**，标题「3B-2 动态账簿核算」，0 条评论 | IDE 内置浏览器已登录会话只读读取 |

关键等价性：`git diff --name-status 84404b7..HEAD` 只有 `A docs/3B-2A-P0-development-report.md`；`git diff --stat 84404b7..HEAD -- teaching basic_accounting finance_roles practice platform_config templates static` 为空。即 **HEAD 的产品源码与 P0 提交完全一致**，文档提交只新增报告。

工作树仅有三项既有未跟踪资产：`.handoff-backup-3B-1A-R1/`、`.workbuddy-ai/`、`docs/v0.3.0-round4/`；无已跟踪文件改动。

## 二、隔离与可复现性

- 新旧源码分别从 `f5354ed`、`84404b7` 用 `git archive` 导出到 `old/`、`new/`，导出时使用 `-c core.autocrlf=false`，避免换行转换。
- 逐文件按 Git blob 算法（`sha1("blob <len>\0" + data)`）复核：两树均 **544 个 blob、0 不匹配、0 缺失、0 多余文件**。
- 每次测试使用独立 `AUDIT_STATE` 与内存测试库 `file:audit_p0_<state>?mode=memory&cache=shared`，未连接正式库。
- 源码选择通过 `AUDIT_SOURCE`，未修改任何被测源码或测试。
- 环境：`E:/software/kuaiji/accounting-training-platform/.venv/Scripts/python.exe`，Django 5.2.20。

复现命令（在 `E:/software/kuaiji/audit-3b2a-p0-84404b7` 下；Windows 需用分号分隔 `PYTHONPATH`）：

```bash
cd "E:/software/kuaiji/audit-3b2a-p0-84404b7/new"
AUDIT_SOURCE="E:/software/kuaiji/audit-3b2a-p0-84404b7/new" \
AUDIT_STATE="E:/software/kuaiji/audit-3b2a-p0-84404b7/state-new" \
PYTHONPATH="E:/software/kuaiji/audit-3b2a-p0-84404b7" \
"E:/software/kuaiji/accounting-training-platform/.venv/Scripts/python.exe" \
manage.py test teaching basic_accounting finance_roles practice --settings=audit_settings -v 1
```

> 说明：子进程测试（`test_voucher_*_processes`、`*ProcessTests`）会以当前工作目录启动 `python -c`，因此必须从导出树根运行；在审计根目录运行会得到 `ModuleNotFoundError: platform_config`。这是运行方式问题，不是产品缺陷。最终 `f07-suite-new.log` 记录的是从导出树根运行的正确结果。

## 三、F02 变更审查（8 项检查点）

差异仅两个文件：`teaching/dynamic_vouchers.py`（10 行）与 `teaching/test_voucher_discard_guard.py`。完整补丁见 `evidence/f02-production-diff.txt`、`evidence/f02-test-diff.txt`。

| # | 检查点 | 结论 | 证据 |
| --- | --- | --- | --- |
| 1 | 参数签名移除 `allow_downgrade` | 成立 | `teaching/dynamic_vouchers.py:359` |
| 2 | 守卫改为 `if not ready and status == READY` | 成立 | `teaching/dynamic_vouchers.py:383` |
| 3 | 冲突判断在锁定判断之前 | 成立 | 修订号比较在前，`VoucherLocked` 在后 |
| 4 | 守卫在任何写入/校验之前，无副作用 | 成立 | 守卫位于 `clean_input`、`ensure_number_available`、条件 `update` 之前；探针实测状态逐字段不变 |
| 5 | `save_draft` 不再传兼容参数 | 成立 | `teaching/dynamic_vouchers.py:476` |
| 6 | 文档同步更新 | 成立 | docstring 已改为“始终 `VoucherLocked`” |
| 7 | 旧兼容测试被替换为 4 项契约测试 | 成立 | 签名、`TypeError`+不变性、越权退回、退回后编辑再提交 |
| 8 | 未改模型、迁移、视图、路由、模板 | 成立 | 差异文件清单仅两项 |

测试替换细节：`test_explicit_flag_still_allows_a_deliberate_downgrade` 删除，新增
`test_update_voucher_signature_no_longer_accepts_allow_downgrade`（:208）、
`test_draft_promotes_and_rejected_downgrade_preserves_header_revision_and_lines`（:216）、
`test_reopen_rejects_other_teachers_and_students`（:234）、
`test_reopen_then_edit_then_promote_again`（:241）。无其他安全断言被删除。

## 四、F03 调用方排查

在生产代码中，`update_voucher` 的唯一调用方是 `save_draft`；`save_draft`、`reopen_voucher`、`discard_draft`、`create_voucher` 均无视图、路由、管理命令或脚本调用。`docs/ui-round3-inventory.py` 只是用正则把函数名写入清单，不导入、不执行。

`allow_downgrade` 残留全部位于测试与历史文档：

| 位置 | 性质 |
| --- | --- |
| `teaching/test_voucher_discard_guard.py:208-213` | 新契约测试：断言签名不含该参数、显式传入抛 `TypeError` |
| `docs/3B-2A-P0-development-report.md` | 本次开发报告 |
| `docs/development-log.md`、`docs/v0.3.0-phase3b-1c*.md`、`docs/integration/round4/*.md` | 历史记录，保留原文，未改写 |

结论：移除兼容参数不产生运行时破坏面。证据：`evidence/f03-allow-downgrade.txt`、`evidence/f03-update-voucher-callers.txt`、`evidence/f03-entrypoint-callers.txt`。

## 五、F04 新旧反向验证

同一探针 `audit_probe_p0.py`（11 项，覆盖签名、降级、退回、放弃、晋升、陈旧冲突、越权、墓碑）分别在新旧树执行，输出 `evidence/f04-probe-old.json`、`evidence/f04-probe-new.json`。

归一化随机 UUID 后，两树**只有两个键不同**：

| 观测项 | 旧树 `f5354ed` | 新树 `84404b7` |
| --- | --- | --- |
| `signature` | 含 `allow_downgrade` | 不含 `allow_downgrade` |
| 显式 `allow_downgrade=True` + `ready=False` | 成功降级：`draft`，revision 1 | `TypeError: unexpected keyword argument 'allow_downgrade'`，状态仍为 `ready`/0，内容不变 |
| 普通 `ready=False` | `VoucherLocked`，状态与分录不变 | 相同 |
| `save_draft` 命中 `ready` | `VoucherLocked`，不变 | 相同 |
| `discard_draft` 命中 `ready` | `VoucherLocked`，不变 | 相同 |
| `reopen` 命中 `ready` | `draft`，rev+1，内容保留 | 相同 |
| 草稿 `reopen` 幂等 | rev 不变 | 相同 |
| 草稿晋升 | `ready`，rev 1 | 相同 |
| 陈旧修订号写入 | `VoucherConflict` | 相同 |
| 放弃 + 墓碑 + 同键重放 | 墓碑 1 条；重放 `VoucherDiscarded` | 相同 |
| 越权退回（其他教师/学生） | `PermissionDenied` | 相同 |
| `read_voucher` 与创建结果一致 | 是 | 是 |

这正是本次预期的**唯一行为变化**：旧兼容面被移除，其余生命周期契约逐项一致。

## 六、F05 生命周期 18 场景矩阵

| # | 起点/动作 | 预期 | 结果 | 复核来源 |
| --- | --- | --- | --- | --- |
| S01 | 草稿 → `ready=True` 合法提交 | `ready`，rev+1 | 通过 | 探针 `promote_draft`；专项测试 |
| S02 | `ready` → `ready=True` 修改 | `ready`，rev+1 | 通过 | `teaching/test_dynamic_vouchers.py` |
| S03 | `ready` → `ready=False` | `VoucherLocked`，不变 | 通过 | 探针 + 专项 |
| S04 | `ready` → 显式 `allow_downgrade=True` | `TypeError`，不变 | 通过 | 探针（新树） |
| S05 | `ready` → `save_draft` | `VoucherLocked`，不变 | 通过 | 探针 |
| S06 | `ready` → `discard_draft` | `VoucherLocked`，不变 | 通过 | 探针 |
| S07 | `ready` → `reopen`（rev 匹配） | `draft`，rev+1，内容不变 | 通过 | 探针 `reopen_ready` |
| S08 | `draft` → `reopen` | 幂等，rev 不变 | 通过 | 探针 `reopen_draft_idempotent` |
| S09 | `draft` → `discard`（rev 匹配） | 删除并写墓碑 | 通过 | 探针 |
| S10 | 任意 → 陈旧修订号写入 | `VoucherConflict` | 通过 | 探针 `stale_update` |
| S11 | 跨账套/跨凭证访问 | `PermissionDenied`/冲突 | 通过 | `test_voucher_autosave`、`test_dynamic_vouchers` |
| S12 | 越权 `reopen`（教师/学生） | `PermissionDenied` | 通过 | 探针 + 专项 |
| S13 | `reopen` → 编辑 → 再提交 | `ready`，rev 3 | 通过 | 专项 `test_reopen_then_edit_then_promote_again` |
| S14 | 非法降级失败后不变性 | 表头/rev/分录全不变 | 通过 | 探针 `unchanged=true`；专项 |
| S15 | 放弃后同键重放 | `VoucherDiscarded` | 通过 | 探针 |
| S16 | 重复放弃 | 幂等，墓碑仍 1 条 | 通过 | 专项 |
| S17 | 墓碑写入失败 | 删除回滚 | 通过 | 专项 |
| S18 | 退回与有效保存同修订号竞争 | 单赢家，无双重写入 | 通过 | 专项并发测试 |

## 七、F06 并发与墓碑 9 项

| # | 项目 | 结果 | 测试 |
| --- | --- | --- | --- |
| 1 | 墓碑写入失败回滚删除 | 通过 | `test_failed_tombstone_write_rolls_the_delete_back` |
| 2 | 重复放弃只留一条墓碑 | 通过 | `test_repeated_discard_is_idempotent_and_keeps_one_tombstone` |
| 3 | 墓碑按账套与所有者隔离 | 通过 | `test_tombstone_is_scoped_to_the_book_and_the_owner` |
| 4 | 墓碑不含会计数据 | 通过 | `test_tombstone_holds_no_accounting_data` |
| 5 | 放弃与旧创建并发不产生两份凭证 | 通过 | `test_discard_and_the_old_create_request_never_produce_two_vouchers` |
| 6 | 退回与有效保存同修订号单赢家 | 通过 | `test_reopen_and_validated_save_on_the_same_revision_have_one_winner` |
| 7 | 两线程重放同键均被拒 | 通过 | `test_two_threads_replaying_a_discarded_key_are_both_refused` |
| 8 | 独立进程旧创建请求被拒 | 通过 | `test_old_creation_request_is_refused_by_a_fresh_process` |
| 9 | 读取与退回仍为单条 JOIN | 通过 | `test_read_and_reopen_still_use_one_join_statement` |

`DiscardedVoucherRequest` 不在读取路径，读取仍为单条 `LEFT OUTER JOIN`，与开发报告一致。

## 八、F07 回归与静态检查

| 检查 | 旧树 `f5354ed` | 新树 `84404b7` | 预期 |
| --- | --- | --- | --- |
| 全量 Django 测试 | **201 项通过**，48.019 s | **204 项通过**，47.132 s | 201 / 204 |
| `teaching.test_voucher_discard_guard` | 18 项通过，1.827 s | **21 项通过**，1.819 s | 18 / 21 |
| `manage.py check` | no issues | no issues | 无问题 |
| `makemigrations --check --dry-run` | No changes detected | No changes detected | 无变更 |
| `git diff --check f5354ed..84404b7` | 空输出（exit 0） | — | 无空白错误 |
| `py_compile` 变更文件 | 通过 | 通过 | 通过 |

数量关系自洽：新增 4 项契约测试、删除 1 项旧兼容测试，净增 3 项（201 → 204）；专项模块 18 → 21。

## 九、F08 明细账设计输入核对

以下为对源码的独立核对结果，仅作 3B-2A 设计输入，本阶段未实现明细账。

1. **账套**：`AccountingBook` 有 `id`、`resource`（PROTECT）、`source_version`/`source_revision`（二选一约束）、`created_by`、`request_key`、`status`（仅 `ready`）、`created_at`；**无会计期间字段**。
2. **科目**：无独立科目表；`CaseContent.accounts` 为 JSON，字段 `code`/`name`/`kind`/`normal_side`/`parent_code`；`read_voucher_context` 用父级集合计算 `postable`（`teaching/dynamic_vouchers.py:118-123`）。
3. **期初**：`CaseContent.opening_balances` JSON（`account`/`debit`/`credit`），无期初日期、无独立余额表。
4. **凭证**：`DynamicVoucher` 含 `status`（`draft`/`ready`）、`revision`、`session_id`、`request_key`、`creation_fingerprint`；约束 `dynamic_voucher_status_matches_header` 要求 `ready` 必须有日期、业务 ID、非空编号与摘要。
5. **分录**：`DynamicVoucherLine.account_code` 为字符串，**无科目外键**；`position` 唯一；金额 `DecimalField(max_digits=14, decimal_places=2)`；单行只允许一方为正。
6. **期间**：来自快照 `company.period_start/period_end`，`teaching/dynamic_vouchers.py:162-163` 校验凭证日期在期间内；一个账套对应一个期间。
7. **排序字段**：现有 `date`、`number`、`created_at`、`updated_at`、`id`、`position`；无过账序号或记账时间。
8. **金额精度**：服务层用 `Decimal`、最多两位小数、拒绝负数/零/科学计数法/浮点；明细账合计不得改用二进制浮点。
9. **余额方向**：分录只记借贷金额，`normal_side` 在 `accounts` 中；需按数据而非编码前缀判断方向，父级科目不可直接记账。
10. **退回影响**：`reopen_voucher` 仅把 `ready` 改为 `draft`、rev+1、内容不变；当前无过账表与修订快照，实时派生方案下退回会立即改变本期账簿。

`basic_accounting/case_a01.py::build_reports(vouchers, opening=None)` 使用固定 `ACCOUNTS`/`OPENING`，仅服务 A01（`is_a01` 限定 `code=="A01"`、`version==1`、个体模式），是静态派生参考，不是通用账簿服务；其金额解析不得与动态凭证契约混用。

需在 3B-2A 前明确的设计问题（开发报告已列，独立复核认可）：实时派生还是持久化过账；是否允许退回已过账凭证；冲销与审计轨迹；报表重算边界；多期间模型；科目改名/快照一致性；父级汇总口径。

## 十、F09 保护面与边界

| 项目 | 结果 |
| --- | --- |
| 业务分支 HEAD | 仍为 `d523eb7`，未推送 |
| Gogs 业务/UI/`master` | 分别仍为 `f5354ed` / `f5354ed` / `e4d12c8` |
| UI 工作树 | HEAD `f5354ed`，仅既有未跟踪目录 `.workbuddy-ai/`、`docs/ui-01/`、`docs/ui-02/` |
| `master` 本地/远程 | 未修改 |
| stash 保护分支与三个对象 | 可达，未修改 |
| 正式数据库 | 大小与 mtime 与基线一致，未打开写入 |
| 历史证据 | 未覆盖，仅在本审计目录新增文件 |
| 工单 #21 | 只读确认仍为**开启中（open）**，0 条评论；未做任何写操作；页面显示状态「待启动」 |
| P0 发布 / 3B-2A 实现 / UI-06 | 未进入 |

## 十一、风险与判定

未发现阻塞缺陷。需要业务线注意的既有边界：

- 接口收缩属有意行为：未来任何调用方传 `allow_downgrade` 会立即 `TypeError`；接入页面必须改用 `reopen_voucher`，并处理 `VoucherLocked`。
- 当前仓库无生产调用方，因此无运行时破坏；一旦接入视图而未更新，会在开发期显式失败，属于可接受的快速失败。
- 明细账若按当前 `status="ready"` 实时派生，退回会改变历史合计；当前无过账快照，须在设计阶段定稿。
- 科目为 JSON、分录无外键、单账套单期间、仅在 SQLite 上验证，均限制 3B-2A 的实现选择。

**验收判定：通过。** 工单 #21 经只读确认仍为开启中，建议保持开放至 3B-2A 完成；是否合并/推送由业务线负责人决定，本审计不代为执行。

## 十二、证据清单

根目录：`E:/software/kuaiji/audit-3b2a-p0-84404b7/`

| 文件 | 内容 |
| --- | --- |
| `3B-2A-P0-independent-acceptance.md` | 本报告 |
| `evidence-manifest.sha256` | 下列文件的 SHA-256 |
| `audit_settings.py` | 隔离设置 |
| `audit_probe_p0.py` | 新旧对照探针 |
| `evidence/f01-head-vs-p0.txt` | HEAD 与 P0 差异 |
| `evidence/f02-diffstat.txt` | 差异统计 |
| `evidence/f02-name-status.txt` | 差异文件清单 |
| `evidence/f02-production-diff.txt` | 生产代码补丁 |
| `evidence/f02-test-diff.txt` | 测试补丁 |
| `evidence/f03-allow-downgrade.txt` | 兼容参数残留 |
| `evidence/f03-update-voucher-callers.txt` | `update_voucher` 调用方 |
| `evidence/f03-entrypoint-callers.txt` | 各入口调用方 |
| `evidence/f04-probe-old.json` | 旧树观测 |
| `evidence/f04-probe-new.json` | 新树观测 |
| `evidence/f04-probe-diff.json` | 归一化后的真实差异 |
| `evidence/f07-suite-old.log` | 旧树全量 201 |
| `evidence/f07-suite-new.log` | 新树全量 204 |
| `evidence/f07-special-old.log` | 旧树专项 18 |
| `evidence/f07-special-new.log` | 新树专项 21 |
| `evidence/f07-check-old.log` / `-new.log` | `check` |
| `evidence/f07-makemigrations-old.log` / `-new.log` | 迁移检查 |
| `evidence/f07-diff-check.txt` | 空白检查（空） |
| `evidence/f09-ls-remote.txt` | Gogs 引用 |
| `evidence/f09-issue-21.txt` | 工单 #21 只读状态（开启中） |
| `evidence/f09-export-blob-check.txt` | 导出树 544/544 校验 |
| `evidence/check-old.log` / `check-new.log` | 初次 `check` |
| `evidence/migrate-old.log` / `migrate-new.log` | 隔离库迁移 |
