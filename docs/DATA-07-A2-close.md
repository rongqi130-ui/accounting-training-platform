# DATA-07-A2 正式环境恢复验证 · 正式关闭记录

2026-12-21，用户通过《V0.3.0-FINAL 执行顺序调整》指令批准并指示正式关闭 DATA-07-A2。**DATA-07-A2 正式关闭（CLOSED）**。

## 1. 关闭依据与基线

- 关闭依据：DATA-07-R1 接续验收报告（`DATA-evidence/DATA-07/R1-TAKEOVER/08-final-acceptance-report.md`）结论「验收通过，等待人工批准 CLOSE」，以及用户 2026-12-21 晚间的正式关闭指令。
- 工作目录：`E:/software/kuaiji/v030-delivery`（实际 `D:/kuaiji/v030-delivery`）。
- 分支/HEAD：`release/v0.3.0-final` / `7bd2efff6d8ab7cab7cadd5feaf9f5e8db5f7297`，未变化。
- 暂存区 0 项，无 remote，未提交、未推送、未合并；工作树 229 项完整保留。
- 本轮关闭仅新增/更新文档与关闭证据，未修改业务代码、模型、迁移、正式配置、正式数据库或 Kafka 数据。

## 2. 正式登记

| 验收项 | 结论 |
| --- | --- |
| A2-01 基线与冷备 | 通过；A2 原始证据 195/195、A6-CLOSE 856/858 直接一致 + 2 份文档取代已登记 |
| A2-02 正式迁移预检 | 通过；默认库新增迁移仅 `teaching.0016_statistics_indexes`、`teaching.0017_command_receipt_fingerprint`，行变化仅三张元数据表 |
| A2-03 正式统一入口启停 | 通过；正常入口启动、状态、HTTP 登录页、正常停止零积压、六子进程退出码 0 |
| A2-04 正式应用故障恢复 | 通过；Web 故障自动重启一次，MySQL/Kafka PID 保持 |
| A2-05 正式冷备副本积压 | 通过；8 草稿 + 1 B01 指令形成 9 条真实积压，消费者故障期间数据库原状态、ticket `queued/202`，恢复后排空 |
| A2-06 副本后端故障恢复 | 通过；Kafka 退出码 92、MySQL 退出码 93 后监督器报 failed 不自动重建；R3 补充未提交事务回滚验证通过 |
| A2-07 业务及正式数据一致性 | 通过；A01 100 分、B01 分岗付款 1200.00/银行余额 3800.00、历史指令幂等重放；停服冷复制回读通过；正式库逻辑摘要 `2af3b9dd…`、历史库 `ff856c48…` 不变 |
| A2-08 保护与回归 | 通过；定向回归 32/32、Django check 0 issues、迁移无变更；原始冷备、系统 MySQL 3306、工作树与证据完整 |

独立验收补充结果：

- 任务书 15 项已有成果全部通过原始证据确认并继承，未重跑。
- Codex 中断遗留的 `A2-A/final_readback.py` 由 R1 执行通过：正式库与克隆停服冷复制回读一致，克隆 14 条记录、5 条回执匹配。
- R2 Kafka 意外退出与 R3 MySQL 意外退出补充验证均在隔离克隆通过，无消息丢失、无重复业务写入、无部分提交或数据损坏。
- 无新增业务缺陷；验收工具兼容性问题已记录并保留首次失败证据。
- R5 最终完整性核验 16/16 PASS（`DATA-evidence/DATA-07/R1-TAKEOVER/r5-integrity/R5-verification.json`）。

## 3. 关闭前核验

`A2-CLOSE/scripts/verify_close.py` 于关闭前执行通过，结果见 `A2-CLOSE/close-verification.json`：

- R1-TAKEOVER 证据清单 241/241 一致；
- A2 原始证据 195/195 一致；
- A6-CLOSE 858 项中 856 项直接一致，2 项（`docs/development-log.md`、`docs/development-plan.md`）为后续轮次文档更新导致的预期取代，非预期差异 0；
- 正式 MySQL 244 文件、正式 Kafka 318 文件与停服冷复制清单一致；
- 业务 SQLite 哈希、工作树 229 项、系统 MySQL 3306 PID 6316、无校园/隔离监听均符合基线。

## 4. 历史文档取代关系

本轮关闭新增 `docs/DATA-07-A2-close.md`，并更新 `docs/development-log.md`、`docs/development-plan.md`。A6-CLOSE 清单中该两份文档的历史哈希原值保留；A2-CLOSE 当前哈希记录于 `history-supersession.md`。原始 A2、A6、A6-A、A2-A 证据清单未改写。

## 5. 关闭后项目状态

| 阶段 | 开发内容 | 当前状态 |
| --- | --- | --- |
| S0 | Wiki 同步及文档修正 | **正式关闭（CLOSED）** |
| S1 | DATA-07-A6 备份与恢复演练 | **正式关闭（CLOSED）** |
| S2 | DATA-07-A2 正式环境恢复验证 | **正式关闭（CLOSED）** |
| S3 | 真实校园网及生产部署验收 | 待执行（延期至 2026-12-22） |
| S4 | DATA-07 整体关闭 | 待执行（依赖 S3） |

功能开发完成度：**60%（3/5）**；阶段关闭完成度：**60%（3/5）**。

DATA-07 整体保持开放，未执行 DATA-07 CLOSE；DATA-08 未正式启动/关闭，仅按用户指令提前执行不依赖校园网验收及 DATA-07 正式关闭的工作。等待 2026-12-22 校园网现场验收。

## 6. 证据

- [R1 接续验收最终报告](../../../DATA-evidence/DATA-07/R1-TAKEOVER/08-final-acceptance-report.md)
- [A2-CLOSE 关闭核验](../../../DATA-evidence/DATA-07/A2-CLOSE/close-verification.json)
- [A2-CLOSE 历史取代记录](../../../DATA-evidence/DATA-07/A2-CLOSE/history-supersession.md)
- [A2 开发报告](../../../DATA-evidence/DATA-07/A2/report.md)
- [A6-CLOSE 关闭报告](../../../DATA-evidence/DATA-07/A6-CLOSE/report.md)
