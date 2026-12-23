# 会计综合实训教学平台

## V0.3.0 最终交付版

交付分支为 `release/v0.3.0-final`，标签 `v0.3.0` 指向提交 `734891ee8831723bb64a5efb074e7d417018fde5`。当前默认分支 `master` 为 V0.2.2。

> **2026-12-23 现状更新**：`release/v0.3.0-final` 已推进到 `2210598`（Gogs 已同步，领先 `v0.3.0` 标签 7 个提交，含 G4 源码固化、R2 并发一致性修复、双 Waitress／Nginx 部署脚本与 G3 关闭记录），原 `v0.3.0` 标签与 `master` 未改动。该候选**尚未部署到生产**，生产仍为 2026-12-22 的 Linux 单 Waitress 8444 拓扑。详见下方「版本与基线」。

- [V0.3.0 Release（教师和学生手册 PDF、DOCX）](https://gogs.swut.cn/202401070931/accounting-training-platform/releases)
- [最终版本说明](https://gogs.swut.cn/202401070931/accounting-training-platform/src/734891ee8831723bb64a5efb074e7d417018fde5/docs/release-v0.3.0-final.md) · [最终验收报告](https://gogs.swut.cn/202401070931/accounting-training-platform/src/734891ee8831723bb64a5efb074e7d417018fde5/docs/release-final-acceptance.md)
- [生产部署文档](https://gogs.swut.cn/202401070931/accounting-training-platform/src/734891ee8831723bb64a5efb074e7d417018fde5/docs/release-deployment.md) · [数据库升级、备份与恢复](https://gogs.swut.cn/202401070931/accounting-training-platform/src/734891ee8831723bb64a5efb074e7d417018fde5/docs/release-upgrade-restore.md) · [首版已知限制](https://gogs.swut.cn/202401070931/accounting-training-platform/src/734891ee8831723bb64a5efb074e7d417018fde5/docs/release-known-limitations.md)

## 当前进度

> 本页于 2026-12-21 S0 文档同步时重写，取代此前停在 3B-2W-W-R／「UI-06 待启动」的进度表；2026-12-23 更新为源码推送与 DATA-08-GIT 候选状态。

### 版本与基线

| 项 | 当前值 |
| --- | --- |
| 正式稳定版本 | **V0.2.2**，`master` 为 `e4d12c8`。使用固定 A01、B01 与自主实训 |
| Gogs 已发布版本 | **V0.3.0 最终交付版**，注释标签 `v0.3.0` 指向 `734891e`，2026-12-17 完成发布核验（标签与 Release 均未变动） |
| 当前交付候选（源码） | **DATA-08-GIT 后续发布候选**：Gogs `release/v0.3.0-final` 已推送至 `2210598`（树 `7ff8d7ce…`，1019 文件），工作树干净、已配置 `origin`。相对 `v0.3.0` 标签领先 **7 个提交**（`5110c52`、`dd8e872`、`04d4729`、`1dab242`、`4c18b4f`、`f6bf66a`、`2210598`），其中 `f6bf66a` 为 G4 源码固化提交。**该候选尚未发布标签／Release，也尚未部署到生产** |
| 交付包 | Linux 交付包 `Linux-delivery-v0.3.0-20261222-R1/accounting-v030-linux.tar.gz`（410 项、4,627,704 字节，sha256 `7f6fc2e0e928e9ef59ffce67f2d2a77982ad89978d260bcd0063928a061a0998`），由 `2210598` 的 `git archive` 生成，SHA256SUMS 409/409、SOURCE-MANIFEST 408/408 核验通过；旧包 `Linux-delivery-v0.3.0-20261222/` 原样保留（DATA-08 证据链） |
| 当前技术架构 | Windows 验收栈 MySQL 8.0.23 + Kafka 4.1.2 + Nginx + Waitress 3.0.2；Linux 生产为 MySQL 8.0.46（13326）+ Kafka 4.1.2 + 单 Waitress 3.0.2 校园 HTTP（8444 由 `accounting-web.service` 持有，8443／8000 为遗留监听）；SQLite 仅用于离线测试、本地演示及旧 Ubuntu 部署。详见[开发计划](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/Development-Plan)的「技术架构」一节 |
| 待发布拓扑 | Nginx 8444 → 双 loopback Waitress 8001/8002（`deploy/linux/prod/` 预检／部署／回滚脚本），G3 已正式关闭，**P5 正式部署等待维护窗口批准**；K8s（k3s）仅完成 D1 设计，未实施 |

### 已关闭阶段

| 阶段 | 关闭日期 | 结论 |
| --- | --- | --- |
| UI-06 动态教师会计工作台 | 2026-12-13 | I1–I7 全部关闭，UI-06-FINAL 通过，验收候选 `e601897`，820/820 用例 |
| V0.3.0 集成阶段 | 2026-12-13 | 归档对象 `a3486e9`，22 张业务表 137 行保留，6 项迁移通过 |
| V0.3.0 FINAL–RELEASE | 2026-12-14 | 958 项套件、Chrome 教学闭环、隔离库升级恢复至 0010 通过 |
| DATA-05 全量回归验收 | 2026-12-19 | 默认／随机顺序各 1025/1025、跨模块 65/65，P0—P3 缺陷 0 |
| DATA-06 真实运行环境综合验收 | 2026-12-20 | A0–A7 完成，无 P0/P1 业务缺陷；凭据仅 `docs/DATA-06-close.md`，无独立 CLOSE 证据目录 |
| DATA-07-A5 并发正确性与容量验收 | 2026-12-21 | A5-01～A5-07 七项通过；全量运行 1113／通过 1094／跳过 19／失败 0／错误 0；证据 SHA-256 545/545 一致 |
| **S0 Wiki 同步及文档修正** | **2026-12-21** | 人工批准 S0 及 S0-R1 验收结果后关闭。DOC-01 架构描述、DOC-02 DATA-06 记录缺失、DOC-03 统计口径三项已处理；12 项独立验收 11 通过、1 部分通过（CRLF 假阳性，经 `core.whitespace=cr-at-eol` 对照证实非真实空白缺陷，人工已接受）。纯文档任务，未提交、未推送 |
| **S1 DATA-07-A6 备份与恢复演练** | **2026-12-21** | 开发自验及独立验收各 8/8 通过；38 张表、467 行，Kafka 冷备份 278 文件、恢复点 4 条消息及位点一致；原始证据 737/737、独立证据 58/58 一致；人工批准正式关闭（CLOSED） |
| **S2 DATA-07-A2 正式环境恢复验证** | **2026-12-21** | 开发自验 8/8；R1 接续独立验收通过、最终完整性 16/16；关闭核验 12/12，A2 195/195、R1 241/241 证据一致；人工批准正式关闭（CLOSED） |
| **S3 真实校园网及 Linux 生产部署验收** | **2026-12-22** | 用户批准正式关闭；Linux 17/17、Windows 40/40；6055 账号、168 教学班；四服务恢复通过，校园网访问通过。 |
| **S4 DATA-07 整体关闭** | **2026-12-22** | 用户批准整体审查，DATA-07 正式关闭，S0～S4 全部 CLOSED。 |
| **DATA-08-R2-NGINX 并发一致性补充验收** | **2026-12-22** | N0～N7 完成，真实 MySQL 8.0.23 + 双 Waitress + Nginx 1.26.2 隔离环境 12/12 场景通过（含死锁重试、锁等待 503 `voucher_busy`、重复投递、Nginx 崩溃不重放非幂等请求）；修复 3 项缺口（1213 整事务有限重试、1205 返回 503 + `Retry-After`、回执幂等） |
| **DATA-08-R2-NGINX-PROD 正式部署准备** | **2026-12-22** | P0～P4 完成：R2 证据 18 文件复核、P1 剩余风险 5/5、P2 双 Waitress/Nginx 预检部署回滚脚本、P3 单/双拓扑 10–200 并发对照、P4 备份回滚清单；P5 正式部署未执行 |
| **G3 候选验证与关闭** | **2026-12-22** | G0～G2 已批准；G3 经 132/132 证据、610 候选文件、398 项逐文件记录、5 项生产补丁复核正式 CLOSED。全量 Django 1125 项（1106 通过、19 MySQL 专项跳过、0 失败/错误）、真实 MySQL 定向 89/89、R2 12/12、P1 5/5、工具 57/57、P3 双拓扑冒烟 240/240 操作通过；现场只读复核生产 388/388 源码一致 |

### 待完成阶段

| 阶段 | 状态 |
| --- | --- |
| DATA-08-GIT 最终发布候选 | G4 源码固化提交 `f6bf66a` 已完成并推送 Gogs（`2210598`）；等待最终发布标签／Release 授权与维护窗口部署批准 |
| P5 Nginx 与双 Waitress 正式部署 | **未执行**，等待维护窗口批准（服务器 8444 实际 owner 需现场再确认，本轮只读复核为 `accounting-web.service`） |
| P6 校园网现场验收 / P7 版本归档与正式关闭 | 待 P5 完成；DATA-08 保持开放，CLOSE 未批准 |
| K8s 迁移（k3s） | 仅完成 D1 设计（`DEPLOY-K8S-design/DEPLOY-K8S-D1-design.md`），6 个决策点待确认，未进入实施 |

进度：功能开发完成度 **100%（5/5）**，DATA-07 阶段关闭完成度 **100%（5/5）**；DATA-08 保持开放，G3 已 CLOSED，候选源码已推送 Gogs 并产出 R1 交付包，等待发布与部署授权。

### 验收边界

1. **A5、A6、A2 已正式关闭，不重复开展验收。**
2. **S0 已正式关闭，不启动 S0-R2，不重复执行已有验收。**
3. **100 人并发属于已验证规模，不代表系统最大容量**；超过 100 的容量拐点探索与 1/2/4 进程对比均为可选任务。
4. DATA-06、DATA-07-A5、DATA-07-A6 的相关并发、容量和一致性备份结论来自隔离实例；DATA-07-A2 已完成本机正式默认校园服务启停、应用恢复与隔离冷备副本后端故障复核。
5. **S3 已获批准关闭**，Linux 用户级校园 HTTP 服务已部署并通过用户现场验证。Linux Nginx、HTTPS 和整机重启自动拉起未实测。
6. **DATA-07 已正式关闭**；**G3 已正式关闭**。DATA-08 保持开放，最终发布与部署待授权。
7. 远端 Gogs Wiki 与发布分支此前因网络受限无法核验的阻塞已于 2026-12-23 解除：`release/v0.3.0-final` 已快进推送并回读一致，本 Wiki 已基于远端 `a1c002a` 合并后推送。
8. 待发布候选（`2210598`）的 R2 并发修复与 Nginx／双 Waitress 拓扑**仅在隔离环境验证，未在生产部署**；生产仍为 2026-12-22 的单 Waitress 8444 拓扑，`v0.3.0` 标签仍指 `734891e`。

### 历史阶段索引

| 状态 | 内容 |
| --- | --- |
| 已验收开发成果 | V0.3.0 教学资源中心、案例编辑器、3A 评分、3B-1A/R1 动态账套、3B-1B/R1 动态凭证、3B-2A 动态明细账、3B-2B 动态总账及试算平衡、3B-2H 动态账簿 HTTP 接口、3B-2W-W-R 动态账套及凭证后端、3B-3 动态报表、3C 案例发布、3D–3E 学生实训与综合评分、Stitch 及 UI-01 至 UI-06 |
| 并行维护 | 科目层级编辑 [#36](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/36)、历史附件排查 [#37](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/37)、侧栏标记 [#39](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/39)、案例详情 [#40](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/40)、分页 [#41](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/41) 和逐案例成绩 [#42](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/42) 保持开放；UI-04 归入 [#26](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/26)，人工视觉由 [#27](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/27) 跟踪 |

业务开发在 8001，UI 开发在 8002。两条线的数据库、附件、上传临时目录及会话配置相互隔离。

- [产品功能架构](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/Architecture)
- [版本开发路线图](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/Development-Plan)
- [双线开发和 Git Worktree](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/Worktree-Workflow)
- [全局 UI 设计规范](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/UI-Design)
- [测试与验收规范](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/Test-Acceptance)
- [版本更新记录](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/Release-History)
- [已知问题与技术债务](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/Known-Issues)
- [本地开发与环境隔离](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/Local-Development)

## 首版资料归档

面向会计实训课程。教师发布模拟案例并反馈，学生完成账务练习和分岗协作。

首版 v0.1.0 包含基础会计实训和财务分岗实训。两模块共享班级、案例、任务与教学反馈，分别维护训练记录。v0.2.0 根据试用反馈确定扩展范围。

- [软件需求](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/Requirements)
- [教学业务流程](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/Workflows)
- [开发计划与版本迭代](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/Development-Plan)
- [开发日志](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/Development-Log)
- [开发工单](https://gogs.swut.cn/202401070931/accounting-training-platform/issues)
- [版本里程碑](https://gogs.swut.cn/202401070931/accounting-training-platform/milestones)

首版案例、评分及技术选型已定稿。先实现共享教学与权限，演示验证后再安排课堂试用。
