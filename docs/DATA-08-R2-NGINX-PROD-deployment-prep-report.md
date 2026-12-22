# DATA-08-R2-NGINX-PROD 正式部署准备与验收报告

2026-12-22。本报告覆盖 DATA-08-R2-NGINX 人工验收后的正式部署准备阶段（P0～P4）。**本轮未执行任何生产变更：未安装生产 Nginx、未修改服务器配置、未停止或重启任何生产服务、未执行生产备份或停写、未执行 Git 提交/推送/打标签、未执行 DATA-08 CLOSE。** 当前停在等待负责人批准正式维护窗口（P5）的状态。

## 1. 三列进度面板

| 阶段 | 开发完成度 | 阶段关闭完成度 | 正式部署完成度 | 说明 |
| --- | --- | --- | --- | --- |
| P0 隔离验收证据复核 | 100% | 100% | 0% | R2 正式证据 18 文件校验和通过、12/12 场景与关键断言复核通过 |
| P1 数据一致性剩余风险核验 | 100% | 100% | 0% | 6 项核查完成；确定性验证脚本 `tools/r2_p1_verify.py` 5/5 通过 |
| P2 Linux 正式部署配置完善 | 100% | 100% | 0% | 模板/预检/部署/回滚脚本与说明完成，`bash -n` 与 dry-run 通过；未安装到服务器 |
| P3 并发容量与性能测试 | 100% | 100% | 0% | 隔离环境单 Waitress 与 Nginx 双 Waitress 同口径 10/30/60/100/200 并发对照完成（见第 5 节） |
| P4 备份与回滚准备 | 100% | 100% | 0% | 沿用 R1 方案并补充新拓扑对象与回滚清单；现场备份/停写未执行 |
| P5 Nginx 与双 Waitress 正式部署 | 0% | 0% | 0% | **等待维护窗口批准**；服务器当时 SSH 不可达，未触碰 |
| P6 校园网现场验收 | 0% | 0% | 0% | 等待 P5 部署完成 |
| P7 版本归档与正式关闭 | 0% | 0% | 0% | 等待 P6 验收；DATA-08 CLOSE 未批准 |

总体：开发完成度 P0～P4 全部完成（准备阶段 100%）；阶段关闭完成度 5/8（P0～P4 关闭，P5～P7 未开始）；正式部署完成度 0%（生产仍为原单 Waitress 8444 拓扑）。

## 2. P0 隔离验收证据复核

复核对象：`DATA-evidence/DATA-08-R2-NGINX/final-20261222-191710/`（R2 唯一正式证据）。

- `sha256sum -c checksums.sha256`：18 个文件全部 OK（见 `P0-evidence-recheck.txt`）。
- `scenarios.json`：12/12 passed，场景 id 1..12 连续无缺；关键断言逐项复核：
  - S2 同凭证并发：200/409 `voucher_conflict`，仅胜者写入，行项目与 variant 一致；
  - S3 同任务重复提交：1 次提交、1 条任务事件、revision 仅 +1；
  - S5 删除与修改并发：胜者唯一，墓碑/删除/行项目一致；
  - S6 跨账套并行：持锁账套阻塞期间另一账套 <2s 完成，锁等待采样非空；
  - S8 锁等待超时：503 `voucher_busy`、`innodb_lock_wait_timeout` 临时置 1 并恢复 50、采样到 waiter/blocker 锁对、未写入；
  - S9 死锁：`SHOW ENGINE INNODB STATUS` 记录 `LATEST DETECTED DEADLOCK`，应用事务重试成功；
  - S10 杀进程释放锁：kill 前锁可见、kill 后 `data_locks` 归零；
  - S11 重复投递：1 条 `CommandReceipt`、2 条消息 offset；
  - S12 Nginx 崩溃不重放非幂等请求：`nginx_retried_to_second_upstream=false` 且客户端重试 `replay=1` 成功。
- 结论：R2 人工认可的 12/12 结果与证据可重复核验，保留既有悲观锁/事务/版本控制/幂等机制，无需回退。

## 3. P1 数据一致性剩余风险核验

