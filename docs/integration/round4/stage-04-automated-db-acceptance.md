# V0.3.0 第四次双线整合 · 阶段四：自动化测试与数据库升级验收

- 日期：2026-12-09
- 整合工作树：`E:/software/kuaiji/v030-integration-04`
- 整合分支：`integration/v0.3.0-round4`
- 整合提交：`222c13e1a6ac1020311c351f6afabed771aab973`
- 整合提交树：`b3e6aeef1c0707499f318848aba87ed2ff2905ec`
- 第一父（业务线）：`0b90ba8592b519250635ccc4f4c22ecbec119d4d`
- 第二父（UI 线）：`6f4c341b1e61a0c81f62923f653bd3422e84534e`
- 证据目录：`E:/software/kuaiji/v030-round4-evidence/stage-04/`
- 结论：**阶段四通过**。201 项 Django 测试与 20 项金额展示层测试全部通过，工程检查无问题，空库迁移与第三次整合旧库升级均通过且历史数据零变化，数据安全专项 41 项与墓碑专项 14 项全部通过；未发现产品缺陷，源码与全部受保护资产未被改动。

---

## 一、固定基线复核（开工前实测）

| 项目 | 任务书 | 实测 | 结果 |
| --- | --- | --- | --- |
| 整合提交 | `222c13e` | `222c13e1a6ac1020311c351f6afabed771aab973` | 一致 |
| 整合提交树 | `b3e6aeef…` | `b3e6aeef1c0707499f318848aba87ed2ff2905ec` | 一致 |
| 第一父（业务线） | `0b90ba8` | `0b90ba8592b519250635ccc4f4c22ecbec119d4d` | 一致 |
| 第二父（UI 线） | `6f4c341` | `6f4c341b1e61a0c81f62923f653bd3422e84534e` | 一致 |
| 第三次整合基线 | `e123c4e` | `e123c4e587235af094158d6b6fee50471ed0ff10` | 一致 |
| 稳定版 `master` | `e4d12c8` | `e4d12c8bce968db5e9a40a20929aae2654ae84b6` | 一致 |

- 开工时整合工作树 `git status --porcelain` 为空，暂存区为空，无未跟踪文件。
- 证据：`f08-git-state.log`、`f08-blobs.log`。

---

## 二、F01 验收环境隔离

| 项目 | 值 |
| --- | --- |
| 环境目录 | `E:/software/kuaiji/v030-dev-env/integration-04/` |
| 源码副本 | `…/integration-04/src/`，由 `git archive 222c13e` 导出，**532 个文件逐个 `git hash-object` 与提交 Blob 比对全部一致**（0 缺失、0 多出、0 不一致） |
| 基线副本 | `…/integration-04/baseline-src/`，由 `git archive e123c4e` 导出，362 个文件 |
| 配置 | `round4_settings.py`（继承归档提交的 `platform_config/settings.py`，只覆盖库路径、媒体目录、上传临时目录与密钥），SHA256 `6da44fc763cd48d83d7d1cef76a5628edd115c639f0987e7d5f10cc0c02bf68f` |
| 数据库 | `state/` 下 11 个独立 SQLite 文件（空库、旧库、迁移后库、安全专项库、墓碑六库），全部为本阶段新建 |
| 附件目录 | `…/integration-04/attachments/`（本项目附件存于数据库 Blob 列，目录仅作隔离声明） |
| 上传临时目录 | `…/integration-04/upload-tmp/` |
| 会话与 CSRF | `sessionid` / `csrftoken`（见下） |
| 运行时 | Python 3.10.6、Django 5.2.20、SQLite 3.37.2、Node.js v22.23.4、Windows 10.0.26100 |

**关于会话与 CSRF 配置的说明（方法学，不是产品问题）**：首轮把 Cookie 名改为 `kua_round4_session` / `kua_round4_csrf` 后，`practice.tests.SelfPracticeTests.test_autosave_restores_partial_draft_and_server_revision` 因断言 Django 标准 Cookie 名而报 `KeyError: 'csrftoken'`，整套 201 项出现 1 个错误。本项目既有开发环境（`v030-dev-env/two_line_settings.py`）对同样情形已有先例：测试运行时必须使用标准 Cookie 名。本阶段不启动长驻服务，Cookie 名不承担隔离作用，故改回标准名后重跑，201 项全部通过。该轮失败完全由审计方设置引起，未改动任何被测代码或测试，也未据此判定产品缺陷。

