# DATA-08-R2-NGINX 并发数据一致性补充验收报告

2026-12-22。按《DATA-08-R2-NGINX 并发数据一致性补充要求》执行 N0～N7。本轮只做现有实现审查、最小范围修复、隔离环境 12 场景验证、回归与证据归档；未新增业务功能，未开启无关开发阶段，未修改正式业务数据，未向服务器上传文件或重启服务，未执行 Git 提交/打标签/推送，未执行 DATA-08 CLOSE。**DATA-07 保持 CLOSED；DATA-08 保持开放，等待人工验收。**

## 1. 阶段状态（沿用 N0～N7 编号）

| 阶段 | 内容 | 当前状态 |
| --- | --- | --- |
| N0 | 服务器只读基线与本地隔离栈基线 | 已完成（生产只读，无写入） |
| N1 | 现有锁/幂等/Kafka/Nginx 实现审查 | 已完成（发现 3 项缺口） |
| N2 | 最小范围修复 | 已完成（3 项修复 + 锁争用测试） |
| N3 | 多进程业务一致性核验 | 已完成（场景 1～10，真实 MySQL + 双 Waitress） |
| N4 | Kafka 一致性核验 | 已完成（场景 11 重复消费 + 发布/消费边界审查） |
| N5 | 并发与故障切换核验 | 已完成（场景 6/10/12，真实 Nginx 1.26.2） |
| N6 | 定向与模块回归 | 已完成（定向 49 项、teaching+practice 1112 项） |
| N7 | 证据归档与验收报告 | 已完成，等待人工验收 |

- **功能开发完成度**：`██████████ 100%`（DATA-07 S0～S4 共 5/5，已正式关闭）
- **阶段关闭完成度**：`██████████ 100%`（DATA-07 5/5 已关闭）；DATA-08 正式关闭 `░░░░░░░░░░ 0%`（0/1，待人工批准）
- **DATA-08-R2-NGINX 执行进度**：`██████████ 100%`（N0～N7 8/8 完成）
- **当前任务**：N7 报告已提交，等待人工验收；R2 改动仅在本机，尚未部署到服务器

## 2. N0 环境、边界与隔离数据

### 2.1 服务器只读基线

经用户重新授权后通过 JumpServer 对 `ubuntu@192.168.25.252`（`~/accounting-v030`）执行只读检查，未做任何写操作。结论：四个用户级服务 `accounting-web/mysql/kafka/consumer` 均 `active`；生产入口为 `accounting-campus.service`（`serve_campus --threads 4`，监听 `192.168.25.252:8444`）；另有历史遗留 8443/8000 进程；**服务器未安装 Nginx，无 Nginx 进程**；`kuaiji_demo` 为 MySQL 8.0.46，38 张表，`teaching_classroom` 168、`teaching_accountingbook` 0、`teaching_dynamicvoucher` 0、`teaching_task` 229,824、`practice_practiceattempt` 0。关键文件哈希与本机修复前一致（`teaching/services.py 7ef644f6…`、`teaching/book_api.py 0ba2087c…`、`platform_config/settings.py ddc19404…` 等），生产未应用本轮改动。详见证据 `N0-server-readonly-baseline.md`。

因此 R2 的双 Waitress + Nginx 验证只在本机隔离环境进行，未触碰正式库与正式服务。

### 2.2 本机隔离验证栈（本次正式运行）

| 组件 | 配置 |
| --- | --- |
| MySQL | 真实 MySQL 8.0.23，独立数据目录 `.local-state/r2-nginx-<token>/mysql`，端口 28900，库 `r2_cfe8ba4d86`（每轮随机 token，运行结束清理） |
| Kafka | 真实 Kafka 4.1.2 KRaft（独立数据目录，端口 29000/29100），topic `accounting.r2_cfe8ba4d86.practice.draft.v1` |
| Web | 两个独立 Waitress 进程：18601、18661（`tools/r2_waitress.py`，每进程 4 线程，仅测试用故障钩子） |
| Nginx | 真实 Nginx 1.26.2，监听 18721，上游 18601/18661，配置同 `deploy/linux/nginx-campus.conf.example`（`proxy_next_upstream error timeout;`） |
| 测试数据 | 全部为合成数据（`tools/r2_seed.py`）：`r2_teacher`、`r2_student_a/b`、`r2_practice`、`r2_kafka`、3 个教师账套、学生账套与任务、11 张凭证（含草稿、死锁用 40 行）、2 个练习 attempt；无任何正式数据 |
| 证据 | `DATA-evidence/DATA-08-R2-NGINX/final-20261222-191710/`，运行时间 19:17:10～19:18:05，结果 **12/12 passed** |