验证脚本：`tools/r2_p1_verify.py`（隔离 MySQL 8.0.23 + Kafka KRaft + 双 Waitress，复用 `tools/r2_nginx_verify.py` 基础设施）。证据：`DATA-evidence/DATA-08-R2-NGINX-PROD/P1-20261222-193653/`，5/5 场景通过（19:36:54–19:38:03，backend1 18601 / backend2 18661，MySQL 28900，Kafka 29000）。

| 编号 | 核查项 | 结论 | 关键证据 |
| --- | --- | --- | --- |
| P1-1 | 应用自身收到 MySQL 1213 并完整事务重试 | 通过 | 外部事务先更新 46 行制造 InnoDB 牺牲者选择；`LATEST DETECTED DEADLOCK` 记录 `WE ROLL BACK TRANSACTION (1)` 且回滚块含 `UPDATE teaching_dynamicvoucher`（应用）；应用进程 pid 38068 在 `retry.jsonl` 记录第 1 次 `OperationalError code=1213`、第 2 次 `success`；请求 200（0.485s），最终 memo `P1-死锁重试`、revision=1、4 行分录与 variant=1 一致 |
| P1-2 | Django 503 中间件真实请求链路 | 通过 | 外部连接持 `practice_practiceattempt` 行锁 + `innodb_lock_wait_timeout=1`（前 50 / 期间 1 / 恢复 50）；表单 `POST /practice/<attempt>/autosave/` 返回 503 `系统繁忙，请稍后重试。`、`Retry-After: 1`、`content-type: text/plain; charset=utf-8`（2.078s）；采样到 attempt 行锁 `X,REC_NOT_GAP` WAITING/GRANTED；数据库 revision 仍 0、`completed_at` 为空；释放锁后同一请求 200 `{"status":"saved","revision":1}` |
| P1-3 | Kafka 发布失败/消费者停机/重试补偿 | 通过 | 消费者停机时发布 202 `queued`（1.125s），DB 未写、topic high=1 committed=-1001；消费者启动后应用一次，revision=1、committed=1/high=1；Broker 停机时发布 503 `unconfirmed`（6.578s，约 `message.timeout.ms=6500`），DB revision 仍 1；Broker 恢复+消费者重启后客户端重试 202 `queued`（0.187s）→ revision=2、memo `P1-Kafka故障`、committed=2/high=2；客户端 `replay=1` 重放 rev 1 → 200 `saved`、revision 仍 2、offset 不变 |
| P1-4 | 跨进程 Session/CSRF/业务写入 | 通过 | 经 backend1（18601）登录后改向 backend2（18661）：`GET /api/books/` 200（0.562s）、`PATCH` 凭证 `DZ-001` 200（0.094s），DB 校验 memo `P1-跨进程`、revision+1、4 行 variant=2；`django_session` 行数 3→3（未新增/丢失会话） |
| P1-5 | MySQL 8.0.23 与 8.0.46 兼容性 | 通过 | 隔离 8.0.23 运行 `manage.py check_platform_mysql` 退出 0：`MySQL 8.0.23 / r2_d9bc78a045: 4 unique indexes, login, session, admin, logout, rollback OK. Users=5, tasks=2, classrooms checked=1.`；生产 8.0.46 只读基线 38 表、`read committed` 会话与 `REPEATABLE-READ` 全局默认均兼容 |

补充核查结论（代码审查 + 上述证据）：