- 未使用正式库 `accounting-training-platform/db.sqlite3`（mtime 仍 `2026-12-06 12:33`）、业务开发库 `v030-resource-center/db.sqlite3`（0 字节，mtime `2026-12-06 13:14`）、UI 开发库（mtime `2026-12-08 23:51`）、`v030-dev-env/business/db.sqlite3`（mtime `2026-12-06 18:15`），也未使用任何既有审计目录内的数据库。
- 证据：`f01-environment.json`、`f08-databases.log`、`f08-database-digests.txt`、`scripts/round4_settings.py.snapshot`。

---

## 三、F02 全量自动化回归

```
Found 201 test(s).
Ran 201 tests in 48.662s
OK
EXIT=0   wall=51s
```

| 要求 | 结果 |
| --- | --- |
| 发现测试数不少于 201 | **201**，与已验收基线完全一致，无需解释差异 |
| 全部通过 | 201 passed |
| 零失败、零错误 | 0 failure、0 error |
| 无跳过或降低断言 | `skipped` 0 次；19 个测试文件的 Blob 与业务父提交 `0b90ba8` 逐一相同，整合未改动任何测试代码 |
| 保存输出、退出码、耗时 | `f02-full-regression.log`（含 `EXIT=0 wall=51s`） |

**模块分布（实测，共 201）**

| 模块 | 用例数 |
| --- | --- |
| `teaching` | 174（18 个测试文件） |
| `practice` | 17 |
| `basic_accounting` | 5 |
| `finance_roles` | 5 |

其中 `teaching.test_voucher_discard_guard` 18 项、`test_voucher_autosave` 15 项、`test_voucher_lifecycle` 6 项、`test_voucher_snapshot_reads` 7 项、`test_voucher_snapshot_processes` 3 项、`test_dynamic_vouchers` 15 项；登录权限、教师/学生工作台、A01、B01、自主实训、历史成绩、错题、资源中心、七步编辑器、动态评分、动态账套与凭证、草稿自动保存、多会话并发、草稿生命周期安全均在覆盖范围内（对应 `teaching.tests`、`test_case_editor`、`test_resources`、`test_scoring_views`、`test_dynamic_grading`、`test_accounting_books`、`test_phase3a_r1/r2/r3` 等文件）。

**金额展示层（Node）**：`node docs/ui-05-r1/scripts/amounts.test.js` → **20/20 通过，失败 0**（F03-01 至 F03-20 逐项 PASS）。

---

## 四、F03 工程检查

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| Django 配置 | `django check` | `System check identified no issues (0 silenced).`，EXIT 0 |
| 迁移一致性 | `makemigrations --check --dry-run` | `No changes detected`，EXIT 0 |
| 迁移计划 | `migrate --plan` | 26 个迁移操作，含 `0007`、`0008`，EXIT 0 |
| 未应用迁移 | `showmigrations teaching` | 空库 8 项均未应用（预期，空库状态） |
| 工作树空白 | `git diff --check` / `git diff --cached --check` | 均无输出，EXIT 0 |
| Python 语法 | 逐文件 `compile()` | 93 个 `.py` 文件，0 错误 |
| 模板加载与编译 | `django.template.loader.get_template` | 38 个模板全部加载成功，0 失败 |
| `voucher_workspace.js` | `node --check` | OK |
| `autosave.js` | `node --check` | OK |
| 其余 JS（5 个） | `node --check` | 全部 OK（共 7 个 JS 文件） |

证据：`f03-django-checks.log`、`f03-git-checks.log`、`f03-syntax-templates.log`、`f03-node-checks.log`。

---

## 五、F04 全新数据库迁移

空白 SQLite 库执行完整 `migrate`：**26 个迁移全部成功，0 失败**。