## 3. N1 现有实现审查结论

审查确认 DATA-06/07/F01 已建立的账套级行锁协议与幂等机制完整有效，本轮继承未重写：

- **统一锁顺序 `Task -> AccountingBook`**：`teaching/dynamic_training.py` 先 `lock_task()`（`Task.objects.filter(pk=...).update(revision=F("revision"))` 取 Task 行 X 锁），再经 `lock_book_for_write()` 对 `AccountingBook` 使用 `select_for_update(of=("self",))`，不锁定 join 的权限表；`_write_snapshot()` 在账套锁之后锁 `CaseContent`。未发现反向加锁或全表锁。
- **事务边界与重检**：凭证新增/修改/删除、草稿提交、实训提交/退回、评分与重评分均在 `transaction.atomic()` 内先获锁、再重新读取权限与开放状态（`get_user_model()` 重查 `is_active`、`require_open`）、再执行写入；HTTP 响应在事务提交前准备。
- **幂等**：`request_key` 唯一约束（动态凭证/账套请求/发布/动态提交）、`DiscardedVoucherRequest` 墓碑、`CommandReceipt(command_id, payload_fingerprint)`、凭证 `revision` CAS、`Task.revision`、`VoucherDraft.version`、`PracticeAttempt.revision` 条件更新；自动保存超前 revision 返回 409，旧版本不覆盖新版本。
- **Kafka**：`practice/draft_queue.py` 在 `transaction.atomic(durable=True)` 内逐消息处理，业务提交后才同步提交显式 offset；非法消息写 `RejectedMessage` 隔离；发布（`practice/views.py`、`commands_queue.queue()`、`task_queue.enqueue()`）位于数据库事务之外，事务回滚不会产生已发布事件。
- **Nginx**：原示例未显式声明 `proxy_next_upstream`，依赖 Nginx 默认不重放非幂等请求；已显式固化。

发现并仅修复以下 3 项缺口（未改锁协议、未扩大 Kafka 架构）：

1. MySQL 死锁 1213 无有限重试：`teaching/services.py` 的 `retry_sqlite_write()` 原先只处理 SQLite 锁错误，MySQL 死锁直接抛 500。
2. 视图层未捕获的 MySQL 锁争用（1213/1205）会落为 500，无统一 503 繁忙边界。
3. Nginx 示例未显式声明重试策略，存在后续误加 `non_idempotent` 导致写请求被自动重放的配置风险。

## 4. N2 最小范围修复

| 文件 | 变更 | SHA-256 前缀 |
| --- | --- | --- |
| `platform_config/db_errors.py`（新） | 分类 MySQL 1213/1205 与 SQLite busy，不导入业务模型 | `5d1c523ace78` |
| `platform_config/db_busy.py`（新） | `DatabaseBusyMiddleware`：未捕获锁争用统一 503 + `Retry-After: 1`，API 返回 JSON `db_busy` | `914488f4c078` |
| `platform_config/settings.py` | `MIDDLEWARE` 末尾加入 `DatabaseBusyMiddleware` | `a6e25a71f88a` |
| `teaching/services.py` | `retry_sqlite_write()` 扩展：MySQL 仅对死锁 1213 做有限重试（最多 5 次，延迟 0.025/0.05/0.1/0.2s），仅在 `transaction.atomic()` 外层、完整事务且幂等前提成立时重试；**1205 不重试**，直接返回繁忙 | `08d6b018be6e` |
| `teaching/book_api.py` | `guarded_view()` 捕获未预期的锁争用 `OperationalError` → 503 `book_busy` | `01f78e8c6ced` |
| `teaching/test_db_contention.py`（新） | 锁争用边界 7 项测试 | `23708c7ba34a` |
| `deploy/linux/nginx-campus.conf.example` / `nginx-https.conf.example` | `location /` 显式 `proxy_next_upstream error timeout;`，注释声明不得加入 `non_idempotent` | `91ee394624a2` / `c01fbcce1748` |
| `tools/r2_waitress.py` / `r2_seed.py` / `r2_nginx_verify.py`（新，仅验证用，非生产代码） | 隔离栈、合成数据与 12 场景验证脚本 | 见 `N2-source-sha256.txt` |

