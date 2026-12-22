# S0 Wiki 同步与开发文档修正 · 阶段关闭记录

2026-12-21，人工批准 S0 及 S0-R1 验收结果，正式关闭 S0。本阶段为文档维护与项目管理任务，**不涉及业务功能开发**。接受 CRLF 兼容口径下的空白检查结果、历史证据清单取代机制及已登记的非阻塞延期事项。不再启动 S0-R2，不重复执行已有验收。

## 基线

| 项 | 值 |
| --- | --- |
| 工作目录 | `E:/software/kuaiji/v030-delivery`（目录联接解析至 `D:\kuaiji\v030-delivery`） |
| 分支 | `release/v0.3.0-final` |
| 关闭基线 | `7bd2efff6d8ab7cab7cadd5feaf9f5e8db5f7297`（三轮均未变化） |
| 工作树 | 225 项（82 修改 + 143 未跟踪），原 Codex 遗留内容完整保留 |
| Git remote | 未配置（「未推送」为结构性状态） |
| 暂存区 | 0 项，全程未执行 `git add` |
| Wiki 权威来源 | `E:/software/kuaiji/wiki-tmp/`，git 克隆 @ `5714e42f64207d635748209ddd063d86e3af565f` |

## 轮次与验收结论

| 轮次 | 日期 | 范围 | 结论 |
| --- | --- | --- | --- |
| S0 | 2026-12-21 | S0-01 接管与基线核验、S0-02 开发文档修正（DOC-01～03）、S0-03 本地 Wiki 同步、S0-04 后续开发路线登记、S0-05 独立文档验收 | 12 项验收 11 通过、1 部分通过 |
| S0-R1 | 2026-12-21 | CRLF 空白对照核验、修正 S0 报告 `clean` 歧义表述、登记 Wiki 权威来源、登记 4 项延期 | 4 项全部完成 |
| S0-CLOSE | 2026-12-21 | 关闭归档、状态统一登记、三轮清单取代关系登记 | 本记录 |

### S0 的 DOC-01～DOC-03 处理结果

| 编号 | 内容 | 结果 |
| --- | --- | --- |
| DOC-01 | 技术架构描述过期 | 开发计划原写「本候选以单机私有 SQLite 部署为目标」，Wiki 版原写「部署目标为 PostgreSQL」。已改为以现有源码与配置为依据的 MySQL 8.0.23 + Kafka 4.1.2（KRaft）+ Nginx + Waitress 3.0.2 架构表，每行附源码路径与行号；SQLite 用途收窄为离线自动化测试、本地演示、历史 Ubuntu 部署路径三类；并写明隔离环境验证不等于正式生产部署完成 |
| DOC-02 | DATA-06 阶段记录缺失 | 查实 `docs/DATA-06-close.md`（2026-12-20「按用户批准进入 DATA-07」）存在，但开发日志与开发计划均无 DATA-06 条目。已按既有证据补登，并**明确标注关闭凭据仅见于该文档自身、无独立 CLOSE 证据目录**（与 `DATA-05-CLOSE/` 不同），未作状态升级 |
| DOC-03 | 测试统计口径 | DATA-07-A5 全量回归统一为**运行 1113／通过 1094／跳过 19／失败 0／错误 0／退出码 0**；A5 定向统一为**运行 119／通过 100／跳过 19／失败 0／错误 0／退出码 0**。口径为「通过 = 运行 − 跳过」，跳过数取 `OK (skipped=N)`。原始日志未改动 |

### S0-R1 的 CRLF 空白对照结论

| 口径 | 告警数 | 涉及文件 | 类型 | 退出码 |
| --- | ---: | --- | --- | ---: |
| `git diff --check` | 48 | 仅 `Home.md` | `trailing whitespace` × 48 | 2 |
| `git -c core.whitespace=cr-at-eol diff --check` | **0** | — | — | **0** |

48 条告警在 `cr-at-eol` 下全部消失、退出码由 2 变 0，证实 100% 由行尾 CR 引起。字节级直查 5 个 Wiki 页面真实尾随空格／制表符**均为 0**。**不存在实际尾随空格及其他空白缺陷。**

根因：`git ls-files --eol` 显示 `Home.md` 为 `i/crlf`，是 12 个页面中唯一以 CRLF 存储者，其余均为 `i/lf`；配合 `core.autocrlf=true`，git 对其余页面做 CRLF→LF 规范化故看不到 `\r`，对 `Home.md` 不做，于是行尾 `\r` 被判为尾随空白。

人工已接受该 CRLF 兼容口径下的空白检查结果。行尾规范化登记为 WIKI-M02 并延期处理。

## 三轮清单与取代关系

三轮各自生成独立校验清单，**互不覆盖**，以维持轮次记录可追溯：

| 清单 | 路径 | 条目 | 定位 |
| --- | --- | --- | --- |
| S0 历史验收清单 | `DATA-evidence/S0-WIKI/checksums.sha256` | 9 | S0 轮次历史快照。其中 **4 条已被 S0-R1 取代**，直接校验会报 BAD；文件顶部已加取代说明并指向 S0-R1 清单 |
| S0-R1 补验清单 | `DATA-evidence/S0-R1/checksums.sha256` | 10 | S0-R1 轮次权威清单，自洽重算 OK=10 BAD=0 |
| S0-CLOSE 当前归档清单 | `DATA-evidence/S0-CLOSE/checksums.sha256` | 见该文件 | **当前权威**，覆盖关闭归档涉及的全部文件 |

### 跨轮次文件取代关系

