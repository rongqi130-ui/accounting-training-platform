# 文档索引

本目录保存项目的交付、设计、验收与证据文档，共 100 余项条目、500 余个文件（含截图与校验清单）。文档按「使用 → 管理 → 阶段验收 → 模块设计 → 运行验收 → UI 证据」分层组织；括号内为文档形成或归档日期。

> 说明：证据目录中的校验清单（`*.sha256`、`*.json`）记录了当时文件的哈希与路径，因此文档路径保持原样，未做目录搬迁。

## 1. 使用与交付文档

| 文档 | 日期 | 内容 |
| --- | --- | --- |
| [release-v0.3.0-final.md](release-v0.3.0-final.md) | 2026-12-15（2026-12-22 补候选说明） | V0.3.0 最终版本说明：交付范围、验收结论、运行与部署入口 |
| [release-final-acceptance.md](release-final-acceptance.md) | 2026-12-15 | RELEASE-FINAL-INT 最终验收报告 |
| [release-demo/README.md](release-demo/README.md) · [release-demo/acceptance.md](release-demo/acceptance.md) | 2026-12-15 | 教学演示资源与体验指南（七套案例、账号场景、验收） |
| [release-deployment.md](release-deployment.md) | 2026-12-14 | 生产部署准备 |
| [release-upgrade-restore.md](release-upgrade-restore.md) | 2026-12-14 | 数据库升级、备份与恢复 |
| [release-known-limitations.md](release-known-limitations.md) | 2026-12-14 | 首版已知限制与后续扩展 |
| [a01-guide.md](a01-guide.md) · [b01-guide.md](b01-guide.md) | 2026-12-05 | A01／B01 操作与验收手册 |
| [requirements.md](requirements.md) · [workflows.md](workflows.md) | 2026-12-05 | 软件需求与教学业务流程 |
| [../DEPLOY-LINUX.md](../DEPLOY-LINUX.md) | 2026-12-22 | Linux 服务器部署说明（含当前生产基线、8444 归属与回滚要点） |
| [../deploy/linux/prod/README.md](../deploy/linux/prod/README.md) | 2026-12-22（2026-12-23 补后端选项与探针） | 双 Waitress + Nginx 部署前置条件、部署与回滚顺序 |
| [DEPLOY-K8S-D1-design.md](DEPLOY-K8S-D1-design.md) | 2026-12-23 | Nginx 反代双 Waitress 与 Kubernetes 化设计 D1：现状、阶段一主机方案、阶段二 k3s 清单、A1—A3 应用适配、决策点 |

## 2. 开发管理文档

| 文档 | 日期 | 内容 |
| --- | --- | --- |
| [development-plan.md](development-plan.md) | 2026-12-05 起，持续更新至 2026-12-22 | 开发计划与版本迭代、技术架构、G0—G4 状态 |
| [development-log.md](development-log.md) | 2026-12-05 至 2026-12-23 | 开发日志（逐日记录，按日期排列） |
| [S0-close.md](S0-close.md) | 2026-12-21 | S0 Wiki 同步及文档修正关闭记录 |
| [DATA-02-MySQL.md](DATA-02-MySQL.md) · [DATA-03-Kafka.md](DATA-03-Kafka.md) | 归档 2026-12-22 | 本机 MySQL 迁移启动、自主实训草稿队列（Kafka）说明 |
| [../CHANGELOG.md](../CHANGELOG.md) | 按版本与日期 | 版本变更记录 |

## 3. V0.3.0 阶段验收记录