| 检查 | 结果 |
| --- | --- |
| 表数量 | **32**：`auth_*` 6、`django_*` 3（含 `django_session`）、`teaching_*` 16、`basic_accounting_*` 2、`finance_roles_*` 4、`practice_*` 1 |
| 迁移记录 | 26 条，七个应用齐全；`teaching` 依次 `0001`…`0008` |
| `DynamicVoucher.session_id` | 存在（`id, number, date, business_id, memo, document_ids, status, revision, request_key, creation_fingerprint, created_at, updated_at, book_id, session_id`） |
| `DiscardedVoucherRequest` 表 | 存在，字段 `id, request_key, creation_fingerprint, discarded_at, book_id` |
| 联合唯一约束 | `CONSTRAINT "unique_discarded_voucher_request" UNIQUE ("book_id", "request_key")` |
| 外键 | `book_id` → `teaching_accountingbook(id)`，模型层 `on_delete=CASCADE`（Django 不在 SQLite DDL 生成 `ON DELETE`，由 ORM 执行级联） |
| 完整性 | `PRAGMA integrity_check` = `ok`；`PRAGMA foreign_key_check` 0 行 |
| journal 模式 | `delete`（项目默认，未改动） |

证据：`f04-fresh-migrate.log`、`f04-fresh-structure.json`、`f04-f05-checks.json`（11 项断言全通过）。

---

## 六、F05 第三次整合旧库升级

**旧库构造**：以 `git archive e123c4e` 的基线源码建立 0006 库（31 张表、24 条迁移），再用基线模型与服务写入代表性数据：

| 数据类别 | 实际写入 |
| --- | --- |
| 教师与学生 | 2 名教师（加入 `teachers` 组）、3 名学生 |
| 班级与教学任务 | 1 个班级、1 个小组、3 条选课、2 个发布、2 个任务（A01 个人、B01 小组）、2 条任务事件 |
| A01 凭证与历史报表 | `VoucherDraft`（version 4）、`VoucherSubmission`（挂在通过事件上） |
| B01 分岗与付款 | 1 个 `Exercise`（stage `paid`）、4 条 `Handoff`、1 条 `PaymentRequest`（`12345.67`）、1 条 `Posting` |
| 自主实训 | 1 条 `PracticeAttempt`（revision 6、score 86、含两条评分明细、已完成时间） |
| 教学资源 | 1 个教师案例（revision 3）+ 版本内容 + 草稿内容 + 评估（参考答案与评分规则） |
| 科目与期初余额 | 9 个科目、3 条期初余额、3 笔经济业务、2 张原始凭证 |
| 动态账套与凭证 | 1 个 `AccountingBook`（ready）+ 内容快照；3 张凭证（1 张未完成、2 张有效，其中 1 张经一次更新到 revision 1）、6 条分录 |
| 测试附件 | 2 个 `CaseDocumentAttachment`（PDF 字节，SHA256 `a0cf4368…`、`030cd85a…`） |

**迁移**：仅应用 `teaching.0007_dynamicvoucher_session_id` 与 `teaching.0008_discardedvoucherrequest`，其余无操作；**第二次执行 `migrate` 输出「No migrations to apply.」**，无重复迁移、无重复数据。

**迁移前后逐项比对**（31 张共有表、215 行、999 个单元格，逐行逐列）

| 检查 | 结果 |
| --- | --- |
| 业务表行数 | 全部不变；仅 `django_migrations` +2、`auth_permission` +4、`django_content_type` +1（新增模型必然产生） |
| 主键 | 无丢失；新增主键仅为上述三张元数据表 |
| 逐字段值 | **0 处变化**（含金额、分数、时间戳、JSON 内容） |
| 外键定义 | 0 处变化 |
| 列 | 仅新增 `teaching_dynamicvoucher.session_id`，无列删除 |
| `session_id` 默认值 | 3 张历史凭证全部为 `NULL`，符合迁移定义（可空、无回填） |
| 附件 | 二进制 Blob 的 SHA256 与迁移前完全一致 |
| 凭证 | 编号 `""` / `PZ-1001` / `PZ-1002`、修订号 `0/1/0`、日期与摘要均保留；分录合计借 13800.00、贷 13300.00 不变 |
| 成绩 | `PracticeAttempt.score=86`、评分明细完整 |
| 完整性 | 迁移后 `integrity_check` = `ok`，外键违规 0 |
| 索引 | 仅新增 `teaching_discardedvoucherrequest_book_id_f9a01938` |