说明：`lock_book_for_write()` 原有 1205 → `voucher_busy` 逻辑保持不变；死锁重试针对完整事务（`with_book_lock`），依赖 `request_key`/`revision` 幂等，不会产生重复写入。未对无幂等条件的路径重试。

## 5. N3/N4/N5 12 场景验证证据

判定均以数据库最终状态、锁等待采样、事务回滚/进程退出结果、Kafka offset 与 Nginx 日志为准，**不以 HTTP 200 单独判定**。原始记录见 `scenarios.json`。

| # | 场景 | 结果 | 关键证据（数据库最终状态/并发结果） |
| ---: | --- | --- | --- |
| 1 | 同一账套并发修改 | 通过 | 双后端同时 PATCH `book1` 两张凭证均 200；`v1` memo `S1-并发A`/rev 1、`v2` memo `S1-并发B`/rev 1，各自 4 行分录完整无交叉 |
| 2 | 同一凭证并发保存 | 通过 | 同 revision 竞争：一方 200、一方 409 `voucher_conflict`（`current=1`）；最终仅胜方 memo `S2-甲`/rev 1 与 4 行分录，无混合写入 |
| 3 | 同一实训重复提交 | 通过 | 两个不同 `request_key` 同 revision 提交均返回 200，但数据库仅 1 条 `DynamicSubmission`、1 条 `TaskEvent`，任务 `pending/rev 0 → submitted/rev 1` |
| 4 | 评分与凭证修改并发 | 通过 | 评分延迟钩子触发后修改凭证 → 409 `task_locked`；凭证 rev 0、memo `合成凭证` 未被改写；提交快照 memo 与当前一致、评分 60.00；采样到 4 组 `teaching_accountingbook` 行锁等待（waiter `X,REC_NOT_GAP WAITING` / blocker `GRANTED`） |
| 5 | 删除与修改并发 | 通过 | 草稿 `discard` 与 PATCH 竞争：一方 200 `deleted`、一方 404 `voucher_not_found`；凭证行删除、墓碑 1 条、分录 0 条，无“删除后又被改回” |
| 6 | 不同账套并行操作 | 通过 | 外部连接持 `book1` 行锁时，`book1` 请求阻塞（`still_blocked=true`），`book2` 请求 200 仅 0.062s；3 组锁等待采样（含 `innodb_trx LOCK WAIT`）；最终 `book1`=`S6-账套一`/rev 1、`book2`=`S6-账套二`/rev 1 |
| 7 | 自动保存乱序与旧版本覆盖 | 通过 | 动态凭证：旧 rev 409、并发新/旧 [200, 409]、最终 `S7-最新`/rev 2 且分录一致；练习 autosave：超前 rev 1 → 409、rev 0 → 200 saved rev 1、旧 rev → 409，最终 rev 1、memo `S7-练习新` |
| 8 | 锁等待超时 | 通过 | 临时 `innodb_lock_wait_timeout=1`（记录 before 50 / during 1 / restored 50）；外部持 `book1` 锁时 PATCH → 503 `voucher_busy`（2.110s）；`data_lock_waits` 采样到 waiter trx 4851 对 `teaching_accountingbook` 的 `X,REC_NOT_GAP WAITING`、blocker trx 4845 `GRANTED`；凭证保持 `S6-账套一`/rev 1 未写入 |
| 9 | 数据库死锁及事务回滚 | 通过 | 外部事务锁 `book1` 45 行凭证后反向锁账套行触发 1213（外部 `OperationalError 1213`）；`SHOW ENGINE INNODB STATUS` 记录 `LATEST DETECTED DEADLOCK`；应用完整事务重试后 200（0.422s），最终 `S9-死锁后重试`/rev 1、4 行分录与预期一致 |
| 10 | Web 进程异常退出锁释放 | 通过 | 钩子持 `book3` 行锁（marker pid 30396、connection_id 75），`NOWAIT` 确认锁存在后 kill 进程；`data_locks` 2 → 0，`NOWAIT` 可重新获锁；另一后端 PATCH 200，最终 `S10-进程退出后`/rev 1 |
| 11 | Kafka 重复消费 | 通过 | 同一 `command_id` 消息投递 2 次；`PracticeAttempt` rev 1、memo `S11-Kafka重复消费`、`CommandReceipt`=1、`RejectedMessage`=0、committed offset=2、high watermark=2 |
| 12 | Nginx 故障切换期间重复请求与一致性 | 通过 | 顺序同名重复 201/200（`replayed`）仅 1 行 4 分录；并发重复 [201, 200] 仅 1 行；backend2 提交后 `os._exit(1)` 使该请求 502，Nginx 日志 `up=127.0.0.1:18661` 单上游（无逗号，**未重试到第二上游**），原请求体重试 200 `replayed`、仍 1 行 4 分录；backend2 停机期间新请求 201/200 由 backend1 处理且重放仅 1 行 |