| 文档 | 日期 | 内容 |
| --- | --- | --- |
| [v0.1-acceptance.md](v0.1-acceptance.md) | 2026-12-05 | 首版联调与课堂试用清单 |
| [v0.3.0-phase1-acceptance.md](v0.3.0-phase1-acceptance.md) | 2026-12-06 | 第一阶段：教学资源中心验收 |
| [v0.3.0-phase2-acceptance.md](v0.3.0-phase2-acceptance.md) | 2026-12-06 | 第二阶段：动态案例编辑器验收 |
| [v0.3.0-phase3a-acceptance.md](v0.3.0-phase3a-acceptance.md) · [r1](v0.3.0-phase3a-r1-repair.md) · [r2](v0.3.0-phase3a-r2-repair.md) | 2026-12-06 | 第三阶段 A：评分引擎与两次专项修复 |
| [v0.3.0-phase3b-1a-acceptance.md](v0.3.0-phase3b-1a-acceptance.md) · [r1-repair](v0.3.0-phase3b-1a-r1-repair.md) | 2026-12-06 / 12-07 | 3B-1A 动态账套初始化与科目层级、附件修复 |
| [v0.3.0-phase3b-1b-acceptance.md](v0.3.0-phase3b-1b-acceptance.md) · [r1-repair](v0.3.0-phase3b-1b-r1-repair.md) | 2026-12-07 / 12-08 | 3B-1B 动态凭证录入与读取一致性修复 |
| [v0.3.0-phase3b-1c-acceptance.md](v0.3.0-phase3b-1c-acceptance.md) · [r1-repair](v0.3.0-phase3b-1c-r1-repair.md) | 2026-12-08 | 3B-1C 草稿及数据保护、草稿生命周期安全修复 |
| [v0.3.0-ui-round1-integration.md](v0.3.0-ui-round1-integration.md) · [round2](v0.3.0-ui-round2-integration.md) · [round3](v0.3.0-round3-integration.md) | 2026-12-06 / 12-07 / 12-08 | 第一至第三次双线整合记录 |
| [ui-design/design-system.md](ui-design/design-system.md) | 2026-12-06 | 全局 UI 设计规范（V0.3.0 UI 线视觉基准） |
| [reports/](reports/) | 2026-12-13 — 12-14 | 3B-3 财务报表前后端联调验收：3B-3A／3B／3C-01—03／FINAL／INT（10 份） |

## 4. 业务模块设计、实施与验收（3B 系列）

| 模块 | 文档 | 日期 |
| --- | --- | --- |
| 3B-2A 动态明细账 | [设计](3B-2A-D1-final-design.md) · [设计修订](3B-2A-D1-revision-log.md) · [设计 R2](3B-2A-D1-R2-design.md) · [I1](3B-2A-I1-development-report.md)／[I2](3B-2A-I2-development-report.md)／[I3](3B-2A-I3-development-report.md) · [P0 报告](3B-2A-P0-development-report.md) · [独立验收](3B-2A-independent-acceptance.md) · [发布](3B-2A-release.md) · [P0 发布](3B-2A-P0-release.md) | 2026-12-09 — 12-10 |
| 3B-2B 动态总账及试算平衡 | [设计](3B-2B-D1-final-design.md) · [实施说明](3B-2B-D1-implementation-notes.md) · [修订](3B-2B-D1-revision-log.md) · [I1](3B-2B-I1-development-report.md)／[I2](3B-2B-I2-development-report.md)／[I3](3B-2B-I3-development-report.md) · [独立验收](3B-2B-independent-acceptance.md) · [发布](3B-2B-release.md) · [勘误](3B-2B-acceptance-errata.md) | 2026-12-10 |
| 3B-2H 动态账簿 HTTP | [设计说明](3B-2H-D1-implementation-notes.md) · [I1-R1](3B-2H-I1-R1-errata.md)／[I1-R2](3B-2H-I1-R2-errata.md)／[I2](3B-2H-I2-implementation-notes.md) · [A-R1](3B-2H-A-R1-errata.md) · [发布说明](3B-2H-release-notes.md) | 2026-12-11 |
| 3B-2W 动态账套与凭证后端 | [实施契约](3B-2W-implementation-contract.md) · [W1-R1 勘误](3B-2W-W1-R1-errata.md) · [W2](3B-2W-W2-implementation.md) · [W3](3B-2W-W3-implementation.md)／[勘误](3B-2W-W3-acceptance-errata.md) · [W-R 发布说明](3B-2W-W-R-release-notes.md) · [3B-2W-W-R/](3B-2W-W-R/)（契约 R1、最终契约、矩阵 JSON） | 2026-12-11 — 12-12 |
| 第四、五次双线整合 | [integration/round4/](integration/round4/)（基线审计、UI-05 发布、合并、自动化与 Chrome 验收、stash 保护） · [integration/round5/](integration/round5/)（整合基线、验收、发布） · [INT-close.md](integration/INT-close.md) | 2026-12-09 — 12-13 |

各模块目录内的 `*-evidence-manifest.sha256` 为对应阶段的证据校验清单，随文档一并保留。

## 5. 数据、运行环境与交付验收