1. **锁协议未改**：`Task -> AccountingBook` 统一顺序、`select_for_update(of=("self",))`、账套锁后重读权限/开放状态、`_write_snapshot()` 锁 `CaseContent`、`lock_task()` 仅自增 `revision` 获取行锁；未引入全表锁或取消悲观锁。
2. **503 链路**：非 API 表单端点由 `DatabaseBusyMiddleware.process_exception` 捕获锁争用返回 503 文本 + `Retry-After: 1`（P1-2 真实链路验证）；API 前缀返回 JSON `db_busy`（单测覆盖）；`teaching/book_api.py guarded_view` 额外捕获锁争用返回 503 `book_busy`（单测覆盖）。1205 不重试，1213 在事务外最多 5 次有限重试（0.025/0.05/0.1/0.2s）。
3. **Kafka 一致性**：发布位于数据库事务之外；消费者在 `transaction.atomic(durable=True)` 内逐消息业务事务 + 显式同步提交 offset；`InvalidEvent` 进入 `RejectedMessage` 隔离；`CommandReceipt(command_id, payload_fingerprint)` 去重；P1-3 覆盖消费者停机/ broker 停机/恢复重试/重放幂等；未发现需要扩大 Kafka 架构的新缺口。已知边界：Broker 不可用时 autosave 发布最多等待约 6.5–8s 后返回 503 `unconfirmed`，客户端按既有 `confirmed/queued/unconfirmed` 流程提示重试。
4. **多进程共享**：Session 为数据库表（P1-4 跨进程验证）；无自定义缓存、无媒体文件落盘（附件存库）；进程内状态仅每进程独立的 Kafka Producer（`lru_cache` + 进程内锁）与未挂载到生产 urlconf 的 `reports_ui/mock_registry`；支持双 Waitress 多进程部署，无需改动。
5. **MySQL 兼容**：原生 SQL 使用 `JSON_TABLE`、`JSON_EXTRACT/TYPE/UNQUOTE`、`REGEXP`、`LOWER()` 函数索引、`IF()/NULLIF()` 表达式唯一索引、`select_for_update(of=("self",))`，均为 MySQL 8.0 通用能力；`FOR UPDATE NOWAIT` 仅测试脚本使用；`performance_schema.data_lock_waits/data_locks`、`information_schema.innodb_trx/processlist` 8.0.23 与 8.0.46 均可用。

## 4. P2 Linux 正式部署配置完善

目标拓扑（未应用，仅准备）：

| 组件 | 监听 | 说明 |
| --- | --- | --- |
| Nginx | `192.168.25.252:8444` | 校园网 HTTP 入口；不强制 HTTPS |
| `accounting-web@8001.service` | `127.0.0.1:8001` | Waitress 4 线程，`python -m platform_config.serve_linux --port %i --threads 4` |
| `accounting-web@8002.service` | `127.0.0.1:8002` | 同上 |
| MySQL | `127.0.0.1:13326` | 共享既有实例 |
| Kafka | `127.0.0.1:9092/9093` | 共享既有 Broker；消费者实例数不变 |
| 遗留 8443 / 8000 | 不触碰 | 未停止、未修改、未纳入部署脚本 |

新增/修改文件（`deploy/linux/prod/`，全部已本地校验，未上传服务器）：

| 文件 | 内容 | 校验 |
| --- | --- | --- |
| `accounting-web@.service` | 用户级模板：`ExecStartPre=manage.py migrate --check`、`ExecStart=... serve_linux --port %i --threads 4`、`Restart=on-failure`、`TimeoutStopSec=65`、`UMask=0077` | 静态审查 |
| `nginx-campus.conf` | `upstream accounting_v030_backend`（8001/8002，`max_fails=1 fail_timeout=5s`，`keepalive 32`）；`proxy_next_upstream error timeout;`（故意省略 `non_idempotent`）；`Host $http_host`、`X-Forwarded-Proto`、`X-Forwarded-For ""`、`Connection ""`；`client_max_body_size 3m`；超时 5s/65s/65s | 与 R2 隔离验证配置及 S12 结论一致 |
| `preflight.sh` | 只读预检：监听端口与 8444/8001/8002/8443/8000/13326/9092/9093 占用、nginx 安装/状态/`nginx -T`、用户级 unit 状态与 `cat`、遗留进程 `/proc/<pid>` 归属、环境键名（值脱敏，仅比对 `ACCOUNTING_PUBLIC_ORIGIN`/settings/DB namespace）、关键源码哈希、`manage.py check`、MySQL ping/版本/隔离级别、Kafka topic 与业务消费组 LAG、8444 当前 `/login/` 状态、磁盘/内存/CPU | `bash -n` 通过；未在服务器执行（SSH 不可达） |
| `deploy-nginx-dual-waitress.sh` | 默认 dry-run；`--apply` 需 `--old-unit`、`--backup-dir` 且存在 `BACKUP-VERIFIED`；前置校验 nginx 已安装、8001/8002 空闲、`OLD_UNIT` active、`ACCOUNTING_PUBLIC_ORIGIN=http://192.168.25.252:8444`、模板 `listen` 匹配、`migrate --check`；写部署快照（units/环境哈希/nginx 配置/`state.txt` 的 `NGINX_WAS_ACTIVE`）；启动 8001+8002 并验 `/login/` 200 → 仅停 `OLD_UNIT` 并等 8444 释放 → 安装 drop-in、`nginx -t` → reload/启动 nginx 并验 8444 `/login/` 200 → 复验双后端；任一步失败 `ERR` trap 自动调用回滚脚本 | `bash -n` 通过；dry-run 输出正确 |
| `rollback-to-single-waitress.sh` | 默认 dry-run；`--apply` 停并 disable `accounting-web@8001/8002`、备份并删除 drop-in、`nginx -t` 后 reload 或 `--stop-nginx`、`enable --now` 原单 Waitress unit、轮询 8444 `/login/` 200；不改动遗留 8443/8000 | `bash -n` 通过；dry-run 输出正确 |
| `README.md` | 拓扑、文件说明、维护窗口顺序、回滚与安全注意事项 | — |

