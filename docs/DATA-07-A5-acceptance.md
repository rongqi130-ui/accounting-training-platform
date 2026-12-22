# DATA-07-A5 并发正确性与容量验收报告（接续验收）

日期：2026-12-21
状态：**A5 七项验收内容证据核验通过，等待人工验收**；未执行 A5 CLOSE，未执行 DATA-07 CLOSE，未提交、未推送、未合并，未进入 DATA-08。

## 1. 基线与接管边界

| 项 | 值 |
| --- | --- |
| 工作目录 | `E:/software/kuaiji/v030-delivery`（已迁移到 `D:\kuaiji\v030-delivery`，E 盘原路径为目录联接） |
| 分支 | `release/v0.3.0-final` |
| HEAD | `7bd2efff6d8ab7cab7cadd5feaf9f5e8db5f7297`（未变化） |
| 工作树 | 223 项（82 修改 + 141 未跟踪），含原 Codex 中断前 7 个重点文件；本轮仅新增验收报告 1 个文件 |
| 原始任务书 | `docs/DATA-07-A5-concurrency-plan.md`，配合 `DATA-07-A5-recovery-contract.md`、`DATA-07-A5-paging-contract.md` |
| 真实教学数据 | `db.sqlite3`、`.demo-state/usage*.sqlite3` 哈希测试前后一致；正式 MySQL 3306（服务 PID 6552）未操作；正式 Kafka 无监听 |

本轮代码改动仅限两处最小修复，均为验收工具，不涉及业务规则、模型、迁移或正式配置：

1. `tools/a5_real_recovery.py`：新增 `backend_probe_statements(namespace)`，对 root 探测 SQL 显式限定隔离 schema 并校验命名空间格式，修复真实 MySQL 故障恢复轮 `(1046, 'No database selected')`。
2. `tools/a5_f01_reverify.py`：抽取 `adapt()`，F01-10 在保留产品层 `ValidationError(code="voucher_busy")` 语义的前提下，核验其 `__cause__` 为原始 `OperationalError(1205)`；其余 SQL 探针仍严格要求 1205。
3. 新增 `tools/test_a5_real_recovery.py`（2 项离线回归测试，已通过）。

### 1.1 D 盘迁移说明（按用户指示“用D盘吧”）