| 文档 | 日期 | 内容 |
| --- | --- | --- |
| [DATA-05-close.md](DATA-05-close.md) | 2026-12-19 | 全量回归验收关闭（1025/1025 默认与随机顺序、65/65 跨模块） |
| [DATA-06-close.md](DATA-06-close.md) | 2026-12-20 | 真实运行环境综合验收关闭（A0—A7） |
| [DATA-07-A5-acceptance.md](DATA-07-A5-acceptance.md) · [close](DATA-07-A5-close.md) · [并发方案](DATA-07-A5-concurrency-plan.md) · [分页契约](DATA-07-A5-paging-contract.md) · [恢复契约](DATA-07-A5-recovery-contract.md) | 2026-12-21 | 并发正确性与容量验收（故障恢复、20/50/100 并发、100 人持续压测） |
| [DATA-07-A6-close.md](DATA-07-A6-close.md) | 2026-12-21 | 备份与恢复演练关闭（MySQL 38 表 467 行、Kafka 278 文件与位点） |
| [DATA-07-A2-close.md](DATA-07-A2-close.md) | 2026-12-21 | 正式环境恢复验证关闭（默认库迁移 0016／0017） |
| [DATA-07-S3-close.md](DATA-07-S3-close.md) · [S4-review.md](DATA-07-S4-review.md) · [DATA-07-close.md](DATA-07-close.md) | 2026-12-22 | 真实校园网及 Linux 部署关闭、S4 整体审查、DATA-07 整体关闭 |
| [DATA-07-campus.md](DATA-07-campus.md) · [DATA-07-services.md](DATA-07-services.md) | 2026-12-22 | 校园网形态与四服务（Web／MySQL／Kafka／消费者）说明 |
| [V0.3.0-FINAL-delivery-readiness.md](V0.3.0-FINAL-delivery-readiness.md) · [V0.3.0-FINAL-campus-acceptance-checklist.md](V0.3.0-FINAL-campus-acceptance-checklist.md) | 2026-12-21 | 最终交付准备状态与校园网现场验收清单 |
| [DATA-08-final-delivery-preparation.md](DATA-08-final-delivery-preparation.md) · [DATA-08-final-delivery-report.md](DATA-08-final-delivery-report.md) | 2026-12-22 | DATA-08 最终交付准备与接管核验报告 |
| [DATA-08-R1-acceptance-report.md](DATA-08-R1-acceptance-report.md) · [DATA-08-R1-backup-plan.md](DATA-08-R1-backup-plan.md) | 2026-12-22 | R1 验收与部署前新一致性备份计划 |
| [DATA-08-R2-NGINX-acceptance-report.md](DATA-08-R2-NGINX-acceptance-report.md) | 2026-12-22 | R2 并发数据一致性补充验收（N0—N7，12/12 场景） |
| [DATA-08-R2-NGINX-PROD-deployment-prep-report.md](DATA-08-R2-NGINX-PROD-deployment-prep-report.md) · [DATA-08-R2-NGINX-PROD-backup-rollback-checklist.md](DATA-08-R2-NGINX-PROD-backup-rollback-checklist.md) | 2026-12-22 | R2-NGINX-PROD 部署准备（P0—P4）与备份回滚清单 |

## 6. UI 专项与证据目录

| 目录／文件 | 文件数 | 日期 | 内容 |
| --- | ---: | --- | --- |
| [ui-01/](ui-01/) · [ui-01-r1/](ui-01-r1/) | 12 · 20 | 2026-12-14 | UI-01 全站视觉基线与 R1 验收截图、几何数据 |
| [ui-03/](ui-03/) | 21 | 2026-12-06 | UI-03 自主实训中心视觉改造验收证据 |
| [ui-04/](ui-04/) · [ui-04-r1/](ui-04-r1/) | 56 · 53 | 2026-12-08 | UI-04 历史成绩与错题记录改造及 R1 修复证据 |
| [ui-05/](ui-05/) · [ui-05-r1/](ui-05-r1/) | 50 · 113 | 2026-12-08 — 12-09 | UI-05 A01 凭证工作台改造及 R1 修复证据（含截图与报告） |
| [ui-06/](ui-06/) | 10 | 2026-12-13 | UI-06 动态教师会计工作台关闭与限制说明 |
| [v0.3.0-round3-chrome/](v0.3.0-round3-chrome/) · [v0.3.0-round3-evidence/](v0.3.0-round3-evidence/) | 63 · 8 | 2026-12-08 | 第三次双线整合 Chrome 验收截图与证据清单 |
| [ui-round3-inventory.json](ui-round3-inventory.json) · [ui-round3-inventory.py](ui-round3-inventory.py) | 2 | 2026-12-08 | UI 第三轮页面盘点数据与生成脚本 |
| [../.evidence/](../.evidence/) | 16 | 2026-12 各阶段 | 结构化证据清单与校验文件 |

---

- 项目总览与快速开始：[../README.md](../README.md)
- 按日期时间线：[../HISTORY.md](../HISTORY.md)
- Wiki 快照：[../wiki/README.md](../wiki/README.md)