| 文件 | S0 哈希 | S0-R1 哈希 | S0-CLOSE 哈希 | 说明 |
| --- | --- | --- | --- | --- |
| `S0-WIKI/report.md` | `6e777846…3f2531` | `1202ab49…3baba3` | 同 S0-R1 | S0-R1 修正第 284 行 `clean` 歧义表述并在 8.1 节补入 `cr-at-eol` 结论；S0-CLOSE 未再改动 |
| `v030-delivery/docs/development-plan.md` | `cd55ff82…7a02d` | `63e64ce1…dafdb` | 见 S0-CLOSE 清单 | S0-R1 新增「Wiki 权威来源与维护」节；S0-CLOSE 登记 S0 CLOSED |
| `v030-delivery/docs/development-log.md` | `251ea817…2c36` | `c9c7696d…d182b9` | 见 S0-CLOSE 清单 | S0-R1 新增 S0-R1 条目；S0-CLOSE 新增关闭条目 |
| `wiki-tmp/Development-Log.md` | `1a631756…902d0` | `6643ceba…b447d5` | 见 S0-CLOSE 清单 | S0-R1 新增 S0-R1 条目；S0-CLOSE 新增关闭条目 |
| `wiki-tmp/Known-Issues.md` | 不在 S0 清单 | `3d5e1a5c…78be2` | 见 S0-CLOSE 清单 | S0-R1 首次修改，新增权威来源、维护事项、延期登记三节 |
| `v030-delivery/docs/DATA-07-A5-close.md` | `daa61267…582` | 同 S0 | 同 S0 | DOC-03 口径修正在 S0 完成，其后未变 |
| `wiki-tmp/Home.md` | `e9cc5279…da6304` | 同 S0 | 见 S0-CLOSE 清单 | S0 重写为五段结构；S0-CLOSE 登记 S0 CLOSED |
| `wiki-tmp/Development-Plan.md` | `14c058b6…6231` | 同 S0 | 见 S0-CLOSE 清单 | S0 补齐阶段行与架构、路线；S0-CLOSE 登记 S0 CLOSED |
| `wiki-tmp/Release-History.md` | `45ed617c…14ed` | 同 S0 | 同 S0 | S0 新增 6 个版本章节，其后未变 |
| `wiki-tmp/Architecture.md` | `b13b50aa…f314` | 同 S0 | 同 S0 | S0 重列产品功能架构，其后未变 |
| `S0-R1/report.md` | 不存在 | `8f47196a…8ac50` | 同 S0-R1 | S0-R1 产物，S0-CLOSE 未改动 |
| `S0-R1/checksums.sha256` | 不存在 | 见 S0-R1 清单 | 同 S0-R1 | 同上 |

**取代规则**：后一轮修改某文件时，前一轮清单中的该条哈希即失效，但**原值保留不覆盖**，并在前一轮清单顶部注明取代关系与当前权威清单位置。任何一轮清单都不删除历史哈希。

## 后续维护事项

| 编号 | 事项 | 状态 |
| --- | --- | --- |
| WIKI-M01 | 现有同步脚本（`update-wiki-3b1cr1.py`、`update-wiki-ui05r1-release.py`、`sync_issues.py` 等）硬编码 `WIKI = Path(__file__).resolve().parent / "wiki"`，指向已停更的历史编辑目录，直接运行会把内容写错过期目录。后续须改指向 `wiki-tmp/` 或参数化 | 待维护，S0／S0-R1／S0-CLOSE 均未修改任何脚本 |
| WIKI-M02 | `Home.md` 行尾与其余 11 页不一致（`i/crlf` vs `i/lf`），导致默认 `git diff --check` 假阳性 | **经人工批准延期处理**，行尾规范化未执行 |
| WIKI-M03 | 历史编辑目录 `project-management-v030/wiki/` 去留待裁决 | 待人工裁决 |

## 经批准延期处理的事项

| # | 事项 | 现状 |
| --- | --- | --- |
| 1 | Gogs 远端网络阻塞 | `git ls-remote` 返回 `CONNECT tunnel failed, response 502`，退出码 128，无法只读核验远端 Wiki 现状 |
| 2 | 交付仓库未配置 remote | `v030-delivery` 无任何 git remote |
| 3 | 本地提交与远端发布版本差异 | 本地 HEAD `7bd2eff` 领先 Gogs 发布提交 `734891e` **2 个提交**（`88cb447`、`7bd2eff`，18 文件 +384/−71，主要为教学 UI 模板） |
| 4 | Wiki 行尾规范化 | 即 WIKI-M02 |

## 遗留限制

1. 三轮均未提交、未推送、未合并，HEAD 保持 `7bd2eff`。原有 82 项修改与 143 项未跟踪文件继续保留，未代为提交。
2. 远端 Gogs Wiki 状态未经核验，本地 Wiki 是否落后于远端未知。
3. `project-management-v030/wiki/` 仍为过期非 git 快照，与权威 Wiki 双轨并存，存在误用风险。
4. 本阶段为文档任务，**未运行** Django 全量回归，**未运行** A5 压测。
5. S0 关闭不改变 DATA-07 状态：**DATA-07 仍保持开放**，A6 备份与恢复演练、A2 正式环境恢复验证、真实校园网链路与生产部署验收仍未执行。**DATA-08 未启动。**

## 关闭后状态

| 阶段 | 开发内容 | 当前状态 |
| --- | --- | --- |
| S0 | Wiki 同步及文档修正 | **正式关闭（CLOSED）** |
| S1 | DATA-07-A6 备份与恢复演练 | 待启动 |
| S2 | DATA-07-A2 正式环境恢复验证 | 待启动 |
| S3 | 真实校园网及生产部署验收 | 待启动 |
| S4 | DATA-07 整体关闭 | 待启动 |

功能开发完成度：**20%（1/5）**
阶段关闭完成度：**20%（1/5）**

下一停点：**DATA-07-A6 开工准备状态，等待下一份正式开发任务书。不得自行开展 A6 备份与恢复操作。**