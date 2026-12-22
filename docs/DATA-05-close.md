# DATA-05 全量回归验收与阶段关闭

2026-12-19，人工评审通过 DATA-05-R1 接续验收报告后批准关闭 DATA-05。本阶段为测试接续、缺陷排查与独立验收，不是新功能开发。本轮未修改业务代码，未提交、未推送、未合并，未启动 DATA-06。

## 基线

| 项 | 值 |
| --- | --- |
| 工作目录 | `E:/software/kuaiji/v030-delivery` |
| 分支 | `release/v0.3.0-final` |
| 验收基线 | `7bd2efff6d8ab7cab7cadd5feaf9f5e8db5f7297` |
| 源码一致性 | 357 个源码及资源文件与验收快照逐文件 SHA-256 一致（357/357） |
| 测试用例 | 1,025 个唯一用例，发现顺序与 `coverage.csv` 一致 |
| 测试环境 | Python 3.10.6、Django 5.2.20、文件型 SQLite 离线运行、只读 fixture 仓库 |

## 正式登记

| 项目 | 结果 |
| --- | --- |
| 默认顺序全量回归 | **1025/1025 通过**，`Ran 1025 tests in 142.164s`，`OK`，退出码 0 |
| 随机顺序全量回归 | **1025/1025 通过**，`Ran 1025 tests in 129.898s`，`OK`，退出码 0（seed `20261219`，顺序已打乱） |
| 跨模块组合测试 | **65/65 通过**，`Ran 65 tests in 21.545s`，`OK`，退出码 0 |
| 业务缺陷 P0—P3 | **0**（P0=0、P1=0、P2=0、P3=0） |
| 环境类问题 | **2 项，均已解决**：全量运行第 419 项被第三方遥测审批拦截（E-01）；Codex 离线运行的 6 errors + 7 skipped 由守卫误伤、缺 fixture 仓库及内存 SQLite 导致（E-02） |
| 业务代码改动 | 无 |
| 工作树与数据库 | 原有 74 个未提交修改及 77 个未跟踪文件完整保留；业务 SQLite 哈希前后一致；Kafka 恢复副本与 MySQL 数据目录未触碰 |

历史 Codex 记录（418 项）与历史定向记录（259 项）仅作对照，未计入本轮实际测试数量；本轮 1,025 项均重新真实执行。

## 证据

- 关闭报告与独立复核：[DATA-05-CLOSE 报告](../../DATA-evidence/DATA-05-CLOSE/report.md)（`E:/software/kuaiji/DATA-evidence/DATA-05-CLOSE/`）
- 接续验收证据：[DATA-05-R1 报告](../../DATA-evidence/DATA-05-R1/report.md)（`E:/software/kuaiji/DATA-evidence/DATA-05-R1/`）
- 原始日志：`logs/full-suite.log`、`logs/batch-c-shuffle.log`、`logs/batch-c-guard.log` 及对应 `.meta.json`
- 逐用例状态：`logs/coverage.csv`（1,025 行，最终状态均为 `R1_full_ok`）；模块统计：`logs/modules.csv`（58 个模块，合计 1,025，未验证 0）
- 证据清单：`logs/checksums.sha256`（139 项内容全部一致；该文件为 CRLF 换行，GNU `sha256sum -c` 需先规范为 LF）
- 保护记录：`logs/git-status-before.txt`、`logs/git-status-after.txt`、`logs/sqlite-hash-before.txt`、`logs/uncommitted-diff-before.patch`
- 证据勘误：`logs/final-coverage-run.txt` 的 `R1_shuffle_ok`／`R1_batch_ok` 为生成脚本列名不匹配的陈旧汇总字段（显示 0）；以原始日志与 `coverage.csv` 为准，乱序全量 1,025 项、跨模块批次 65 项均通过。`logs/modules.csv` 为 58 个模块（合计 1,025，未验证 0），R1 报告正文“59 个模块”系含表头计数。原证据未改动。

## 遗留限制

1. 本轮全量测试基于文件型 SQLite 离线环境。
2. Kafka 与 MySQL 8.0.23 真实联调未在本轮复跑。
3. 历史 R3-A 证据（`DATA-05-R3-A/logs/live1.log`、`live2.log`）不得描述为本轮新增证据，仅覆盖该轮联调链路（自主实训自动保存与评分、A01、B01、动态提交评分），未复跑全项目回归。
4. 原有 74 个未提交修改及 77 个未跟踪文件继续保留，未代为提交。
5. 阶段验收通过不等同于生产环境部署验收通过。
