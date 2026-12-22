# DATA-07-A5 并发正确性与容量验收与阶段关闭

2026-12-21，人工评审通过 [DATA-07-A5 接续验收报告](DATA-07-A5-acceptance.md) 后批准关闭 A5。本阶段为并发正确性、故障恢复与容量验收，不是新功能开发。本轮未修改业务规则、模型、迁移或正式配置，未提交、未推送、未合并，未进入 DATA-08。**DATA-07 阶段不连带关闭**，剩余项见文末。

## 基线

| 项 | 值 |
| --- | --- |
| 工作目录 | `E:/software/kuaiji/v030-delivery`（目录联接解析至 `D:\kuaiji\v030-delivery`） |
| 分支 | `release/v0.3.0-final` |
| 验收基线 | `7bd2efff6d8ab7cab7cadd5feaf9f5e8db5f7297`（关闭前后未变化） |
| 工作树 | 224 项（82 修改 + 142 未跟踪），原 Codex 遗留内容完整保留 |
| 原始任务书 | [DATA-07-A5-concurrency-plan.md](DATA-07-A5-concurrency-plan.md)，配合 [recovery-contract](DATA-07-A5-recovery-contract.md)、[paging-contract](DATA-07-A5-paging-contract.md) |
| 测试环境 | Python 3.10.6、Django、文件型 SQLite 离线守卫运行、只读 fixture 仓库；真实 MySQL 8.0.23 与 Kafka 4.1.2 隔离实例 |
| 验收范围 | A5-01～A5-07 七项，已通过 7 / 未通过 0 / 必需项未验证 0 / 环境阻塞 0 |

## 正式登记

| 项目 | 结果 |
| --- | --- |
| A5-01 请求线程与数据库连接生命周期 | **通过**。2 进程 × 4 线程共 8 个独立应用连接，8 个合成账号跨进程会话与权限隔离，峰值连接 9，38 项定向通过 |
| A5-02 草稿和正式凭证并发控制 | **通过**。真实 MySQL 78 项 OK（含 C01—C14 共 14 项专项）；同版本双写仅一胜、请求键幂等、无重复编号与半成品分录；双进程 HTTP 200/409 |
| A5-03 动态评分与教师操作 | **通过**。Task→AccountingBook 锁顺序与双连接屏障；F01-01～F01-12 全部通过；截止时间复核、事务回滚与连接恢复验证 |
| A5-04 Kafka 消费与幂等 | **通过**。SQLite 25/25、真实 MySQL 72/72；精确 offset、嵌套事务拒绝、回执指纹隔离；真实 broker 下 DB 已提交而 offset 未提交时重放幂等、回滚不确认 |
| A5-05 逐步加载与读写并发 | **通过**。SQLite 234/234、MySQL 132/132、Node DOM 6/6；默认 20 条、continuation 绑定查询/用户/区块、边界漂移 404、旧响应不覆盖；真实 Chrome 通过 |
| A5-06 故障恢复 | **通过**。定向 57/57；consumer、web1、nginx、mysql、kafka 五种真实隔离故障恢复全部通过，最终 lag=0，后端故障不自动重启 |
| A5-07 容量与回归 | **通过**。20/50/100 各三轮 9/9（26,119 请求、2,324 尝试、0 超时、0 非预期错误，各档 P95 均低于 1500/3000/5000 ms）；100 人 600 s 持续压测通过；全量回归运行 1113 项、通过 1094、跳过 19、失败 0、错误 0 |
| 全量 Django 回归 | **运行 1113 项、通过 1094、跳过 19、失败 0、错误 0、退出码 0**（148.852 s，`OK (skipped=19)`） |
| A5 定向回归 | **运行 119 项、通过 100、跳过 19、失败 0、错误 0、退出码 0**（4.167 s，`OK (skipped=19)`） |
| `manage.py check` | System check identified no issues (0 silenced) |
| `makemigrations --check --dry-run` | No changes detected |
| 业务代码改动 | 无。仅两处验收工具最小修复与 1 项新增离线回归测试 |
| 业务数据 | `db.sqlite3`、`.demo-state/usage*.sqlite3` 三个哈希关闭前后一致；正式 MySQL 3306（PID 6552）未操作；正式 Kafka 与校园端口 13326 无监听 |

统计口径：运行数 = Django 报告的 `Ran N tests`；通过数 = 运行数 − 跳过数；跳过数取 `OK (skipped=N)` 中的 N。19 项跳过均为明确要求 InnoDB 行锁语义的 MySQL 专项（`teaching.test_a5_scoring_concurrency` 5 项、`teaching.test_a5_voucher_concurrency` 14 项），已由 A5-02、A5-03 的真实 MySQL 证据覆盖，**不重复计入 SQLite 通过数**。原始日志 `Ran 1113 tests` 与 `OK (skipped=19)` 未改动，本轮仅修正文档统计表述。

