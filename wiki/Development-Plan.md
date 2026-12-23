# 开发计划与版本迭代

## V0.3.0 路线图

| 阶段 | 状态 | 交付边界 |
| --- | --- | --- |
| 资源中心、案例编辑器 | 已技术验收 | 教师资源、动态案例草稿、原始凭证与标准答案 |
| 3A、A-R1 至 A-R3 | 已技术验收 | 动态评分、教师试评分、精度和表单容量修复 |
| UI-01、设计规范、UI-02、首轮整合 | 已技术验收 | 双端工作台与整合回归，首页人工视觉确认独立跟踪 |
| 3B-1A、3B-1A-R1 | 独立验收及联合验收通过 | 版本及修订快照、内部账套、权限与并发保护，科目层级及附件完整性。业务父提交 `18b7afc`，[#18](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/18) 已关闭 |
| 3B-1B | 独立验收通过，分支已发布 | 教师内部动态凭证录入、表头和分录事务保存、末级科目及借贷校验。读取一致性缺陷修复提交 `9ddc125`，发布提交 `95f44a4` 已推送功能分支，[#19](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/19) 已关闭 |
| 3B-1C | 独立验收通过，分支已发布 | 草稿自动保存、修订号冲突载荷、编辑会话归属与数据保护。功能提交 `3c76abb`，发布提交 `cccdebf` 已推送功能分支，183 项自动化、审计方 191 项独立检查、真实 Chrome 27 项断言通过；阻塞性缺陷 0 项。[#20](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/20) 已关闭 |
| 3B-1C-R1 | 独立验收通过，分支已发布 | 已放弃草稿复活与有效凭证静默降级专项修复。修复提交 `77ce036`，发布提交 `0b90ba8` 已推送功能分支（`e123c4e..0b90ba8`）并回读一致。新增请求键墓碑表与迁移 `0008`，`update_voucher` 默认禁止降级。201 项自动化（原 183 + 新增 18）、审计方 104 项独立检查、缺陷侧 10 项对照复现通过；`0007→0008→0007→0008` 逐字段保留，回退会丢失墓碑历史已登记为风险。阻塞性缺陷 0 项。[#44](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/44) 已关闭 |
| 第四次双线整合 | 已完成并发布 | 业务 3B-1C/R1（`0b90ba8`）与 UI-05/R1（`6f4c341`）自共同基线 `e123c4e` 合并，整合提交 `222c13e` 技术验收通过，发布提交 `f5354ed`（树 `e8a636e`）已普通快进推送两条 Gogs 功能分支并回读一致，master 保持 `e4d12c8`。201 项自动化、浏览器累计 192 项断言、视觉对照 28 组、迁移断言 31 项通过，阻塞性缺陷 0 项。[#46](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/46) 已关闭 |
| 3B-2A-P0 | 独立验收通过，分支已发布 | 凭证生命周期安全收尾：移除 `update_voucher` 的 `allow_downgrade` 兼容参数，普通保存始终拒绝把有效凭证退回草稿，`reopen_voucher` 成为唯一合法退回入口。P0 提交 `84404b7`，发布提交 `12968fa`（树 `7922409`，仅文档，产品源码与 P0 一致）已普通快进推送 `feature/v0.3.0-resource-center` 并回读一致。独立验收：旧版 201/201、新版 204/204、专项 21/21，30 份证据哈希一致，7 项覆盖缺口补充探针通过；无新增迁移。`master` 保持 `e4d12c8`，UI 分支保持 `f5354ed`。[#21](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/21) 保持开放，标记「业务、开发中」 |
| 3B-2A | 独立验收通过，分支已发布 | 动态明细账服务层：I1（一致性读取与权限入口）、I2（余额计算）、I3（响应大小检查与容量守卫）三阶段完整实现。仅授权教师读取自有账套，实时派生不持久化过账，整数分精确计算。已验收代码提交 `fae5f52`（树 `56fb61b`），发布提交 `513f170`（树 `78411bd`，仅文档，产品源码与 `fae5f52` 一致）已普通快进推送 `feature/v0.3.0-resource-center` 并回读一致。338 项全量自动化、134 项专项测试、247 项独立探针断言通过；63 条证据清单记录全部校验通过。容量常量：2000 凭证/20000 分录行/5000 明细行/8 MiB 响应/22000 联合查询行。未接入 HTTP 或页面。`master` 保持 `e4d12c8`，UI 分支保持 `f5354ed`。[#21](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/21) 保持开放 |
| 3B-2B | 独立验收通过，分支已发布 | 动态总账及试算平衡服务层：I1（共用账套读取层）、I2（父子科目拓扑汇总与动态总分类账）、I3（动态试算平衡与综合契约保护）三阶段完成。全科目整数分直接核算，试算平衡期初采用查询范围起始余额（R02），省略六个展示金额全为零的科目并满足 `listed + omitted = total`，父级直接期初不分摊，源身份按集合比对不降级为抽样，成功路径保持 4 条业务 SELECT。已验收代码提交 `dbedab4`（树 `9d4ba47`，父 `5583e1f`），发布提交 `5dcf29a`（树 `af3f4ae`，仅文档，三份产品/测试 Blob 与 `dbedab4` 一致）已普通快进推送 `feature/v0.3.0-resource-center`（`513f170..5dcf29a`）并回读一致。436 项全量自动化、134 项原明细账专项、98 项总账及试算平衡专项通过；独立核算断言 2981 项、错误注入 16 项、并发用例 11 项、明细账兼容对照 27 组。首版容量固化：2000 科目/深度 64/2000 凭证/20000 分录行/8 MiB 响应/22000 联合查询行，5000 明细行仅作用于明细账。三项核心服务层全部完成，未接入 HTTP 或页面。`master` 保持 `e4d12c8`，UI 分支保持 `f5354ed`。[#21](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/21) 保持开放 |
| 3B-2H | 独立验收通过，分支已发布 | 动态账簿 HTTP 接入：公共安全读取层 + 三个正式只读接口。接口 `GET /ledgers/books/<uuid>/account/`、`.../general/`、`.../trial-balance/`，URLConf 为新增 `teaching/ledger_urls.py`（`app_name="ledgers"`），未改动 `teaching/urls.py` 结构。处理顺序固定「方法 → 身份 → 资源无关参数 → 授权 → 安全快照 → 资源相关语义 → 核算 → 响应」。受保护快照读取为安全双查询：探测只读字节数、判定容量、条件读取同时绑定 snapshot_id + book_id + 双容量谓词，零行即拒绝且不补读。容量：2000 科目/深度 64/名称 120 字符与 480 字节/科目数组 4 MiB/快照 8 MiB/凭证 2000/分录 20000/明细 5000/响应 8 MiB/错误体 16 KiB。状态码：400/401/404/405/422/500，413 仅用于真实请求体。已独立验收源码 `101da96`（树 `a0d40926`），经 H-A-R1-A 针对性独立复验通过；发布提交 `666c817`（树 `5a24b6f`，仅文档）普通快进 `5dcf29a..666c817` 并回读一致。全量 568 项通过。该阶段之后仍待交付的项目包括教师账套及凭证写接口、UI-06、动态财务报表、3B-3C 案例版本发布、学生动态实训均未开发。[#21](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/21) 保持开放 |
| 3B-2W-W-R | 已验收并发布业务开发分支 | 动态账套初始化、凭证读写及正式生命周期、动态明细账/总账/试算平衡联动。业务发布 `fe7ebd4d49f98e6342d2c4e1658f0c8874812c20` 已快进回读一致。W-A 全量 788/788，W-A-S1 188 项中 187 通过、G-10 部分验证。[模块发布说明](https://gogs.swut.cn/202401070931/accounting-training-platform/src/fe7ebd4d49f98e6342d2c4e1658f0c8874812c20/docs/3B-2W-W-R-release-notes.md) [#21](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/21) 核算范围已交付并关闭；[#22](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/22) 已登记后端依赖进度并保持开放；[#26](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/26) 已登记后端依赖进度并保持开放。 |
| 第五次业务与 UI 双线整合 | 已验收并发布 | 本地和 Gogs 的业务、UI 分支均已快进至 `925d04051ef20c947c46307d177af0d64372aac7`（树 `6f6c08d5f2564e5e5acf647a336406ad29ae2b3d`）。Django 全量 788/788（67.551 秒）、真实 Chrome 89/89、动态会计 HTTP 58/58。空库应用 26 项迁移，两个第四轮历史库副本兼容，SQLite 完整性及外键检查通过，阻塞项 0。 [第五次整合发布说明](https://gogs.swut.cn/202401070931/accounting-training-platform/src/925d04051ef20c947c46307d177af0d64372aac7/docs/integration/round5/release.md) |
| 3B-3 | 待启动 | 动态报表与评分集成 [#22](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/22) |
| 3C | 待启动 | 教师试评分及资源发布完善 [#23](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/23) |
| 3D | 待启动 | 学生端与教学任务集成 [#24](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/24) |
| UI-06 | **已正式关闭** | 2026-12-13 人工确认 UI-06-FINAL 通过，验收候选 `e601897`。I1–I7 全部关闭，F01–F08 通过，已知阻塞性缺陷全部关闭。8 组独立会计核对一致，凭证／明细账／总账／试算平衡数据一致；容量 JavaScript 11/11、金额 JavaScript 20/20、证据 SHA-256 73/73。全量 820/820 用例通过、0 失败，1 次测试库清理异常经人工接受为非阻塞遗留。[#26](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/26) |
| V0.3.0 集成阶段 | **已正式归档** | 2026-12-13 人工确认 INT-01、INT-02-A 及 R1／R2、INT-02-B 及 R1、INT-02-C、INT-02-D 全部通过。归档对象为分支 `integration/v0.3.0-ui06` 的 `a3486e9`（树 `66a835b`）。旧库升级及恢复 10 项要求通过，22 张业务表 137 行保留，新增 6 项迁移成功，恢复后 22/22 张表内容一致。本轮只提交文档 |
| V0.3.0 FINAL–RELEASE | **已完成** | 2026-12-14 从交付仓库建立 `release/v0.3.0`。Python 3.12.14 文件型隔离 SQLite 执行完整 Django 套件 958 项通过；Chrome 复走新建案例至退回重提的教学流程，核对两种报表模式、跨角色隔离及默认一次考核的退回约束；全新数据库迁移成功，V0.2.2 历史验收库副本升级至 0010，字段、账套与附件保留，回读恢复库及附件 SHA-256 一致。生产 Waitress 回环演练通过，正式环境等待批准 |
| V0.3.0 Gogs 发布 | **已发布并核验** | 2026-12-17 发布 V0.3.0 最终交付版。源码分支 `release/v0.3.0-final` 与注释标签 `v0.3.0` 均指向 `734891e`；Release、四份手册（教师／学生 DOCX 与 PDF）和 Wiki 页面回读核验通过，附件 SHA-256 与本地原件一致 |
| DATA-05 全量回归验收 | **已正式关闭** | 2026-12-19 人工批准关闭。默认顺序 1025/1025、随机顺序 1025/1025（seed `20261219`）、跨模块组合 65/65，退出码均为 0；P0—P3 业务缺陷 0，环境类问题 2 项已解决。357 个源码及资源文件与验收快照逐文件哈希一致。文件型 SQLite 离线全量；Kafka 与 MySQL 8.0.23 真实联调未在本轮复跑 |
| DATA-06 真实运行环境综合验收 | **已关闭** | 2026-12-20 关闭，依据 `docs/DATA-06-close.md`「按用户批准进入 DATA-07」。A0–A7 全部完成，未发现 P0/P1 业务缺陷。范围为本机真实运行环境验收与交付准备，**无业务代码修改**；MySQL 兼容性与事务并发以隔离实例（MySQL 15388 + 独立 Kafka 命名空间）验证，真实历史库 13326 仅只读查询；SQLite 全量未重跑，沿用 DATA-05 结论。255 项证据 SHA-256 重新核验一致。校园网现场多设备验收、混合业务压力测试、正式服务管理与备份恢复演练转入 DATA-07。**关闭凭据仅该文档自身，无独立 CLOSE 证据目录** |
| DATA-07-A1 Windows 校园网 HTTP 入口 | **已完成** | 新增 `start-campus.ps1`，采用 Waitress 3.0.2，复用既有 MySQL 持久化实例、Kafka topic 与消费者；失败即退出，明确不回退 SQLite |
| DATA-07-A2 正式环境恢复验证 | **正式关闭（CLOSED）** | 2026-12-21 人工批准关闭。A2 自验 8/8，DATA-07-R1 接续独立验收继承 15 项成果、停服冷回读及隔离克隆 Kafka/MySQL 意外退出恢复均通过，R5 最终完整性 16/16；定向回归 32/32；关闭核验 12/12。正式默认库获授权仅迁移 teaching.0016、0017，历史教学库逻辑摘要不变，系统 MySQL 3306 未操作。A2 原始证据 195/195、R1 证据 241/241 一致。关闭记录 docs/DATA-07-A2-close.md，证据 DATA-evidence/DATA-07/A2-CLOSE/ |
| DATA-07-A3／A4／A4-R1 | **已完成** | 见 `DATA-evidence/DATA-07/A3`、`A4`、`A4-R1`。A4-R1 为 Nginx 反向代理下的复验 |
| DATA-07-A5 并发正确性与容量验收 | **已正式关闭** | 2026-12-21 人工批准关闭。A5-01～A5-07 七项全部通过：真实故障恢复 5 模式（consumer／web1／nginx／mysql／kafka）、F01-01～12、真实 Chrome 分页、九轮 20/50/100×3 全部 9/9（26,119 请求、2,324 尝试、0 超时、0 非预期错误）、100 人 600 s 持续压测（48,264 请求、P95 2365.977 ms、0 超时、0 死锁）。全量回归**运行 1113／通过 1094／跳过 19／失败 0／错误 0／退出码 0**；A5 定向**运行 119／通过 100／跳过 19／失败 0／错误 0／退出码 0**。19 项跳过为 InnoDB 行锁专项，已由真实 MySQL 证据覆盖，不重复计入 SQLite 通过数。关闭前独立重算证据 SHA-256 **545/545 一致、0 缺失** |
| DATA-07-A6 备份与恢复演练 | **正式关闭（CLOSED）** | 2026-12-21 人工批准 DATA-07-A6-A 独立验收结果，正式关闭 A6。开发自验 8/8、独立验收 8/8。MySQL 8.0.23 在独立第三实例恢复 38 张表、467 行，结构及内容一致；Kafka 4.1.2 冷备份 278 个文件哈希一致，四条原始消息及两分区位点一致，历史指令幂等重放及新 A01 100 分提交、冷启动回读通过。A01/B01/动态实训、管理员登录、8 项 HTTP 及 Excel 核验通过。A6 原始证据 737/737、A6-A 独立验收证据 58/58 一致；五条已登记 MySQL 兼容性警告保留，新增阻塞缺陷 0。 关闭记录 docs/DATA-07-A6-close.md，证据 DATA-evidence/DATA-07/A6-CLOSE/ |
| S3 真实校园网及 Linux 生产部署验收 | **正式关闭（CLOSED）** | Linux 现场 17/17、Windows 现场 40/40；用户批准 S3 关闭。目标库 0014～0017 迁移成功、6055 账号（管理员 1）、168 班；三角色及校园网通过，四服务正常停启恢复、enabled/active，Linger=yes；正式消费组零积压、应用 DML 权限。Linux Nginx、HTTPS、整机重启未实测。 |
| DATA-07 阶段整体 | **正式关闭（CLOSED）** | 2026-12-22 用户批准 S4 整体审查，S0～S4 全部关闭，执行及关闭进度 100%。 |
| DATA-08 | **保持开放** | 最终交付准备（FINAL-PREP）完成；后续 G0～G4 与 R2／PROD 见下行。正式关闭（CLOSE）未批准 |
| DATA-08-R2-NGINX 并发数据一致性补充验收 | **已完成（12/12）** | N0～N7：真实 MySQL 8.0.23 + 双 Waitress + Nginx 1.26.2 隔离栈 12/12 场景通过；修复 1213 死锁整事务有限重试、1205 锁等待 503 + `Retry-After`、回执幂等；定向 49 项、teaching+practice 1112 项通过 |
| DATA-08-R2-NGINX-PROD 正式部署准备 | **P0～P4 完成，P5 待批准** | P0 证据复核 18 文件、P1 剩余风险 5/5、P2 `deploy/linux/prod/` 预检／部署／回滚脚本、P3 10–200 并发单/双拓扑对照、P4 备份回滚清单；**P5 正式部署未执行** |
| G3 候选验证与关闭 | **正式关闭（CLOSED）** | 132/132 证据、610 候选文件、398 项逐文件记录、5 项生产补丁复核；全量 Django 1125 项（1106 通过、19 MySQL 专项跳过、0 失败/错误）、真实 MySQL 定向 89/89、R2 12/12、P1 5/5、工具 57/57、P3 双拓扑冒烟 240/240 操作通过 |
| DATA-08-GIT 最终发布候选 | **源码已推送，待发布授权** | G4 源码固化 `f6bf66a`，Gogs `release/v0.3.0-final` @ `2210598`（领先 `v0.3.0` 标签 7 提交，工作树干净）；R1 交付包已重建并核验；**未打标签、未发布、未部署**，`v0.3.0` 仍指 `734891e`，`master` 仍 V0.2.2 |
| UI-03、第二次双线整合 | 技术验收通过，已备份 | UI 父提交 `94b9359`，共同基线 `3bc59c3`。[#25](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/25) 和 [#38](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/38) 已关闭，人工视觉由 [#27](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/27) 跟踪 |

| UI-04、UI-04-R1、第三次双线整合 | 独立复验通过，已发布 | 历史成绩、成绩详情、错题记录与错题详情改造，评分明细逐项解析与公共样式片段三调用点共用；第三次整合提交 `e123c4e` 已推送两条功能分支并回读一致。[#26](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/26) 标记 UI-04 阶段完成并保持开放，[#43](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/43) 已关闭 |
| UI-05 | 独立验收通过，分支已发布 | A01 凭证录入工作台视觉改造，两入口共用分录片段改为七段工作台，新增 `voucher_workspace.css` 与 `voucher_workspace.js` 全部限定 `.a01-workbench` 作用域，未改视图、表单、模型、迁移、评分与权限。改造提交 `a7c91a0`，验收基线 `ebf0cb9`；238 项断言 0 失败、86 张截图，162 项自动化通过。R1 修复 D1–D4：Enter 隐式提交恢复为「提交」（提交按钮回 DOM 首位）、金额解析改用整数分值并与服务端 `DecimalValidator` 契约逐条一致、空白与非法输入不再显示 `0.00` 已平衡、非法金额不计入合计；另修正证据中两组「空白/已填」截图相同的问题。修复提交 `b4d4deb`。R1 独立复验（2026-12-09）：`git archive` 三树 + 三套独立库与端口，真实 Chrome 断言 689 项（修复树 550、基线树 48 全通过，缺陷树 91 项中 35 项按预期复现 D1–D4），89 张截图；自动保存八态 15 项、班级任务闭环 5 项、B01 九步流程 9 项通过；162 项自动化通过（44.485 s）。用户已确认 R1 截图通过。发布提交 `6f4c341` 已快进推送 `feature/v0.3.0-ui`（`e123c4e..6f4c341`）并回读一致。遗留：展示层 5 处口径更严格、开发方 F04 证据描述已修正。[#45](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/45) 已关闭 |

业务线依次验收凭证、草稿、账簿与报表。教师试做与发布验收完成后接入学生动态实训。3B-1B 独立验收通过且业务分支已发布；UI-04 与第三次双线整合已完成并发布；3B-1C 独立验收通过并已发布（`cccdebf`）；3B-1C-R1 专项修复独立验收通过并已发布（`0b90ba8`）；UI-05 与 UI-05-R1 独立验收及复验通过、用户已确认截图、UI 分支已发布（`6f4c341`）。第四次双线整合已完成：整合提交 `222c13e` 技术验收通过，发布提交 `f5354ed` 已统一两条 Gogs 功能分支，成为共同基线。业务分支已在第五轮发布 3B-2A-P0（`12968fa`）、3B-2A 动态明细账（`513f170`）、3B-2B 动态总账及试算平衡（`5dcf29a`）与 3B-2H 动态账簿 HTTP 模块（`666c817`），动态账簿三项服务层与 HTTP 只读接口全部完成；当时的共同基线与 UI 分支为 `f5354ed`，`master` 仍为 V0.2.2（`e4d12c8`）。教师动态账套及凭证后端已发布至 `fe7ebd4d49f98e6342d2c4e1658f0c8874812c20`。以上为第四次及分阶段发布记录。当前共同基线已推进至第五次整合发布 `925d04051ef20c947c46307d177af0d64372aac7`。下一阶段为 UI-06 动态教师会计工作台，开工基线为 `925d04051ef20c947c46307d177af0d64372aac7`，待人工审核与独立立项。G-10 界面容量提示继续延期至 UI-06。 3B-3、3C、3D 继续待办。科目层级编辑 [#36](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/36)、历史附件排查 [#37](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/37)、侧栏 [#39](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/39) 及目录改进 [#40](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/40)、[#41](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/41)、[#42](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/42) 继续跟踪。V0.3.0 里程碑保持开放。[Gogs 里程碑](https://gogs.swut.cn/202401070931/accounting-training-platform/milestones)

## 历史迭代计划

| 迭代 | 顺序与工单 | 完成条件 |
| --- | --- | --- |
| v0.1.0 首版教学试用 | #1 确认范围与案例 → #2 共享教学与权限 → #3 基础会计、#4 财务分岗 → #5 集成与试用 | 两条模拟案例端到端通过，完成越权、退回重提、重复操作回归及课堂试用验收 |
| v0.2.0 试用改进与模块扩展 | #6 汇总反馈、排定完善事项，评估新增案例、岗位或报表 | 明确扩展范围与验收标准，并完成首版回归 |

模块共享班级、案例、任务与反馈，通过明确接口交换数据。首版用最小教学案例验证闭环，试用后再决定扩展优先级。

首版采用 Python / Django 模块化单体和服务端模板。早期设想为本地 SQLite、部署目标 PostgreSQL，**该描述已过期**；当前实际形态见下方[技术架构](#技术架构)。先完成 [#2 共享教学与权限](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/2#issuecomment-6)，再接入两个实训模块。

## 技术架构

当前交付形态为 **MySQL + Kafka + Nginx + Waitress**，以下各项均以现有源码、配置及已验收记录为依据。

| 层次 | 当前方案 | 依据 |
| --- | --- | --- |
| 应用 | Python / Django 5.2.20 模块化单体，服务端模板 | `requirements.txt`、`requirements-production.txt` |
| 数据库 | **MySQL 8.0.23**，`django.db.backends.mysql` + PyMySQL；`utf8mb4`、`STRICT_TRANS_TABLES`、隔离级别 read committed、`CONN_HEALTH_CHECKS`；连接失败**不回退**其他数据库 | `platform_config/settings_mysql.py`、`settings_campus_mysql.py` |
| 异步事件 | **Kafka 4.1.2（KRaft）** + `confluent-kafka` 消费者；校园形态强制要求 Kafka 启用且命名空间与库名一致 | `requirements-kafka.txt`、`settings_campus_mysql.py` |
| 应用服务 | **Waitress 3.0.2**，默认 4 线程、`connection_limit=200`、`DrainGate` 优雅排空；支持 1/2/4/8 个 Web 进程 | `platform_config/serve_campus.py`、`start-campus.ps1` |
| 反向代理 | **Nginx**，应用后端以 `--bind-address` 绑定回环 `127.0.0.1`，由 Nginx 对外提供校园网 HTTP | `serve_campus.py`、`start-campus.ps1` 的 `-Nginx` |
| 启动入口 | `start-campus.ps1` → `tools/campus_supervisor.py`，失败即退出，明确「No fallback to SQLite」 | `start-campus.ps1` |
| 并发一致性（待发布） | MySQL 1213 整事务有限重试、锁等待 1205 返回 503 + `Retry-After`、`DatabaseBusyMiddleware`、Kafka 回执幂等 | `platform_config/db_errors.py`、`db_busy.py`、`teaching/services.py`、`teaching/book_api.py`（`2210598` 候选，未部署） |
| 待发布部署拓扑 | Nginx 8444 → 双 loopback Waitress 8001/8002（`deploy/linux/prod/` 预检／部署／回滚脚本，`accounting-web@.service`） | G3 已关闭，P5 正式部署等待维护窗口；当前生产仍为单 Waitress 8444 |
| 容器化（规划） | K8s（k3s）：Deployment web×2 + consumer×1（Recreate）、Service、Ingress、migrate Job、PDB、NetworkPolicy、`/healthz` `/readyz` 探针；数据层方案 A 外部 MySQL/Kafka 或 B 集群内 StatefulSet | 仅 D1 设计（`DEPLOY-K8S-design/DEPLOY-K8S-D1-design.md`），6 个决策点待确认，未实施；需 3 处应用适配 |

SQLite 的现存用途已收窄，须与部署目标区分：

| 用途 | 说明 |
| --- | --- |
| 离线自动化测试 | 全量与定向回归在文件型 SQLite + 离线守卫下运行（如 A5 全量 1113 项） |
| 本地演示 | `settings_demo` 与 `start-demo.ps1`，不覆盖已有本地试用数据库 |
| 历史部署路径 | `deploy/ubuntu/campus-http.sh` 与 `serve_production.py` 为早期 Ubuntu + SQLite + Waitress 形态，**非当前校园网交付方案** |

**验收边界**：DATA-06、DATA-07-A5、DATA-07-A6 的相关并发、容量及一致性备份恢复来自隔离实例验证；DATA-07-A2 已通过本机正式默认校园服务管理及隔离冷备副本故障恢复验证。S3 Linux 校园 HTTP 部署与用户校园网访问验证已获批准关闭，DATA-07 整体已正式关闭。

## 后续开发路线

| 阶段 | 开发内容 | 当前状态 |
| --- | --- | --- |
| S0 | Wiki 同步及文档修正 | **正式关闭（CLOSED）** |
| S1 | DATA-07-A6 备份与恢复演练 | **正式关闭（CLOSED）** |
| S2 | DATA-07-A2 正式环境恢复验证 | **正式关闭（CLOSED）** |
| S3 | 真实校园网及生产部署验收 | **正式关闭（CLOSED）** |
| S4 | DATA-07 整体关闭 | **正式关闭（CLOSED）** |

功能开发完成度：**100%（5/5）**；阶段关闭完成度：**100%（5/5）**。DATA-07 正式关闭；DATA-08 保持开放，G3 已 CLOSED，G4 候选源码已推送 Gogs，等待最终发布与部署授权。

边界声明：

- **A5、A6、A2 已正式关闭，不重复开展验收。**
- **S0 已正式关闭，不启动 S0-R2，不重复执行已有验收。**
- **100 人并发属于已验证规模，不代表系统最大容量。**
- 1/2/4 进程对比属于**可选任务**。
- 超过 100 人的容量拐点探索属于**可选任务**。
- **DATA-07 已正式关闭（CLOSED）。**
- **DATA-08 保持开放；G3 已正式关闭，候选未发布、未部署；P5 维护窗口与最终发布待批准。**
- **S3、S4 均已正式关闭，最终发布批准待评审。**

## DATA-08-GIT 与 G0—G4（2026-12-22／23）

| 阶段 | 内容 | 状态 |
| --- | --- | --- |
| G0—G2 | 交付准备、R2-NGINX 补充验收、R2-NGINX-PROD 部署准备（P0—P4） | 已批准 |
| G3 | 候选验证与关闭：全量 1125 项、真实 MySQL 定向 89/89、R2 12/12、P1 5/5、工具 57/57、P3 双拓扑冒烟 240/240；现场只读复核生产 388/388 一致 | **正式关闭（CLOSED）** |
| G4 | 源码固化提交 `f6bf66a`，后续 `2210598` 记录 G3 关闭与待发布基线；已推送 Gogs 并回读一致 | 已完成 |
| P5 | Nginx 8444 + 双 Waitress 8001/8002 正式部署 | **未执行**，等待维护窗口批准 |
| P6／P7 | 校园网现场验收、版本归档与 DATA-08 正式关闭 | 待 P5 |
| 发布 | 新标签／Release | **未创建**（需独立授权）；`v0.3.0` 仍指 `734891e`，`master` 仍 `e4d12c8` |

维护窗口部署前须按 `docs/DATA-08-R1-backup-plan.md` 与 P4 回滚清单建立新恢复点并验证，现场再次确认 8444 实际 owner（2026-12-22 只读复核为 `accounting-web.service`，遗留 8443 为 `accounting-campus.service`，另有 8000），严禁停止遗留服务。K8s（k3s）迁移仅完成 D1 设计，未进入实施。

## V0.3.0-FINAL 执行顺序调整（F1—F4）

| 阶段 | 当前状态 |
| --- | --- |
| F1 已有成果归档与 A2 关闭 | **已完成** |
| F2 本地部署及环境核验 | 已完成，本地预检 18/18、S3 校园网现场验收获批准关闭 |
| F3 DATA-08 剩余任务及综合回归 | 已完成交付准备，继承回归及 DATA-07 关闭证据 |
| F4 最终交付准备 | 已完成交付材料及 Linux 运维交接，最终发布批准待评审 |

F1—F4 交付准备执行完成度 4/4（100%）。DATA-07 执行及关闭 100%（5/5）。最新交付依据：docs/DATA-07-close.md、docs/DATA-08-final-delivery-preparation.md 及 DATA-evidence/DATA-08/FINAL-PREP/report.md。

A01 与 B01 的案例、分岗和百分制评分采用 [#1 定稿](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/1#issuecomment-4)。先用模拟班级完成演示和回归，试用班级及日期在 #5 安排。当前里程碑均不设截止日期。