证据：`f05-seed-old.log`、`f05-before.json`、`f05-after.json`、`f05-comparison.json`、`f05-upgrade.log`、`f04-f05-checks.json`（F04+F05 共 31 项断言全通过）。

---

## 七、F06 3B-1C-R1 数据安全专项（隔离库重验）

在 `state/safety.sqlite3`（全新库、全新合成账套）重新验证四组契约：**41/41 通过**。

### 1 草稿保存（A1–A7）

新建草稿（draft/rev 0）、修改（rev 递增、内容更新）、空表头空分录的不完整草稿可保存、连续保存 rev 0→1→2→3、`session_id` 正确落库、旧修订号保存抛 `VoucherConflict`、冲突载荷含完整当前凭证（id/status/revision/表头/分录/会话）。

### 2 并发与幂等（B1–B8）

相同请求键同内容重复创建返回同一凭证且不推进修订号；同键不同内容被拒；响应丢失后 `replay=True` 返回已接受版本；幂等重放不增加修订号、不改写最后写入的 `session_id`；内容不同的重放仍判冲突；两个线程在同一修订号上并发保存**恰有一个成功**，修订号只前进一次。

### 3 废弃与墓碑（C1–C11）

| 检查 | 结果 |
| --- | --- |
| `discard_draft` 删除草稿并写入墓碑 | 通过（1 条墓碑） |
| 同键同内容重放 | `VoucherDiscarded`，`same_content=True` |
| 同键不同内容重放 | `VoucherDiscarded`，`same_content=False` |
| `ready=True` 创建请求 | 同样 `VoucherDiscarded`，无法复活 |
| 新请求键复用旧编号 | 通过（编号已释放） |
| 数据库重新打开（独立进程） | 仍拒绝，墓碑持久有效 |
| 不同账套同请求键 | 通过，作用域按账套隔离 |
| 重复放弃 | 不新增墓碑、不报错（`deleted=False`） |
| 墓碑字段 | 仅 `id/book/request_key/creation_fingerprint/discarded_at`，无编号、摘要、金额、分录 |
| 并发创建与放弃 | 放弃成功后同键请求不再生成凭证，最终凭证数 0 |
| 墓碑写入失败 | 注入异常后草稿与 2 条分录完整回滚、无多余墓碑 |

### 4 凭证生命周期（D1–D15）

草稿→有效凭证正常；`update_voucher(ready=False)` 默认 `VoucherLocked`；`save_draft` 对有效凭证同样 `VoucherLocked`；陈旧修订号冲突；`reopen_voucher` 显式退回且保留表头与分录；重复退回按幂等返回；退回后可继续编辑；有效凭证不能直接放弃；学生、其他教师、跨账套访问均 `PermissionDenied` 且**无数据副作用**（状态与修订号逐字段比对一致）；放弃不存在的凭证按「未删除」安全返回。

`allow_downgrade=True` 兼容参数按任务书要求**保留原状**：实测仍可显式降级（rev 4 draft），作用域仅限内部显式调用，业务入口为 0；本轮未删除、未修改其已验收行为，登记为技术债留待 3B-2A 前处理。

证据：`f06-safety.log`、`f06-checks.json`、`scripts/f06_child.py`。

---

## 八、F07 墓碑数据库升级及回退风险

从 0006 库先升到 0007（此时无墓碑表），再应用 0008，构造真实墓碑后依次验证：

| 步骤 | 结果 |
| --- | --- |
| 0007 → 0008 | 成功；墓碑表建立且为空 |
| 放弃草稿写入墓碑 | 1 条，键 `f268705c-…` |
| 同进程重放 | `VoucherDiscarded` |
| 数据库重新打开（新进程） | `VoucherDiscarded` |
| `sqlite3.backup()` 备份 → 恢复到新文件 | 墓碑仍在（1 条），重放仍被拒，`integrity_check` ok |
| 可丢弃副本回退到 0007 | 墓碑表被删除（`tombstone_table=false`） |
| 回退后仍运行 222c13e 代码 | **创建凭证直接抛 `OperationalError: no such table: teaching_discardedvoucherrequest`** |
| 重新应用 0008 | 表恢复但**行数为 0** |
| 重新应用后重放同一请求键 | **成功创建凭证**（凭证数 2→3），证明「重建表」不等于「恢复墓碑」 |
| 恢复备份后重放 | 重新被拒 |
| 六个 F07 库完整性 | 全部 `ok`，外键违规 0 |

