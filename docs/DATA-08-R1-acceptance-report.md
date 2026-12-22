# DATA-08-R1 最终交付补全与版本固化准备验收报告

2026-12-22。按用户批准的《DATA-08-R1 最终交付补全与版本固化准备》执行 R0～R5。本轮只做归档、核验、审查与文档准备，未新增业务功能，未修改正式业务数据，未操作部署服务器，未执行 Git 提交/打标签/推送，未执行 DATA-08 CLOSE。**DATA-07 保持 CLOSED；DATA-08 保持开放，等待人工批准 R5 及后续发布审批。**

## 1. 阶段状态

| 阶段 | 开发内容 | 当前状态 |
| --- | --- | --- |
| R0 | 当前基线与交付证据核验 | 已完成 |
| R1 | Linux 专用部署文件归档 | 已完成（11/11 一致，无真实凭据） |
| R2 | 源码与部署环境可复现性核验 | 已完成（379/384 一致，5 项为已批准补丁差异） |
| R3 | Git 工作树审查及版本固化准备 | 已完成（清单与建议，未执行 Git 操作） |
| R4 | 正式环境一致性备份准备 | 准备完成，现场备份未执行 |
| R5 | 最终证据复核与人工验收 | 报告已提交，等待人工验收 |

- **功能开发完成度**：`██████████ 100%`（DATA-07 S0～S4 共 5/5，已正式关闭）
- **阶段关闭完成度**：`██████████ 100%`（DATA-07 5/5 已关闭）；DATA-08 正式关闭 `░░░░░░░░░░ 0%`（0/1，待人工批准）
- **DATA-08-R1 执行进度**：`████████░░ 83.3%`（5/6，R0～R4 完成，R5 待人工验收）
- **当前任务**：R5 验收报告已提交，等待人工批准

## 2. R0 基线与既有证据

- 仓库 `release/v0.3.0-final` @ `7bd2efff6d8ab7cab7cadd5feaf9f5e8db5f7297`，暂存区 0 项，未配置 remote；工作树在 R1 归档前 239 项，归档与报告完成后 252 项（修改 82、未跟踪 170）。
- Wiki `wiki-tmp/` 为 `master` @ `5714e42f64207d635748209ddd063d86e3af565f`，6 页本地修改未推送。
- 部署包外层 SHA-256 2/2 一致：`accounting-v030-linux.tar.gz` `a93e9461…b145f7`（4,624,351 字节），`accounting-v030-private-data.tar.gz.gpg` `64a3136b…e0c54`（43,959,729 字节）。
- 既有证据复核：DATA-07 CLOSE 20/20、FINAL-PREP 16/16、FINAL-CHECK 5/5、FINAL-DELIVERY 38/38、linux-live 17/17、campus-live 40/40 全部一致。DATA-07 CLOSED 状态有效。

## 3. R1 Linux 专用部署文件归档

从已通过外层哈希校验的正式部署包中提取 11 项文件补入源码工作树；原部署包未改动、未重新打包。逐项核对包内 `SHA256SUMS`、包内文件与工作树三方 SHA-256 全部一致，权限 0644，独立归档清单 `DATA-evidence/DATA-08-R1/R1-linux-files-archive.json` 与 `R1-checksums.sha256`（不覆盖历史证据）。

| 文件 | 字节 | SHA-256（前 12 位） |
| --- | ---: | --- |
| DEPLOY-LINUX.md | 15,922 | `4e8e618138d6` |
| deploy/linux/accounting-v030-consumer.service | 830 | `fb45430640be` |
| deploy/linux/accounting-v030-kafka.service | 314 | `85b81a7062af` |
| deploy/linux/accounting-v030-web@.service | 544 | `0ad0b0710d18` |
| deploy/linux/accounting.env.example | 487 | `318995ac6be7` |
| deploy/linux/kafka.properties | 551 | `ec6388c24c50` |
| deploy/linux/nginx-campus.conf.example | 555 | `08960c3be343` |
| deploy/linux/nginx-https.conf.example | 669 | `c4a9918fef05` |
| platform_config/serve_linux.py | 1,697 | `50ed4e0e00da` |
| platform_config/settings_linux_mysql.py | 1,574 | `c20bc8013306` |
| requirements-linux.txt | 55 | `b1319dbb39f3` |