补充说明：

- 场景 11 首跑日志出现 `rdkafka ... Failed to acquire idempotence PID ... Coordinator load in progress: retrying`，为 Kafka 刚启动时生产者幂等初始化重试，消息随后正常投递 2 次并被消费 1 次，非一致性缺陷。
- 场景 12 的 Nginx 配置与完整访问日志已随证据保存（`nginx.conf`、`nginx-access.log`），502 记录为 `"POST /api/books/…/vouchers/" 502 … up=127.0.0.1:18661`，证明非幂等 POST 未被自动重放到另一上游。

## 6. 事务与锁规范对照

| 要求 | 落实与证据 |
| --- | --- |
| InnoDB 行级悲观锁 + `atomic()` + `select_for_update()` | 账套锁 `of=("self",)`；场景 1/2/4/6/8 采样均为 `RECORD X,REC_NOT_GAP`，无表锁/全表锁 |
| 继承既有账套级锁协议、统一 `Task -> AccountingBook` 顺序 | 未改锁顺序；场景 4（评分与凭证）按 Task→Book 顺序等待，无死锁 |
| 获锁后重读校验 | 场景 4 评分提交后凭证修改获锁重检返回 409 `task_locked` |
| 不同账套并行、缩短持锁 | 场景 6：`book1` 阻塞期间 `book2` 0.062s 完成 |
| 锁等待超时与死锁异常处理 | 1205 → 503 `voucher_busy`（场景 8）；1213 → 仅完整幂等事务有限重试，耗尽/非幂等/事务内不重试（`test_db_contention`） |
| 死锁/超时未捕获时的统一边界 | `DatabaseBusyMiddleware` → 503 + `Retry-After: 1`，API `db_busy`；`guarded_view` → 503 `book_busy` |
| 异常完整回滚 | 场景 4 未写入；场景 5 删除与修改互斥；场景 8 超时后无部分写入；场景 9 死锁事务回滚后重试结果唯一 |
| 不在持锁事务内做耗时网络/Kafka 阻塞操作 | 代码审查确认 Kafka 发布均在事务外；评分钩子的 1.5s 延迟仅用于制造并发窗口，非生产逻辑 |
| 进程异常退出锁释放 | 场景 10：kill 后连接断开，InnoDB 立即释放行锁（`data_locks` 2→0） |
| Nginx 不对非幂等写请求不安全自动重试 | 示例配置显式 `proxy_next_upstream error timeout;`；场景 12 日志证实 502 未换上游 |

## 7. Kafka 一致性结论