同时将 `deploy/linux/nginx-campus.conf.example`、`nginx-https.conf.example` 的上游端口统一为 8001/8002，与新模板一致。

现场待确认事项（写入 `preflight.sh`，维护窗口前执行）：

- `--old-unit` 真值：当前服务器存在 `accounting-campus.service` 与 `accounting-web.service` 两个用户级 unit（均可能使用 `serve_campus`），须以 `preflight.sh` 输出的 8444 实际监听进程/unit 为准，只停持有 8444 的那个；另一个 unit 不改动。
- Nginx 未安装（上一轮只读基线确认无 `nginx` 二进制）；安装 Nginx 需在批准窗口内进行，脚本在未安装时拒绝 `--apply`。
- 本轮服务器 `ubuntu@192.168.25.252` SSH 连接超时（两次尝试），未能现场复核端口占用/unit/nginx 状态；相关基线来自上一轮只读采集（见 R2 报告），`preflight.sh` 已固化全部只读核查命令，待在维护窗口前执行并留存输出。

## 5. P3 并发容量与性能测试

### 5.1 测试方法（同口径）

- 脚本：`tools/r2_p3_seed.py`（合成数据）+ `tools/r2_p3_capacity.py`（压测与采集），隔离栈复用 `tools/r2_nginx_verify.py` 的 MySQL 8.0.23 + Kafka 4.1.2 KRaft + Waitress + Nginx。
- 每个拓扑使用**全新隔离栈**与同一套种子：`r2_seed.py` + `r2_p3_seed.py`（3 个教师账套各 70 张草稿凭证 = 210 张；200 个专用自动保存练习 attempt；800 个专用提交评分 attempt；合成用户/任务/账套同 R2）。
- 拓扑：
  - `single`：单个 Waitress（4 线程、`connection_limit=200`、`serve` 方式同 `r2_waitress.py`），客户端直连 `127.0.0.1:18601`；
  - `dual`：Nginx（配置与 `deploy/linux/prod/nginx-campus.conf` 同指令：`upstream keepalive 32`、`proxy_next_upstream error timeout`、不启用 `non_idempotent`）→ 两个 Waitress（各 4 线程），客户端访问 Nginx 端口 18721。
- 公共配置：`ACCOUNTING_DRAFT_KAFKA=1`（与生产一致）、Kafka 单消费者（`manage.py kafka_consumer`，实例数与生产一致，未增加）、`ACCOUNTING_DB_CONN_MAX_AGE=0`、MySQL 8.0.23。
- 负载：`login`、`task_query`（学生任务详情页 GET）、`voucher_save`（PATCH 凭证，每 VU 独占凭证与 revision 计数）、`autosave`（Kafka 异步队列 + `autosave/status/` 确认）、`submit_grade`（Kafka 命令 + `commands/receipt/` 确认，每 VU 独占 attempt）、`mixed`（20% 任务查询、10% 账套列表、25% 凭证保存、25% 自动保存、20% 提交评分）；并发 10/30/60/100/200。
- 每轮操作数：`login = max(并发, 20)`，其余 `= max(并发, 100)`；两拓扑相同。每 VU 一条 HTTP/1.1 keep-alive 连接，角色会话共享（登录成本单独由 `login` 负载度量）。
- 时延口径：`login/task_query/voucher_save/mixed` 为单次业务操作 HTTP 时延；`autosave/submit_grade` 的 `latency` 为**端到端**（POST 202 → 轮询确认 `saved`），同时记录 POST 的 HTTP 时延。吞吐 = 操作数 / 墙钟时间。
- 采集：每 0.25s 采集各进程 CPU（Windows API `GetProcessTimes`，% 单核）与工作集、系统 CPU；MySQL `SHOW GLOBAL STATUS`（`Threads_connected/running`、`Innodb_row_lock_waits/time`、`Innodb_deadlocks`、`Handler_rollback`）、`performance_schema.data_lock_waits`、`information_schema.innodb_trx`；每 1s 采样 Kafka 业务消费组 `committed` 与 watermark 差值；每轮结束等待消费组排空并记录偏移。
- 每拓扑预热一次（2×任务查询、2×账套列表、1×凭证保存/自动保存/提交评分，不计入指标）。测试时间 2026-12-22 20:03:20–20:10:25。