**风险结论**：`0008` 的回退会连同墓碑数据一起删除，且回退后新代码因缺少该表而无法创建/放弃任何凭证。正式环境如确需回退，必须**同时回退代码**，并在回退前备份 `teaching_discardedvoucherrequest` 全表；恢复时以备份回灌，不能依赖重新迁移。本轮仅在可丢弃副本内验证，未对任何正式或开发库执行回退。

证据：`f07-tombstone.log`、`f07-checks.json`、`f07-discarded-key.txt`、`scripts/f07_run.sh`。

---

## 九、F08 源码与受保护资产核验

### 9.1 Git 与远端

| 项目 | 期望 | 实测 |
| --- | --- | --- |
| 整合提交 / 树 | `222c13e` / `b3e6aef` | 一致，验收结束时仍未变 |
| 业务线 HEAD | `0b90ba8` | 一致 |
| UI 线 HEAD | `6f4c341` | 一致 |
| `master` | `e4d12c8` | 一致 |
| Gogs `feature/v0.3.0-resource-center` | `0b90ba8` | 一致（直连 Gogs 回读） |
| Gogs `feature/v0.3.0-ui` | `6f4c341` | 一致 |
| Gogs `master` | `e4d12c8` | 一致 |
| 整合工作树 | 干净 | `git status --porcelain` 为空 |

### 9.2 关键 Blob（与阶段三记录逐一相同）

| 文件 | Blob |
| --- | --- |
| `teaching/dynamic_vouchers.py` | `7998cb4f7519c036046648728a80d9f0f6d0e6f9` |
| `teaching/models.py` | `63135428a4f776a05e6394ef15a1c59dfe42dbf7` |
| `teaching/migrations/0008_discardedvoucherrequest.py` | `b4614493509054fbc4e6b95c10bc6e42d9be1122` |
| `teaching/test_voucher_discard_guard.py` | `d313377000d718223eb431a76083f5938f093875` |
| `basic_accounting/…/edit.html` | `a2d2e343a67a6cc247b0c8126aa72c0865ab3792` |
| `basic_accounting/…/voucher_workspace.css` | `711c2178b4c13a98e431af6b6e45c032aceb9d1d` |
| `basic_accounting/…/voucher_workspace.js` | `7fe70afc0b1a675c1bb6a1722db607ff5e9ece9b` |
| `practice/templates/practice/edit.html` | `de3fc47403e3df849c8ce949af7e18ea42b56d84` |

每个文件同时与其来源父提交（`0b90ba8` 或 `6f4c341`）一致，说明合并没有改写任何已验收源码。

### 9.3 受保护资产

按阶段三 `protected-assets.json` 的算法（逐文件 SHA256 累加 `"<sha>  <relpath>\n"`）重算 41 个目录：

| 项目 | 结果 |
| --- | --- |
| 目录数 | 41 |
| 目录级 `tree_sha256` 一致 | **41/41** |
| 文件数 / 字节数一致 | 41/41 |
| 逐文件哈希一致 | **42452 个唯一路径全部一致**，0 变更、0 缺失 |

说明：`protected-assets.files.sha256` 共 42453 行，比唯一路径多 1 行——`audit-round4-stage01/stage-01-baseline-audit.md` 因该目录同时被「阶段一审计报告」显式列出和 `audit-*` 通配重复登记，两次哈希相同，属清单冗余而非资产异常。

### 9.4 其它边界

- 正式库、业务开发库、UI 开发库、`v030-dev-env/business` 库的 mtime 均早于本阶段开工时间，未被打开写入。
- 历史证据、备份、旧工作树（`v030-integration-01/02/03`、临时工作树 `v030-baseline-3b1c`）均保持原状。
- **观察项（非本阶段行为）**：阶段一记录本地主仓库存在 `stash@{0}`（V0.2.1 时期）；本阶段开工时 `refs/stash` 与其 reflog 均已不存在。本阶段未执行任何 `stash` 操作。不可达对象仍可恢复：`cf7a4a00`「On master: Preserve original daily UI before V0.2.1 fast-forward」（另有其 index/untracked 提交 `147d3774`、`2e6ee6f0`），如需恢复可用 `git branch <name> cf7a4a00`。此项提请人工确认。

