# 3B-2A-P0 凭证生命周期安全收尾开发报告

- 日期：2026-12-09
- 分支：`feature/v0.3.0-resource-center`
- 状态：开发完成，待独立审核；未推送 Gogs
- 代码与测试专项提交：`84404b7b281ebf7fde0c6a366f6d0e730be566c8`
- 专项提交树：`81c96d1c1e3d631636f43109fb5b5c1ac7c29e85`
- 专项提交父提交：`f5354ed228bdfef038ba521b91f09b0072c7ca2a`

## 一、开发基线

| 项目 | 实际值 |
| --- | --- |
| 第四次整合共同基线 | `f5354ed228bdfef038ba521b91f09b0072c7ca2a` |
| 基线提交树 | `e8a636e600e0add19316a0e83cd62a40fa293762` |
| 稳定版本 `master` | `e4d12c8bce968db5e9a40a20929aae2654ae84b6` |
| UI 分支 | `f5354ed228bdfef038ba521b91f09b0072c7ca2a` |
| Gogs 业务/UI 分支 | 均为 `f5354ed228bdfef038ba521b91f09b0072c7ca2a` |
| Gogs `master` | `e4d12c8bce968db5e9a40a20929aae2654ae84b6` |

## 二、F01 开工检查

- 业务工作树位于 `feature/v0.3.0-resource-center`，HEAD 与提交树均符合任务基线。
- 工作树只有既有未跟踪资产：`.handoff-backup-3B-1A-R1/`、`.workbuddy-ai/`、`docs/v0.3.0-round4/`；无已跟踪文件改动，未清理未跟踪资产。
- UI 工作树 HEAD 为 `f5354ed`，仅有既有未跟踪证据目录；本次未修改 UI 分支。
- 历史 stash 保护分支 `backup/v021-original-ui-stash` 指向 `cf7a4a0010d02b22e47d2adf11ab2fb760046ac8`；`cf7a4a0`、索引 `147d377`、未跟踪 `2e6ee6f` 三个对象均可达。
- 数据库设置：`platform_config/settings.py` 使用 SQLite；开发/测试通过 `two_line_settings` 指向业务线独立状态目录，测试库为内存库 `file:kua_business_tests?mode=memory&cache=shared`。未连接或修改正式数据库。
- 已读取 `docs/integration/round4/release.md`、3B-1C 验收记录、3B-1C-R1 修复记录、`teaching/dynamic_vouchers.py`、动态凭证模型、迁移及相关测试。
- 3B-2 既有工单 [#21](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/21) 保持开放，本次复用该工单范围，未新建工单。

## 三、F02 调用方审查

### 检索结果

| 符号 | 生产调用 | 测试/辅助脚本调用 | 结论 |
| --- | --- | --- | --- |
| `allow_downgrade` | 无 | 仅旧测试显式传 `True` | 兼容入口无生产依赖，可移除 |
| `update_voucher` | 仅 `save_draft` 内部调用 | 动态凭证、自动保存、生命周期、墓碑、快照一致性测试 | 无视图、路由、管理命令调用 |
| `save_draft` | 无生产调用方 | 多组服务级测试 | 浏览器录入入口尚未接入 |
| `reopen_voucher` | 无生产调用方 | 生命周期、自动保存、墓碑、快照一致性测试 | 唯一正式凭证退回草稿路径 |
| `discard_draft` | 无生产调用方 | 自动保存、生命周期、墓碑测试 | 仅草稿可放弃，正式凭证拒绝 |

全仓 `grep` 确认 `dynamic_vouchers` 只被 `teaching` 测试模块引用；`docs/ui-round3-inventory.py` 仅把文件名写入清单，不导入运行。生产代码中不存在把 `allow_downgrade=True` 传入 `update_voucher` 的路径，也不存在管理命令或辅助脚本调用。

### 正式凭证转回草稿的入口

当前唯一合法入口是 `reopen_voucher`：

- 要求账套属于当前教师且状态为已初始化。
- 要求凭证属于该账套。
- 已校验凭证在修订号匹配时转为 `draft`，修订号 `+1`，内容与分录不变。
- 已是草稿时幂等返回当前版本，不推进修订号。
- 越权、跨账套、跨凭证和陈旧修订号均被拒绝。

`save_draft` 与 `discard_draft` 均拒绝 `ready` 凭证；普通 `update_voucher(ready=False)` 也拒绝 `ready` 凭证。

### 受影响的测试

旧测试 `test_explicit_flag_still_allows_a_deliberate_downgrade` 依赖兼容参数，已替换为四项新契约测试，未删除其他安全断言：

- 参数签名不再包含 `allow_downgrade`，显式传入抛 `TypeError`。
- 草稿转有效凭证，以及非法降级失败后表头、修订号、分录完全不变。
- 其他教师和学生越权退回被拒绝。
- 退回后继续编辑并重新转为有效凭证。

其余测试均未传入 `allow_downgrade=True`，无需迁移。

## 四、F03 修改文件

| 文件 | 修改 |
| --- | --- |
| `teaching/dynamic_vouchers.py` | 移除 `update_voucher` 的 `allow_downgrade` 参数与条件分支；移除 `save_draft` 的内部传参；更新函数文档 |
| `teaching/test_voucher_discard_guard.py` | 替换旧兼容参数测试，新增参数移除、降级失败不变性、越权退回、退回后再提交测试 |

未修改模型、迁移、视图、路由、模板、评分、权限或 UI。

保留行为：

- 修订号条件更新与冲突载荷。
- 账套归属、教师权限和跨账套隔离。
- 账套行锁、事务回滚与 SQLite 写锁重试。
- 创建请求键幂等、内容指纹、放弃墓碑和旧键拒绝。
- 合法草稿编辑、正式凭证更新、显式退回及退回后编辑。

## 五、新旧生命周期契约

| 起点 | 动作 | 旧契约 | 新契约 |
| --- | --- | --- | --- |
| `draft` | `update_voucher(..., ready=True)` 且校验通过 | `ready`，修订号 +1 | 不变 |
| `ready` | `update_voucher(..., ready=True)` | `ready`，修订号 +1 | 不变 |
| `ready` | `update_voucher(..., ready=False)` | 默认 `VoucherLocked`；显式 `allow_downgrade=True` 可退回草稿 | 参数已移除；始终 `VoucherLocked` |
| `ready` | `save_draft` | 拒绝，`VoucherLocked` | 不变 |
| `ready` | `discard_draft` | 拒绝，`VoucherLocked` | 不变 |
| `ready` | `reopen_voucher`（修订号匹配） | `draft`，修订号 +1，内容不变 | 不变 |
| `draft` | `reopen_voucher` | 幂等返回当前版本 | 不变 |
| `draft` | `discard_draft`（修订号匹配） | 删除并写入墓碑 | 不变 |
| 任意 | 陈旧修订号写入 | `VoucherConflict` | 不变 |
| 任意 | 越权账套/凭证 | `PermissionDenied` | 不变 |

接口层变化仅影响 `update_voucher` 的显式关键字参数；仓库内没有生产调用方，未来接入页面时必须通过 `reopen_voucher` 退回正式凭证。

## 六、F04 专项测试

`teaching/test_voucher_discard_guard.py` 共 **21 项**通过；其中 `VoucherDowngradeGuardTests` 由 6 项调整为 9 项，净增 3 项。

覆盖对应关系：

| 要求 | 测试 |
| --- | --- |
| 草稿转有效凭证 | `test_draft_promotes_and_rejected_downgrade_preserves_header_revision_and_lines`；既有生成/保存测试 |
| 有效凭证非法降级被拒绝 | `test_plain_update_cannot_downgrade_a_validated_voucher`；新增测试 |
| 原兼容参数已移除 | `test_update_voucher_signature_no_longer_accepts_allow_downgrade` |
| 显式 `reopen_voucher` 正常 | `test_explicit_reopen_keeps_every_field_and_is_idempotent` |
| 陈旧修订号退回被拒绝 | `test_stale_reopen_is_refused_and_keeps_the_newer_version` |
| 越权退回被拒绝 | `test_reopen_rejects_other_teachers_and_students` |
| 退回后继续编辑 | `test_autosave_still_cannot_downgrade_and_reopen_then_save_works`；新增退回后编辑测试 |
| 退回后重新转为有效凭证 | `test_reopen_then_edit_then_promote_again` |
| 失败操作不改变状态、修订号及分录 | 新增测试逐项比较表头、修订号与分录行；既有非法降级测试保留 |
| 墓碑保护无回归 | 既有 `DiscardedRequestGuardTests` 8 项、独立进程/线程测试保持通过 |
| 并发状态一致 | 既有退回与有效保存同修订号竞争测试保持通过 |

未删除既有安全断言；原兼容参数测试被替换为新契约测试，原因是不存在生产调用方，继续保留“显式降级成功”会与消除兼容入口的目标冲突。

## 七、F05 完整回归

| 检查 | 实际结果 |
| --- | --- |
| 修改前全量 Django 测试 | 201 项通过，47.104 s |
| 修改后全量 Django 测试 | **204 项通过**，52.349 s，失败 0、跳过 0 |
| 数量变化 | 201 + 3 项净新增契约测试 = 204；旧兼容测试被 4 项新测试替换，净增 3 项 |
| 专项测试 | `teaching.test_voucher_discard_guard` 21/21 通过 |
| `manage.py check` | `System check identified no issues (0 silenced).` |
| `makemigrations --check --dry-run` | `No changes detected` |
| `git diff --check` | 通过，无空白错误 |

测试使用业务线隔离状态与内存测试库，未修改正式数据库。本轮未新增迁移；模型字段与约束未变。

## 八、F06 明细账开发前置分析

以下仅为设计输入，本阶段未实现明细账查询、余额计算、过账接口或页面。

### 1. 动态账套模型

`AccountingBook` 是动态账套实体：

- `id`：UUID 主键。
- `resource`：所属案例资源，`PROTECT`。
- `source_version` / `source_revision`：二者恰有一个非空，指向案例版本或草稿修订。
- `created_by`：创建教师。
- `request_key`：初始化幂等键。
- `status`：当前只有 `ready`。
- `created_at`。

约束：一个来源二选一；`(created_by, request_key)` 唯一。账套没有独立会计期间字段，期间来自 `content_snapshot.company.period_start/period_end`。账套初始化时把来源内容复制为 `CaseContent` 快照，之后来源案例修改不影响账套。

### 2. 会计科目模型

当前没有独立会计科目表。科目保存在 `CaseContent.accounts` JSON 列表中，字段为：

- `code`：科目编码，模式 `[A-Za-z0-9][A-Za-z0-9_.-]{0,19}`。
- `name`：名称。
- `kind`：`asset`、`liability`、`equity`、`cost`、`income`、`expense`。
- `normal_side`：`debit` 或 `credit`。
- `parent_code`：可选的本地父级科目编码。

初始化快照会保留父级编码并校验父级存在、自引用和循环；`read_voucher_context` 把出现在父级集合中的科目标记为 `postable=false`。凭证分录只保存 `account_code` 字符串，没有科目外键。

### 3. 期初余额来源

`CaseContent.opening_balances` JSON 列表，每行包含 `account`、`debit`、`credit`：

- 科目必须存在于本账套。
- 每行只允许借方或贷方一方有值。
- 全部期初余额必须借贷平衡。
- 初始化时统一格式化为两位小数字符串。
- 没有期初日期、余额版本或独立余额表；期初属于账套快照，期间由 `company` 决定。

### 4. 动态凭证及分录模型

`DynamicVoucher`：

- `id` UUID、`book` 外键、`number`、`date`、`business_id`、`memo`、`document_ids`。
- `status`：`draft` 或 `ready`。
- `revision`：每次成功写入 +1。
- `session_id`：最近写入会话，仅用于冲突归因。
- `request_key`、`creation_fingerprint`：创建幂等与内容指纹。
- `created_at`、`updated_at`。

`DynamicVoucherLine`：

- `voucher` 外键、`position`、`account_code`、`debit`、`credit`。
- 同一凭证内 `position` 唯一；每行只允许借方或贷方一方为正数。
- 默认按 `position` 排序。

数据库约束还要求 `ready` 凭证必须有日期、业务 ID、非空编号和非空摘要。

### 5. 有效凭证的状态定义

有效凭证是 `status="ready"` 的凭证。服务层在转为 `ready` 时校验：

- 至少两行分录。
- 每行科目必须是本账套末级科目。
- 每行金额为正、最多两位小数，且同一行只填一方。
- 借贷合计相等。
- 凭证日期在账套会计期间内。
- 业务和原始凭证属于本账套，原始凭证属于所选业务。

`draft` 可以是空表头、空分录或不平衡内容，不能进入明细账。`reopen_voucher` 只把 `ready` 改为 `draft`，不改内容，因此明细账必须以当前状态过滤，不能把“曾经验证通过”当作永久有效。

### 6. 账套及会计期间隔离规则

- 所有凭证通过 `book` 外键归入账套；读取入口 `ready_books` 同时校验教师归属和账套状态。
- 账套内容快照按 `CaseContent.book` 隔离，业务、原始凭证、科目和期初均来自该快照。
- 当前一个账套对应一个会计期间，没有多期间表；期间开始/结束来自快照 `company`。
- 凭证日期必须在期间内；业务和原始凭证 ID 必须属于同一快照。
- 明细账查询输入至少需要 `actor`、`book_id`，可选日期范围；不能接受跨账套科目或凭证 ID。

### 7. 凭证排序所需字段

现有可用字段：

- 凭证日期 `date`。
- 凭证编号 `number`：非空时按账套唯一；有效凭证必须非空。
- 创建时间 `created_at`、更新时间 `updated_at`。
- 主键 `id`。
- 分录顺序 `position`。

当前没有过账序号、记账时间或凭证序号。建议明细账采用稳定排序：`date`、`number`、`created_at`、`id`，分录按 `position`；若后续需要按过账顺序展示，应新增显式过账序号，而不是依赖数据库返回顺序。

### 8. 金额精度

- 分录金额：`DecimalField(max_digits=14, decimal_places=2)`。
- 输入限制：整数最多 12 位、小数最多 2 位；不接受负数、零、科学计数法和浮点输入。
- 服务层使用 `Decimal` 计算，响应格式化为两位小数字符串。
- 期初余额和业务金额也统一为两位小数。
- 明细账借贷合计、余额和试算平衡应继续使用 `Decimal`，不得改为二进制浮点。

### 9. 科目正常余额方向

`CaseContent.accounts` 的 `normal_side` 表示科目正常余额方向，`kind` 表示六类科目。分录行只记录借方或贷方金额，不记录余额方向。

明细账计算建议：

- 以借方增加、贷方减少计算科目余额，或按 `normal_side` 转为展示方向。
- 期初余额按 `debit`/`credit` 转为带符号余额；展示时按 `normal_side` 判断余额方向。
- 对资产、成本、费用通常借方余额；负债、权益、收入通常贷方余额，但应以数据中的 `normal_side` 为准，不能按编码硬编码。
- 父级科目不可直接记账，但汇总报表可能需要按父子关系汇总；当前 `parent_code` 只在 JSON 中，需在查询层构建树。

### 10. 凭证退回草稿后对明细账的影响

`reopen_voucher` 会把 `ready` 改为 `draft`，修订号 +1，内容与分录不变。影响如下：

- 若明细账实时按 `status="ready"` 计算，退回后该凭证立即从明细账和余额中移除；重新提交后以新修订号重新纳入。
- 若明细账采用过账快照，退回必须定义冲销或反过账规则，不能只改凭证状态。
- 当前没有凭证状态历史表、过账表或修订快照；无法按历史时点重建“退回前”的明细账。
- 3B-2A 开发前必须明确：明细账是实时派生还是持久化过账；是否允许对已过账凭证退回；如允许，冲销、审计轨迹和报表重算边界是什么。
- 建议首版将明细账定义为只读派生视图，仅纳入当前 `ready` 凭证，并在界面/接口明确“退回会改变本期账簿”；若后续需要留存历史报表，再单独设计不可变过账快照，不在 3B-2A 中混入。

当前 `basic_accounting/case_a01.py` 的 `build_reports` 是固定 A01 案例的实时派生账簿参考，使用期初余额和固定业务顺序计算，不是动态账套的通用账簿服务；3B-2A 不应直接复用它。

## 九、实际缺陷与风险

- 未发现阻塞性缺陷；代码与测试提交后全量 204 项通过。
- 本次是有意的接口收缩：`update_voucher` 不再接受 `allow_downgrade`，未来调用方必须改用 `reopen_voucher`；当前仓库无生产调用方，暂无运行时破坏。
- 未来浏览器工作台接入时，必须处理 `VoucherLocked` 并引导用户显式退回，不能依赖普通保存降级。
- 明细账若按当前状态实时计算，退回会改变历史合计；当前没有过账历史或修订快照，需在 3B-2A 设计阶段明确边界。
- 科目以 JSON 保存、分录以 `account_code` 字符串关联，没有科目外键；明细账需自行处理科目存在性、父子层级和改名/快照一致性。
- 当前一个账套只有一个会计期间，没有多期间模型；跨期查询和期末结转不在本阶段范围。
- 未验证非 SQLite 数据库、长期并发压力和正式部署库；本轮无迁移，未触碰正式数据库。
- 未启动动态明细账、总账、报表或 UI-06；未创建重复工单；未推送 Gogs。

## 十、交付与边界

- 报告路径：`docs/3B-2A-P0-development-report.md`。
- 代码与测试专项提交：`84404b7b281ebf7fde0c6a366f6d0e730be566c8`。
- 代码提交树：`81c96d1c1e3d631636f43109fb5b5c1ac7c29e85`。
- 报告文档随后单独提交，最终文档提交 SHA 以 Git 历史及交付回执为准。
- 未修改 `master`、UI 分支、正式数据库、历史证据或 stash 保护分支。
- 复用既有 3B-2 工单 #21，未新建工单；未推送 Gogs。
- 自测通过，停止在本阶段，等待独立审核。