- 事务与发布一致性：发布调用位于数据库事务提交之后，未用 `transaction.atomic` 包裹发布；事务回滚不会产生已发布事件。
- 消费幂等：`CommandReceipt` 以 `command_id` 为主键并校验 `payload_fingerprint`；场景 11 重复投递 2 次仅应用 1 次，offset 正常推进至 2，无拒绝消息。
- 乱序与旧版本：练习 autosave 以 `revision` 条件更新，超前/旧版本均 409（场景 7）；动态凭证旧版本 409 且不覆盖（场景 2/7）。
- 进程异常退出恢复：Kafka 消费组按已提交 offset 重放未提交消息，配合 `CommandReceipt` 幂等；Web 进程退出场景 10 验证数据库锁自动释放、后续请求可继续。
- 未扩大 Kafka 架构，未新增 topic 或改动协议。

## 8. N6 回归结果

- 定向：`manage.py test teaching.test_db_contention teaching.test_voucher_writes teaching.test_a5_scoring_concurrency` → **49 项 OK（skipped=5）**。
- 模块：`manage.py test teaching practice` → **1112 项 OK（skipped=26）**。
- 隔离 12 场景正式运行：**12/12 passed**（`scenarios.json`）。
- 编译/配置检查：本轮修改的 Python 文件通过运行与测试导入；`manage.py check` 无问题。

## 9. 部署配置变更与未覆盖事项

- `deploy/linux/nginx-campus.conf.example`、`nginx-https.conf.example` 仅新增 `proxy_next_upstream error timeout;` 与注释，未改 upstream、端口、TLS 或其他指令；未生成新部署包、未重新打包。
- 本轮修复与示例配置**尚未部署到服务器**；生产仍为单 Waitress 直连 8444、无 Nginx、修复前代码哈希。是否及何时引入双 Waitress + Nginx 形态仍为后续运维审批事项。
- 未对正式服务器做并发压测或故障注入（按“未经批准不操作正式服务器”要求）。
- 场景 8/9 通过临时设置 GLOBAL `innodb_lock_wait_timeout` 与测试钩子构造确定性窗口，仅用于隔离库；结束时已恢复为 50。
- 旧 Kafka 测试组缺失 topic 告警、HTTPS 与整机自启动仍按 R1 报告登记为后续运维事项。
- 未执行 Git 提交/推送/标签，未执行 DATA-08 CLOSE。

## 10. 人工验收清单

1. 审阅本报告及 `scenarios.json`、`N0-server-readonly-baseline.md`、`N2-source-sha256.txt`。
2. 复核 N1 三项缺口与 N2 最小修复范围是否认可（尤其死锁有限重试策略与 503 繁忙边界）。
3. 复核 Nginx 示例 `proxy_next_upstream error timeout;` 策略是否认可。
4. 批准 R2 后，决定是否将本轮改动随版本固化提交并在维护窗口部署到服务器。
5. 决定是否需要在正式环境引入 Nginx 双 Waitress 形态及对应的正式并发验收窗口。
6. 批准后按流程决定 DATA-08 正式关闭与最终发布。

## 11. 证据清单

目录：`DATA-evidence/DATA-08-R2-NGINX/final-20261222-191710/`

| 文件 | 说明 |
| --- | --- |
| `scenarios.json` | 12 场景结果、请求摘要、锁等待采样、死锁记录、最终数据库状态、Nginx 日志摘要 |
| `fixture.json` | 合成数据与对象 ID（仅测试账号） |
| `N0-server-readonly-baseline.md` | 服务器只读基线 |
| `N2-source-sha256.txt` | R2 涉及源码/工具哈希 |
| `nginx.conf` / `nginx-access.log` | 验证用 Nginx 配置与完整访问日志 |
| `migrate.log` / `seed.log` / `mysql.log` / `mysql-init.log` / `kafka.log` | 隔离栈启动与迁移日志 |
| `waitress-18601.log` / `waitress-18661.log` / `consumer.log` | 双 Waitress 与 Kafka 消费者日志 |
| `hold.marker` / `grade.marker` / `drop.marker` | 故障与并发钩子现场标记 |
| `R2-acceptance-report.md` | 本报告副本 |
| `checksums.sha256` | 本目录证据文件 SHA-256 |