### 5.2 结果总表

| 负载 | 并发 | single ops/s | dual ops/s | 提升 | single P95 ms | dual P95 ms | single avg ms | dual avg ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| login | 10 | 8.26 | 12.55 | 1.52× | 1516.0 | 875.0 | 1027.5 | 651.7 |
| login | 30 | 9.06 | 14.66 | 1.62× | 3296.0 | 2047.0 | 2948.5 | 1728.1 |
| login | 60 | 9.06 | 14.71 | 1.62× | 6579.0 | 4031.0 | 5863.7 | 3276.9 |
| login | 100 | 8.89 | 14.81 | 1.67× | 11156.0 | 6656.0 | 10002.6 | 5586.9 |
| login | 200 | 8.87 | 13.99 | 1.58× | 22266.0 | 14141.0 | 19853.5 | 12076.4 |
| task_query | 10 | 32.82 | 59.81 | 1.82× | 360.0 | 204.0 | 295.3 | 163.0 |
| task_query | 30 | 33.5 | 61.54 | 1.84× | 922.0 | 531.0 | 751.8 | 415.8 |
| task_query | 60 | 33.68 | 60.94 | 1.81× | 1765.0 | 969.0 | 1164.1 | 657.8 |
| task_query | 100 | 33.16 | 60.94 | 1.84× | 2907.0 | 1625.0 | 1580.5 | 905.4 |
| task_query | 200 | 13.88 | 59.54 | 4.29× | 14125.0 | 3250.0 | 9834.6 | 1741.6 |
| voucher_save | 10 | 39.28 | 69.59 | 1.77× | 281.0 | 172.0 | 246.2 | 138.6 |
| voucher_save | 30 | 39.51 | 71.12 | 1.80× | 781.0 | 469.0 | 646.3 | 364.7 |
| voucher_save | 60 | 39.51 | 69.54 | 1.76× | 1531.0 | 875.0 | 1013.4 | 583.9 |
| voucher_save | 100 | 39.51 | 70.32 | 1.78× | 2469.0 | 1390.0 | 1340.0 | 779.2 |
| voucher_save | 200 | 39.14 | 67.73 | 1.73× | 4890.0 | 2844.0 | 2642.3 | 1518.6 |
| autosave | 10 | 17.16 | 15.57 | 0.91× | 765.0 | 828.0 | 575.1 | 602.6 |
| autosave | 30 | 19.69 | 33.51 | 1.70× | 1485.0 | 1281.0 | 1328.4 | 775.2 |
| autosave | 60 | 20.45 | 34.05 | 1.67× | 2906.0 | 1609.0 | 2321.8 | 1265.9 |
| autosave | 100 | 19.51 | 38.33 | 1.96× | 5062.0 | 2578.0 | 4224.1 | 2140.4 |
| autosave | 200 | 19.08 | 36.89 | 1.93× | 9796.0 | 5329.0 | 8104.7 | 4332.1 |
| submit_grade | 10 | 15.31 | 15.27 | 1.00× | 860.0 | 781.0 | 647.0 | 649.5 |
| submit_grade | 30 | 18.03 | 25.81 | 1.43× | 1657.0 | 1500.0 | 1375.6 | 949.1 |
| submit_grade | 60 | 19.75 | 30.05 | 1.52× | 3032.0 | 2218.0 | 2396.4 | 1515.4 |
| submit_grade | 100 | 19.46 | 35.96 | 1.85× | 5078.0 | 2735.0 | 4292.8 | 2255.3 |
| submit_grade | 200 | 18.99 | 36.15 | 1.90× | 10359.0 | 5391.0 | 8684.6 | 4449.4 |
| mixed | 10 | 20.26 | 22.46 | 1.11× | 875.0 | 766.0 | 402.5 | 326.1 |
| mixed | 30 | 24.15 | 36.15 | 1.50× | 1437.0 | 1109.0 | 834.0 | 546.9 |
| mixed | 60 | 28.19 | 48.5 | 1.72× | 2328.0 | 1375.0 | 1340.3 | 801.6 |
| mixed | 100 | 27.59 | 50.0 | 1.81× | 3578.0 | 1953.0 | 2340.1 | 1296.2 |
| mixed | 200 | 28.13 | 48.85 | 1.74× | 6953.0 | 4015.0 | 4395.9 | 2554.7 |