敏感信息检查：未发现真实密码、私钥、令牌或生产凭据；环境模板均为 `REPLACE_WITH_*` 占位符，示例域名/地址为文档占位。`DEPLOY-LINUX.md` 含校园内网地址 `192.168.25.252`（非凭据，已见于已批准运维说明），按原样归档保留对应关系。

## 4. R2 可复现性核验

- 部署包构成核对：396 项 = 384 项源文件 + 11 项 Linux 部署文件 + `SOURCE-MANIFEST.json`。
- 新增 11 项 Linux 文件：11/11 与部署包一致。
- 384 项源文件基线：379 项与当前工作树一致，5 项差异均为 2026-12-22 晚间经批准并已应用于服务器的修复补丁：`teaching/classroom_management.py`、`teaching/templates/teaching/class_rows.html`、`teaching/test_admin_classes.py`、`teaching/test_classroom_management.py`、`teaching/test_hd_login.py`。登录页 `login.html`、`hd-login.css` 已恢复为与部署包逐字节一致。
- 完整性检查：`manage.py`、Linux 配置与启动程序、`requirements-linux.txt` 依赖链（→ `requirements-production.txt` + `confluent-kafka==2.16.2`）、迁移、Kafka 消费者命令、systemd 单元、Nginx 示例、运维文档全部存在；Python 编译通过；Linux 配置档 `manage.py check` 0 issues。
- 未重跑已通过且未受影响的 1113 项全量业务测试；受补丁影响的定向回归此前 30/30、恢复登录样式后 16/16 通过。

## 5. R3 Git 工作树审查及版本固化准备

完整审查 252 项（详见 `R3-worktree-audit.json`、`R3-git-audit.md`）：

| 分类 | 数量 |
| --- | ---: |
| 正式业务源码 | 122 |
| 自动化测试及工具 | 78 |
| 部署与运行配置 | 13 |
| Linux 部署文件（R1 新增） | 11 |
| 开发与交付文档 | 25 |
| 外部申请材料（待人工确认） | 3 |

- 拟纳入 Git：249 项；待人工确认：`docs/swut/` 下 3 项（单点登录申请 docx/pdf 与应用图标，非凭据）。
- 排除清单：`.local-state/`、`.demo-state/`、`db.sqlite3`、`__pycache__/`、`*.pyc` 等 18 项运行时数据，均已在 `.gitignore` 中。
- 未发现临时文件；未发现真实密码、私钥或生产凭据。
- 建议提交拆分（未执行）：① `feat(v0.3.0): 固化教学平台最终业务源码与数据库迁移`；② `docs(v0.3.0): 归档 DATA-05/06/07/08 验收记录与交付文档`；③ `chore(deploy): 归档 Linux 专用部署配置与运维说明`。
- 未执行 `git add/commit/tag/push`，未配置 remote，未推送 Wiki。

## 6. R4 正式环境一致性备份准备

已核对现行 Linux 运维交接说明并整理 `docs/DATA-08-R1-backup-plan.md`，涵盖备份对象、维护窗口前置检查、MySQL 逻辑备份、Kafka 停写冷备、服务恢复、隔离验证方案及恢复边界。原 2026-12-21 冷备早于密码重置、管理员创建及 168 教学班归档，不能替代新恢复点。**本轮未连接或操作校园网服务器，现场新一致性备份尚未执行，待批准维护窗口。**

## 7. 留存事项与人工验收

- 批准本报告及 R5，随后按原审批流程决定 DATA-08 正式关闭与最终发布。
- 在批准的维护窗口执行新一致性备份及隔离验证。
- 决定 `docs/swut/` 3 项材料是否纳入 Git。
- 授权 Git 提交/标签/推送及 Wiki 推送。
- 5 项源码相对原部署包的补丁差异已应用于服务器但原部署包保持不变，版本固化时一并提交。
- Nginx 双进程、HTTPS、整机重启自动启动继续作为后续运维事项登记；旧 Kafka 测试组缺失 topic 告警保留，业务组 LAG=0。

证据目录：`DATA-evidence/DATA-08-R1/`（`R0-baseline.json`、`git-status-before-R1.txt`、`R1-linux-files-archive.json`、`R1-checksums.sha256`、`R2-reproducibility.json`、`R3-worktree-audit.json`、`R3-git-audit.md`、`R4-backup-plan.md`、`R5-report.md`、`R5-verification.json`、`checksums.sha256`）。