- E 盘仅剩约 925 MB，且卷影副本保留已删除数据，删除旧文件无法回收可用空间。
- 已将 `v030-delivery` 与 `DATA-evidence` 迁移至 `D:\kuaiji\`，E 盘原路径建立目录联接，既有绝对路径与 Git 仓库继续可用；历史隔离状态目录迁移至 `D:\kuaiji-local-state-archive` 并保留联接。
- 迁移后 `E:\software\kuaiji\v030-delivery` 解析为 `D:\kuaiji\v030-delivery`，`ROOT.parent/DATA-evidence` 解析为 `D:\kuaiji\DATA-evidence`，venv 仍通过目录联接使用。
- E 盘旧副本保留在 `E:\software\kuaiji\.v030-delivery-old-on-e` 与 `.DATA-evidence-old-on-e` 作为回退，人工验收后可删除。
- 迁移后所有全量回归、定向测试与真实 Chrome 分页验证均在 D 盘完成。

## 2. R0 接管核验

- 7 个重点文件完整保留，未覆盖、未重写、未回退；原持续压测进程已正常退出，无 29000—29099 监听残留。
- 实际证据位于 `DATA-evidence/DATA-07/A5/`（非 `v030-delivery/DATA-evidence` 旧路径）。
- 原 Codex 失败记录、首次失败日志全部保留。

## 3. R1 100 人持续并发压测（复用 `A5-07-SOAK/a507r3_58d72caf7406`）

直接复用既有完整证据，未重跑、未缩短窗口、未降低标准：

| 指标 | 实测 |
| --- | --- |
| 并发 / 稳态窗口 | 100 用户 / 600 s（实际请求跨度 608.944 s） |
| HTTP 请求 / 完成尝试 | 48,264 / 4,279（Kafka 记录 8,558） |
| 延迟 | P50 1118.375 ms、P95 2365.977 ms、P99 2474.968 ms（阈值 5000 ms） |
| 确认超时 / 非预期错误 | 0 / 0 |
| 锁等待增量 / 死锁增量 | 0 / 0 |
| MySQL 峰值连接 | 10 |
| Kafka 峰值 lag / 排空耗时 | 46 / 848.873 ms |
| 最终位点 | practice topic high=committed=8559，teaching topic high=committed=1 |
| 监控覆盖 | 607 样本，跨度 610.387 s |
| 运行结果 | `outcome.json`: passed=true，state=stopped，errors=[] |

结论：100 人长时间持续并发压测达到原定验收要求。

## 4. R2 真实 MySQL / Kafka 故障恢复（`A5-06-REAL`）

五种隔离故障模式全部通过，均使用独立命名空间、独立 MySQL 数据目录与独立 Kafka cluster/topic/group：

| 模式 | 命名空间 | 关键结果 |
| --- | --- | --- |
| consumer | `a507r3_554c3105cb74` | lag>0 时终止消费者；发布 65、有效回执 63、revision 61、初始 lag 65、最终 lag 0、评分 100；数据库已提交但 offset 未提交重放幂等；回滚窗口未提交 offset；真实 Kafka 账本核对通过 |
| web1 | `a507r3_503360f6a08f` | 应用组重建 1 次，恢复后 HTTP/MySQL/Kafka 一致 |
| nginx | `a507r3_22f6516eb82d` | 应用组重建 1 次，恢复后一致 |
| mysql | `a507r3_043a240d2577` | 自动重启 0 次、人工重启 1 次；同库同实例身份；未提交事务回滚 true；恢复前后数据库与 Kafka 一致 |
| kafka | `a507r3_f44325c3c5f5` | 自动重启 0 次、人工重启 1 次；同 cluster 身份；恢复前后一致 |

- 首次 mysql 轮 `a507r3_3adbfabc1848` 失败（`No database selected`）保留；修复后通过。
- 隔离压测与故障注入分开执行；未污染真实教学数据。
- 失败恢复轮证据保留，不覆盖、不删除。

## 5. R3 F01 复验与真实 Chrome 分页

### 5.1 F01-01～F01-12（`A5-03-REVERIFY/a507r3_84da8b66cda3`）

- 全部通过，`f01-mysql.log` 含完成标记 `A1 R2 MYSQL CONSISTENCY VERIFICATION COMPLETE`；`outcome.json`: passed=true，state=stopped。
- 首次轮 `a507r3_1a8d2c3ea198` 在 F01-10 失败并保留：原历史脚本只匹配 `"1205"`，而产品层已将 MySQL 1205 转为 `ValidationError(code="voucher_busy")`。
- 最小适配后未改产品语义，F01-10 同时接受原始 `OperationalError(1205)` 与 cause 为 1205 的 `voucher_busy`；F01-11/12 保持严格 SQL 探针 1205 断言并通过。

### 5.2 真实 Chrome 分页（`A5-05-BROWSER`）

- 首次轮 `a507r3_df84967cf436` 失败保留：Kafka 启动阶段 `IOException: 磁盘空间不足`，属 E 盘环境阻塞，不是业务断言失败。
- 迁移 D 盘后重跑 `a507r3_81895dbdcb81` 通过：`outcome.json` passed=true、state=stopped；`browser-result.json` 显示首批 20 条、累计加载唯一 46 条、过期边界刷新 `stale_boundary_refresh=true`、`rows_unchanged=true`、`refresh_first_page=true`、过期分页 404 片段；截图 `browser-complete.png`、`browser-stale.png` 已归档。

## 6. R4 A5 验收矩阵

对照 `docs/DATA-07-A5-concurrency-plan.md` 的 A5-01～A5-07 验收内容逐项核验：

| 编号 | 验收内容 | 状态 | 主要证据 | 结论摘要 |
| --- | --- | --- | --- | --- |
| A5-01 | 请求线程与数据库连接生命周期 | **已通过** | `A5-01/`（report.md、mysql-run-d926884dee4f、unit-tests.log、mysql-thread-probe.log） | 2 进程 × 4 线程共 8 个独立应用连接；8 个合成账号跨进程会话/权限隔离；峰值连接 9（含观察连接）；38 项定向通过 |
| A5-02 | 草稿和正式凭证并发控制 | **已通过** | `A5-02/`（mysql-run-e69b7db0e3a1/tests.log 等 3 轮 MySQL） | 真实 MySQL 78 项 OK（含 C01—C14 共 14 项专项）；同版本双写仅一胜、请求键幂等、无重复编号/半成品分录；双进程 HTTP 200/409 |
| A5-03 | 动态评分与教师操作 | **已通过** | `A5-03/`（mysql-run-dbf314d321fb、S01—S05）、`A5-03-REVERIFY/a507r3_84da8b66cda3` | Task→AccountingBook 锁顺序与双连接屏障通过；F01-01～12 全部通过；截止时间复核、事务回滚、连接恢复验证 |
| A5-04 | Kafka 消费与幂等 | **已通过** | `A5-04/`（sqlite 25/25、真实 MySQL 72/72）、`A5-06-REAL/a507r3_554c3105cb74` | 精确 offset、嵌套事务拒绝、回执指纹与隔离、旧/超前 revision；真实 broker 下 DB 已提交 offset 未提交重放幂等、回滚不确认 |
| A5-05 | 逐步加载与读写并发 | **已通过** | `A5-05/`（SQLite 234/234、MySQL 132/132、Node DOM 6/6）、`A5-05-BROWSER/a507r3_81895dbdcb81` | 默认 20 条、唯一排序、continuation 绑定查询/用户/区块、边界漂移 404、旧响应不覆盖；首批 9 SQL、后续 8 SQL；真实 Chrome 通过 |
| A5-06 | 故障恢复 | **已通过** | `A5-06/`（定向 57/57）、`A5-06-REAL/`（5 模式） | 消费者、Web、Nginx、MySQL、Kafka 真实隔离故障恢复全部通过；lag>0 终止重启、最终 lag=0、业务主键/版本/回执一致；后端故障不自动重启 |
| A5-07 | 容量与回归 | **已通过** | `A5-07-R3-08-04/a507r3_d63ccc7329f7`（9/9）、`A5-07-SOAK/a507r3_58d72caf7406`（600s）、`A5-FINAL/` | 20/50/100 各 3 轮 9/9 通过：26,119 请求、2,324 尝试、0 超时、0 非预期错误；各档 P95 均低于 1500/3000/5000 ms；100 人 600 s 持续压测通过；全量回归 1113 项通过 |

统计：**已通过 7 / 未通过 0 / 未验证（必需项）0 / 环境阻塞 0**。此前 E 盘空间阻塞已通过 D 盘迁移解决，不计为未通过。

补充说明：

- 全量 SQLite 回归中 19 项跳过均为明确要求 InnoDB 行锁语义的 MySQL 专项（`teaching.test_a5_scoring_concurrency` 5 项、`teaching.test_a5_voucher_concurrency` 14 项），已在 A5-02/A5-03 的真实 MySQL 证据中覆盖，不计入 SQLite 通过数。
- 原任务书中“通过后另行比较 1/2/4 进程；必要时探索超过 100 的容量拐点”属于后续可选探索，未执行，不阻塞 A5 验收；校园网真实链路、生产部署及 A2 正式环境恢复不在 A5 范围内，仍待单独验收。

## 7. R5 全量回归与完整性核验

### 7.1 测试

| 项目 | 结果 | 日志 |
| --- | --- | --- |
| 全量 Django 回归（离线守卫、文件型 SQLite、固定 fixture 仓库） | **1113 项，148.852 s，OK（skipped=19），退出码 0** | `A5-FINAL/logs/full-suite.log`、`full-suite.meta.json` |
| 全量首次轮（环境路径问题） | 1105 项中 1 项 `setUpClass` 被离线守卫拦截：目录联接后工作路径解析为 `D:\...`，与守卫登记的 `E:\...` 不一致；非业务失败，保留原始日志 | `A5-FINAL/logs/full-suite-attempt1-guard-path.log` |
| A5 定向测试（tools + A5 相关 Django 模块） | **119 项，4.167 s，OK（skipped=19），退出码 0** | `A5-FINAL/logs/targeted-a5.log` |
| `manage.py check` | System check identified no issues (0 silenced) | `A5-FINAL/logs/django-check.log` |
| `makemigrations --check --dry-run` | No changes detected | `A5-FINAL/logs/migration-check.log` |

### 7.2 数据与环境完整性

- 业务 SQLite 哈希测试前后一致：
  - `db.sqlite3`: `5ed5ddcb6d7a3fab1c2c6c43e202e518bf218f8f6cc13a78f35b94a2e8d97ac3`
  - `.demo-state/usage.sqlite3`: `688c4060f198c13ae0e465995e644e0006b77606b134b4690755f027004bcaad`
  - `.demo-state/usage.before-overwrite-20261218.sqlite3`: `dae5338bf9ed3cd615aa4850d2c2cce19745f56cb974dbff6fe18e521ff29f10`
- Git 工作树状态测试前后一致（`logs/git-status-before.txt` 与 `git-status-after.txt` 无差异，文档更新前）。
- 隔离端口 29000—29099 监听为 0；正式 MySQL 3306 仍为原 PID 6552，未执行任何操作；正式 Kafka 9092/19092/19093 与校园端口 13326 无监听。
- 全部 A5 证据校验清单逐项核验 **0 不一致**：A5-01 29、A5-02 16、A5-03 20、A5-04 17、A5-05 28、A5-06 18、A5-07 34、A5-07-R2 6、A5-07-R3 7、A5-07-R3-04 6、A5-07-R3-05 4、A5-07-R3-06 3、A5-07-R3-07 5、A5-07-R3-08 4、A5-07-R3-08-04 5（嵌套 3 份：118/3/3）、A5-03-REVERIFY 12、A5-05-BROWSER 21、A5-06-REAL 140、A5-07-SOAK 26；明细见 `A5-FINAL/logs/evidence-verification.log`。

## 8. 证据索引（`DATA-evidence/DATA-07/A5/`）

| 目录 | 内容 |
| --- | --- |
| `A5-01/`～`A5-07/`、`A5-07-R2/`～`A5-07-R3-08/` | 各阶段报告、源码指纹、校验清单与原始日志 |
| `A5-03-REVERIFY/` | F01 历史脚本复验：`a507r3_84da8b66cda3` 通过、`a507r3_1a8d2c3ea198` 失败保留、`f01-adapted.py` |
| `A5-05-BROWSER/` | 真实 Chrome 分页：`a507r3_81895dbdcb81` 通过（含截图）、`a507r3_df84967cf436` 环境阻塞保留 |
| `A5-06-REAL/` | 真实故障恢复 5 模式通过 + 1 次修复前失败记录 |
| `A5-07-R3-08-04/` | 九轮真实压测 `a507r3_d63ccc7329f7` 9/9、`real-integration-report.md`、2 次早期启动失败记录 |
| `A5-07-SOAK/` | 600 s 持续压测 `a507r3_58d72caf7406` 原始客户端、MySQL、Kafka、监控与审计数据 |
| `A5-FINAL/` | 本轮全量/定向回归日志、环境检查、SQLite/Git 快照、证据校验日志与校验清单 |

## 9. 最终 Git 状态与人工验收建议

- 分支 `release/v0.3.0-final`，HEAD `7bd2efff6d8ab7cab7cadd5feaf9f5e8db5f7297`；未提交、未推送、未合并、未执行破坏性 Git 操作。
- 工作树在文档更新后为 224 项（82 修改 + 142 未跟踪，新增本报告）；原 Codex 修改与既有未提交内容完整保留。
- 建议人工验收时：
  1. 复核本报告与 `A5-FINAL/logs/` 原始日志，确认 A5 七项矩阵及证据清单。
  2. 确认 A5 CLOSE 与 DATA-07 CLOSE 的裁决（本轮不自动 CLOSE）。
  3. 确认 D 盘目录联接作为后续工作区布局；验收后清理 `E:\software\kuaiji\.v030-delivery-old-on-e` 与 `.DATA-evidence-old-on-e` 回退副本。
  4. 后续如需生产部署，另行完成 A2 正式环境恢复、真实校园网链路、1/2/4 进程对比与超过 100 并发容量拐点探索。