- 全部 60 轮（2 拓扑 × 6 负载 × 5 并发）：**HTTP 错误 0、业务冲突 0**，成功率 100%。
- `autosave/submit_grade` 的 POST 时延（202 入队）明显低于端到端：c=200 时 single/dual 的 autosave POST 平均 3230ms/1661ms、submit POST 平均 3556ms/1750ms，其余时间为单消费者批处理与轮询确认耗时；`autosave` c=10 两拓扑均受消费者批处理（`consume timeout=0.5s`）支配，差异属噪声（0.91×）。
- P99（c=200）：single/dual 分别 login 22469/14250、task_query 14328/3328、voucher_save 5078/2922、autosave 9922/5391、submit_grade 10516/5516、mixed 7078/4078 ms。

### 5.3 资源、数据库、锁与 Kafka

| 指标（c=200） | single | dual |
| --- | --- | --- |
| Waitress 进程 CPU 均值 | 78%–294%（4 线程，登录/查询峰值 ~294%，约 3 核） | 两进程合计 ~150%–594%（登录峰值 302%+292%） |
| Waitress 峰值 RSS | 90.8 MB（1 进程） | 84.6 + 84.1 MB（2 进程） |
| Nginx 进程 CPU / RSS | — | worker 0.7%–6.2%，master+worker ~25 MB |
| mysqld CPU 均值 / 峰值 RSS | 10.7%–19.4% / 428.5 MB | 18.7%–34.7% / 431.7 MB |
| Kafka JVM CPU / 峰值 RSS | 0.5%–5.5% / 437.6 MB | 0%–9.1% / 427.0 MB |
| consumer CPU / 峰值 RSS | 0%–14.0% / 70.5 MB | 0%–25.9% / 70.5 MB |
| MySQL `Threads_connected` 峰值 | 6–7 | 8–11（`Max_used_connections` 11） |
| MySQL `Threads_running` 峰值 | 2–4 | 2–6 |
| `data_lock_waits` 峰值 / `innodb_trx` 峰值 | 1 / 1–3 | 10 / 1–6 |
| `Innodb_row_lock_waits` 增量（凭证保存） | 20–45 | 52–137（账套行悲观锁串行化，无超时） |
| `Innodb_deadlocks` / `Handler_rollback` | 0 / 0 | 0 / 0 |
| Kafka 业务组最大 LAG（采样） | 0–25（autosave/submit 13–25） | 0–1 |
| Kafka 最终偏移（practice topic） | committed=high=1500 | committed=high=1500 |
| 系统 CPU 均值（整机 20 核） | 10.9%–27.1% | 14.4%–42.6% |