证据：`f08-git-state.log`、`f08-blobs.log`、`f08-test-blobs.log`、`f08-protected-assets-verify.json`、`f08-databases.log`。

---

## 十、证据清单与校验

- 清单：`evidence-manifest.sha256`，含本目录全部证据文件与脚本的 SHA256 与字节数。
- 校验方式：按清单逐条重算 SHA256 并比对长度，**真实读取原始文件**，非仅生成清单。
- 数据库摘要另存 `f08-database-digests.txt`（11 个隔离库）；`tomb-backup`、`tomb-restored`、`tomb-restored2` 三者哈希完全相同，佐证备份/恢复为字节级一致。

---

## 十一、本轮性质划分

| 类别 | 内容 |
| --- | --- |
| **本轮实际执行** | F01 环境、F02 201 项 Django + 20 项 Node、F03 全部工程检查、F04 空库迁移、F05 旧库升级与逐字段比对、F06 41 项安全专项、F07 14 项墓碑与回退、F08 源码与 41 项受保护资产核验 |
| **沿用既有结论（本轮未重跑）** | 3B-1C 的 183 项历史结果、3B-1C-R1 的修复结论、UI-04/UI-05 的 52 项相关测试结论；本轮以「201 项全通过 + 测试文件 Blob 未变」间接确认其仍然成立 |
| **未执行** | 阶段五 Chrome 综合回归（按要求禁止提前执行）；真实部署库上的 0008 迁移；长时间压力与多用户并发；非 SQLite 数据库 |
| **预期失败的反证** | F07 中「回退后创建凭证抛 `OperationalError`」「重新应用 0008 后同一请求键可再次建凭证」两项，是为证明回退风险而**故意构造**的预期结果，不是产品缺陷 |
| **真实新增缺陷** | **0 项**。首轮 201 项中的 1 个错误由审计方 Cookie 配置引起，改回标准名后消失，不构成产品缺陷 |

---

## 十二、阶段四验收结论

| 验收条件 | 结果 |
| --- | --- |
| 201 项 Django 测试全部通过 | 通过（201/201，0 跳过） |
| 20 项金额展示层测试全部通过 | 通过（20/20） |
| 工程检查全部通过 | 通过 |
| 全新数据库迁移通过 | 通过（26 迁移、32 表、约束与完整性正确） |
| 第三次整合旧库升级通过 | 通过（仅 0007/0008，重复执行为 no-op） |
| 历史数据及附件完整保留 | 通过（逐字段 0 变化，附件哈希一致） |
| 数据库完整性与外键检查 | 通过（全部 `ok`，0 违规） |
| 草稿安全、并发、幂等、墓碑专项 | 通过（41/41 + 14/14） |
| 已验收源码未被修改 | 通过（8 个关键 Blob 与父提交一致，19 个测试文件未变） |
| 原有分支及远端保持原状 | 通过（本地与 Gogs 三条分支逐一回读一致） |
| 受保护资产完整 | 通过（41/41 目录、42452 文件） |
| 本轮证据可复核 | 通过（清单已逐条校验） |

**判定：阶段四通过，可进入阶段五（Chrome 综合回归）评审。** 本轮未推送任何分支、未改动任何源码或数据库、未启动 3B-2A 或 UI-06、未提前执行阶段五。

### 遗留与待确认

1. `allow_downgrade=True` 兼容参数仍在（按计划留待 3B-2A 前处理）。
2. 0008 回退会删除墓碑且新代码将失效，正式回退须「代码+库」同步并备份墓碑表。
3. 阶段一记录的 `stash@{0}` 在本阶段开工时已不存在（对象 `cf7a4a00` 仍可恢复），需人工确认来源。
4. `protected-assets.files.sha256` 存在 1 行重复路径，建议后续生成脚本去重。