## 关闭前独立复核

人工批准前对证据做了一次不依赖既有校验日志的重算，结果与验收报告一致：

| 复核项 | 结果 |
| --- | --- |
| 证据 SHA-256 重算 | **545/545 一致，0 不匹配，0 缺失**（23 份 `checksums.sha256`，含 `A5-07-R3-08-04` 嵌套的 118/3/3 三份） |
| 运行结果清点 | `outcome.json` 共 14 份：通过 9、失败保留 5，与报告逐项对应 |
| 全量回归日志 | `Ran 1113 tests in 148.852s`、`OK (skipped=19)`、`exit 0` |
| 九轮矩阵核算 | 请求数与完成尝试逐轮相加为 26,119 与 2,324，与报告一致；100 人三轮 9,892 请求、899 次尝试 |
| 持续压测 | `a507r3_58d72caf7406` 48,264 请求、P95 2365.977 ms、`passed=true` |
| 真实 Chrome 分页 | `a507r3_81895dbdcb81` `pass=true`，首批 20 条、累计唯一 46 条、过期边界刷新、过期分页 404 |
| 数据与工作树快照 | `sqlite-hash-before/after` 完全一致；`git-status-before/after` 仅差新增验收报告一项，与报告「文档更新前」表述相符 |

复核比原验收多覆盖一项：原 `evidence-verification.log` 逐项校验 19 份清单，未回算 `A5-FINAL` 自身的 20 项；本次一并重算，同样 0 不一致。

## 证据勘误与说明

1. `A5-07-SOAK/a507r3_58d72caf7406/sustained-result.json` 中 `wave_gate.pass` 为 `false`，issue 为 `incomplete 20/50/100 x 3 matrix: 1/9`。该运行按设计只执行 100 人 600 s 持续压测一轮，顶层 `pass` 为 `true`；20/50/100 × 3 九轮矩阵由独立运行 `A5-07-R3-08-04/a507r3_d63ccc7329f7` 完成并 9/9 通过。两处引用同一编号 A5-07 时须并读，单独打开持续压测目录不得读作矩阵未完成。原证据未改动。
2. 失败保留运行共 5 次，全部原样归档，不覆盖、不删除：`A5-03-REVERIFY/a507r3_1a8d2c3ea198`（F01-10 脚本只匹配 `"1205"`）、`A5-05-BROWSER/a507r3_df84967cf436`（E 盘空间不足，`boot_failed`）、`A5-06-REAL/a507r3_3adbfabc1848`（`No database selected`）、`A5-07-R3-08-04/a507r3_bc817ffa7dcb` 与 `a507r3_f60a7d798c95`（Nginx 临时目录，`cleanup_required`）。
3. 原 R1 的 100 人压测曾出现 74 次确认超时，在新的真实多进程环境执行九轮后未复现。该结论覆盖本次硬件、配置、业务组合与 30 秒稳态负载窗口。
4. 全量回归首次轮 `full-suite-attempt1-guard-path.log` 中 1 项 `setUpClass` 被离线守卫拦截，原因是目录联接后工作路径解析为 `D:\...` 与守卫登记的 `E:\...` 不一致，属环境路径问题，非业务失败，原始日志保留。

## 证据

- 验收报告：[DATA-07-A5-acceptance.md](DATA-07-A5-acceptance.md)
- 关闭前复核汇总：`../../DATA-evidence/DATA-07/A5/A5-FINAL/report.md`
- 证据根目录：`../../DATA-evidence/DATA-07/A5/`
- 原始日志：`A5-FINAL/logs/` 下 `full-suite.log`、`targeted-a5.log`、`django-check.log`、`migration-check.log`、`environment-check.log`、`evidence-verification.log` 及对应 `.meta.json`
- 保护记录：`A5-FINAL/logs/git-status-before.txt`、`git-status-after.txt`、`sqlite-hash-before.txt`、`sqlite-hash-after.txt`
- 验收工具改动（未跟踪，未提交）：`tools/a5_real_recovery.py`、`tools/a5_f01_reverify.py`、`tools/test_a5_real_recovery.py`

## 遗留限制

1. 本轮未提交、未推送、未合并，HEAD 保持 `7bd2eff`。原有 82 项修改与 142 项未跟踪文件继续保留，未代为提交。
2. 原任务书列为可选、本轮未执行且不阻塞 A5 的项目：1/2/4 进程对比、超过 100 并发的容量拐点探索。
3. 不在 A5 范围、仍待单独验收：A2 正式环境恢复验证、真实校园网链路、生产部署验收、A6 备份与恢复演练。
4. 阶段验收通过不等同于生产环境部署验收通过。
5. `E:\software\kuaiji\.v030-delivery-old-on-e` 与 `.DATA-evidence-old-on-e` 两个回退副本经人工决定继续保留，D 盘目录联接为后续工作区布局。