- 锁等待均来自 `voucher_save` 对同一账套行的 `select_for_update` 串行化（符合悲观锁协议），未出现 1205 超时、1213 死锁或事务回滚；`mixed` 中少量锁等待来自账套写。
- 单 Waitress 在 200 并发下 `task_query` 吞吐从 ~33/s 跌至 13.9/s、P95 升至 14.1s：4 线程 + `connection_limit=200` 的接入/连接上限成为瓶颈；双 Waitress+Nginx 在同样 200 并发下保持 59.5/s、P95 3.25s（4.29×）。
- Kafka 端到端吞吐受单消费者限制（两拓扑均未增加消费者），双 Waitress 提升了 HTTP 接入与确认轮询并发，因此 c≥30 时 autosave/submit 吞吐约 1.4–1.9×；single 拓扑在 c=200 时 LAG 采样 19–24、dual 基本 0，最终均排空到 committed=high。

### 5.4 最终数据一致性（两拓扑均通过）

- 200 个凭证槽位：revision、memo、4 行分录（variant 对应）与 VU 最终状态完全一致。
- 200 个自动保存 attempt：revision、`A01-01` memo 与 VU 最终状态一致，且均未完成。
- 提交评分：730 次成功提交 = 730 条 `completed_at` 记录 = 730 条带 score 记录 = 730 条 `CommandReceipt`；`command_id` 重复 0；`RejectedMessage` 0；提交池使用 730/800。
- Kafka 最终 `committed == high == 1500`（练习 topic），教学任务 topic 无消息（high=0）；两拓扑 `consistency.passed=true`，`monitor_errors` 为空。

### 5.5 结论与限制

- 双 Waitress + Nginx 相对单 Waitress：常规查询/凭证写入吞吐约 1.7–1.85×，200 并发下查询 4.29×，登录 1.6×，混合业务 1.7–1.8×；同时消除了单进程 4 线程/200 连接在 200 并发下的吞吐塌陷，且未取消任何悲观锁、事务、版本控制或权限校验。
- 瓶颈转移：写入受账套悲观锁串行化约束（`Innodb_row_lock_waits` 随并发增加但不超时/不死锁）；Kafka 异步业务受单消费者批处理约束；登录受 PBKDF2 哈希 CPU 约束（约 0.25s/次）。生产如需更高吞吐，应在批准后单独评估消费者实例数/哈希参数，本轮按要求保持既有架构。
- 限制：本机单机隔离环境（客户端与服务同机、20 核、本地 SSD、MySQL 8.0.23 单实例、Kafka 单 Broker），结果用于拓扑相对对照与瓶颈定位，不代表校园网服务器绝对容量；生产切换后按 P6 现场验证。

## 6. P4 正式环境备份及回滚准备

详见 `docs/DATA-08-R2-NGINX-PROD-backup-rollback-checklist.md`，要点：

- **沿用** `docs/DATA-08-R1-backup-plan.md`：MySQL 逻辑备份保持运行（`mysqldump --single-transaction --hex-blob --set-gtid-purged=OFF --no-tablespaces --databases kuaiji_platform kuaiji_demo`）；停写后冷备 Kafka `kafka-data` 与配置；`SHA256SUMS` 自校验；独立隔离实例恢复演练；禁止覆盖线上库与旧备份。
- **新增对象**：`~/accounting-v030` 源码快照（排除 `.venv`/`.local-state`）与关键文件 SHA-256 清单；`~/accounting-runtime/{accounting.env,mysql-admin.cnf,kafka.properties}`；`~/.config/systemd/user/*.service`；`/etc/nginx`（部署后存在时）；`ss -ltnp`、`ps`、用户级 unit 状态、库表行数统计；部署脚本的 `deploy-snapshot-<ts>/`。
- **标记机制**：部署脚本要求 `$BACKUP_DIR/BACKUP-VERIFIED`，仅在第 4 节校验通过后写入。
- **回滚**：拓扑回滚由 `rollback-to-single-waitress.sh`（脚本失败自动触发）；手工兜底步骤、代码回滚（按源码快照）、数据回滚（MySQL dump + kafka-data，保留 Kafka 集群/节点 ID，禁止重新格式化）均已写入清单；不触碰遗留 8443/8000。
- **未执行**：现场备份、停写、恢复演练均等待维护窗口批准；本轮未访问服务器写入任何内容。

## 7. 未覆盖事项、风险与待批准事项

1. **P5 生产切换未批准**：未安装生产 Nginx、未修改服务器配置、未停/重启任何服务。待批准后按 `deploy/linux/prod/README.md` 顺序执行。
2. **服务器不可达**：准备期间 SSH 超时，`--old-unit`、8001/8002 占用、nginx 安装状态、遗留 8443/8000 进程归属须在维护窗口前用 `preflight.sh` 现场确认；`deploy-nginx-dual-waitress.sh` 已内置端口/unit/origin/migrate 前置校验与失败自动回滚。
3. **遗留 8443/8000**：未停止、未删除、未修改；其用途/归属/依赖已记录在 R2 基线，后续处理须另行批准。
4. **Git 与版本归档**：未提交、未推送、未打标签；P7 版本归档等待 P6 验收与负责人指示。
5. **DATA-08 CLOSE 未批准**：保持未关闭状态。
6. **容量结论适用范围**：P3 在单台开发机隔离环境（本地 MySQL 8.0.23、单 Broker Kafka KRaft、本地 Nginx/Waitress，客户端与服务器同机）测得，用于单 Waitress 与双 Waitress+Nginx 的相对对照与瓶颈定位，不等同于校园网服务器绝对容量；生产验收仍须按 P6 现场执行。
7. **Kafka 单消费者**：autosave/提交评分的端到端时延受单个消费者批处理（`consume(num_messages=50, timeout=0.5)`）限制，双 Waitress 提升的是 HTTP 接入与写库并发，不会提升消费者吞吐；保持既有消费者实例数不变（按需求）。
8. **密码哈希成本**：登录接口默认 PBKDF2 约 0.25s/次 CPU，是登录场景吞吐上限的主要因素（单/双拓扑均如此），未为压测修改任何生产哈希配置。

## 8. 人工验收清单

- [ ] 复核 P0：R2 证据 18 文件校验和、12/12 场景断言（`P0-evidence-recheck.txt`）。
- [ ] 复核 P1：5/5 场景结果与 `retry.jsonl`（`P1-20261222-193653/`）。
- [ ] 复核 P2：`deploy/linux/prod/` 模板/脚本与 `README.md`；确认 `--old-unit` 现场取值流程。
- [ ] 复核 P3：`capacity.json` 中单/双拓扑同口径对照、资源/DB/Kafka 指标与最终一致性 `passed=true`。
- [ ] 复核 P4：`docs/DATA-08-R2-NGINX-PROD-backup-rollback-checklist.md` 与 R1 备份方案一致性。
- [ ] 批准维护窗口后执行：`preflight.sh` → P4 备份与 `BACKUP-VERIFIED` → `deploy-nginx-dual-waitress.sh --apply` → P6 现场验收。
- [ ] P6 通过后再决定 P7 版本归档与 DATA-08 CLOSE。

## 9. 证据清单

- R2 正式证据（复核对象）：`DATA-evidence/DATA-08-R2-NGINX/final-20261222-191710/`（18 文件，`checksums.sha256`）。
- 本轮证据目录：`DATA-evidence/DATA-08-R2-NGINX-PROD/`
  - `P0-evidence-recheck.txt`：R2 证据校验和与 12 场景断言复核输出；
  - `P1-20261222-193653/`：`p1-scenarios.json`、`retry.jsonl`、`check_platform_mysql.log`、`consumer.log`、`fixture.json`、`kafka.log`、`migrate.log`、`mysql-init.log`、`mysql.log`、`seed.log`、`waitress-*.log`；
  - `P3-20261222-200316/`：`capacity.json`、`run.log`、`p3-table.md`（主对照表）、`single/`、`dual/`（含 `p3-fixture.json`、`p3-seed.log`、`nginx-p3.conf`、`waitress-*.log`、`consumer.log`、`kafka.log`、`mysql*.log`、`migrate.log`、`seed.log`、`fixture.json`）；
  - `DATA-08-R2-NGINX-PROD-deployment-prep-report.md`：本报告副本；
  - `checksums.sha256`：对上述证据文件（不含自身）的 SHA-256 清单，归档时生成并 `sha256sum -c` 校验通过。
- 文档：本报告、`docs/DATA-08-R2-NGINX-PROD-backup-rollback-checklist.md`、`deploy/linux/prod/README.md`。
- 脚本：`tools/r2_p1_verify.py`、`tools/r2_p3_seed.py`、`tools/r2_p3_capacity.py`（隔离验证/压测，不进入生产运行路径）。
