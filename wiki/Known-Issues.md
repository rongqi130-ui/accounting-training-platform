# 已知问题与技术债务

## V0.3.0 最终交付版部署验收

目标主机容量、公开证书链和课堂并发上限待部署验收。生产数据目录、正式数据库与本地演示状态需要隔离。部署准备和恢复流程随固定版本交付。

[首版已知限制](https://gogs.swut.cn/202401070931/accounting-training-platform/src/734891ee8831723bb64a5efb074e7d417018fde5/docs/release-known-limitations.md) · [生产部署文档](https://gogs.swut.cn/202401070931/accounting-training-platform/src/734891ee8831723bb64a5efb074e7d417018fde5/docs/release-deployment.md) · [数据库升级、备份与恢复](https://gogs.swut.cn/202401070931/accounting-training-platform/src/734891ee8831723bb64a5efb074e7d417018fde5/docs/release-upgrade-restore.md)

| 待办 | 当前情况 |
| --- | --- |
| 教师首页聚合统计 [#28](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/28) | 按后续需求定义统计口径 |
| 教师近期任务全局排序 [#29](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/29) | 现有顺序沿用业务查询 |
| 学生首页统计及平均分 [#30](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/30) | 后续确认分母、重练和未评分口径 |
| 首页查询性能优化 [#31](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/31) | 待测查询及响应时间 |
| 257 字符异常请求 [#32](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/32) | 绕过 128 字符浏览器校验后，普通表单保留字段错误，紧凑表单返回 400 |
| Firefox 与 Safari [#33](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/33) | 兼容性待验收 |
| 1500 行浏览器压力 [#34](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/34) | HTTP 验证通过，Chrome 实测 330 行 |
| 部署代理容量 [#35](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/35) | 待在部署环境复验请求体限制 |
| 人工视觉确认 [#27](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/27) | 教师及学生首页通过技术对照，人工确认独立登记 |
| 教师端会计科目层级编辑 [#36](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/36) | 初始化已保留并校验来源层级，教师编辑器层级录入后续处理 |
| 历史原始凭证附件排查 [#37](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/37) | 新上传与初始化已严格校验，历史损坏或缺失附件未批量处理 |
| 超长科目名称与快照输入容量（3B-2B 登记，HTTP 接入前必须评估） | 表单 `AccountForm.name` 限 120 字符，但服务层 `snapshot_accounts` 只校验非空、`JSONField` 无长度上限；绕过表单直接写快照可使 2000 科目响应达到约 37 MB 并被 8 MiB 上限拒绝。科目数量检查发生在快照 ORM 加载之后 |
| 动态账簿合法响应理论上界未证明（3B-2B） | 已测最大合法样本：2000 科目 + 2000 凭证/20000 行总账 1 413 326 字节（占 8 MiB 的 16.8%）；2000 科目全非零行试算平衡 367 345 字节。未证明所有合法业务数据的响应上界 |
| 源身份核对的内存开销（3B-2B） | I3 新增按身份比对原始 JOIN 行，20000 行场景峰值内存由 32.33 MiB 增至 41.06 MiB、总账耗时 +12.0%；属设计取舍，降级为抽样会削弱反证强度 |
| 非 SQLite 数据库未验证（3B-2B） | 开发与验收均在 SQLite 上执行，`transaction_mode=IMMEDIATE`、WAL 语义与行锁行为未在 PostgreSQL/MySQL 复核 |
| SQLite ORM 原始金额量化边界（3B-2B） | 已测 0.005/100.001/100.005/100.009 无精度损失；边界外未穷举 |
| 长期并发压力及生产部署未验证（3B-2B） | 并发验收为毫秒级同步点交错，未做分钟级以上持续压测，未执行生产库迁移演练 |
| HTTP 实际响应字节与权限接线（3B-2B） | 三家服务入口尚无视图、路由与页面；实际响应字节、鉴权接线与错误呈现未验证 |
| 跨请求不保证全局快照（3B-2B） | 总账与试算平衡分别调用可能观察到不同凭证版本；单个请求内部一致已由 A07 与本轮补充用例证实 |
| `0008` 回退删表（3B-1C-R1 延续） | 回退迁移会不可逆丢弃墓碑历史，须先备份 |
| `Allow` 头依赖调用方正确提供（3B-2H） | 直接构造 `method_not_allowed` 异常且未提供 `Allow` 时，最终边界不补该头；产品内唯一构造点已显式提供 `Allow: GET`，真实 URL 必然正确。后续维护安全适配层时可统一加强 |
| 非 SQLite 后端安全拒绝（3B-2H） | 受保护快照读取对非 SQLite 后端显式拒绝（零快照 SQL），不静默回退无保护读取；未来数据库迁移另行验收 |
| 部署层 URI 长度限制待验（3B-2H） | 应用层查询串上限 4 096 字节，但反向代理或 HTTP 服务器可能更早拒绝 |
| 生产部署、长期并发与跨浏览器待验（3B-2H） | 并发验收为同步点交错，未做分钟级压测与生产库迁移演练 |
| 教师动态账套及凭证写接口未开发（3B-2H） | 当前仅有读取接口；账套初始化、凭证草稿/提交/退回、CAS 冲突、CSRF 写权限等写操作需单独设计 |
| 3B-3C 案例版本发布未开发（3B-2H） | 代码库中 `Case` 版本无创建路径；后续实现时必须复用名称、科目数量、深度及快照存储容量守卫 |
| UI-06 动态教师会计工作台待启动 | 下一阶段为 UI-06 动态教师会计工作台，开工基线为 `925d04051ef20c947c46307d177af0d64372aac7`，待人工审核与独立立项。G-10 界面容量提示继续延期至 UI-06。 [#26](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/26) |
| 站点图标 404（S02-N01） | 非阻塞 UI 事项。浏览器业务路径、表单和数据验收通过。 [#26](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/26) |
| 动态财务报表未开发（3B-2H） | 资产负债表、利润表尚未开发 |
| 学生动态实训未接入（3B-2H） | 学生课堂实训与自主实训的动态账簿接入另行设计 |
| Portal API 后续版本事项（3B-2H） | 登记为后续版本事项 |
| 旧版界面留待 UI 统一（3B-2H） | A01 账簿报表与 B01 工作台的旧版界面待 UI 统一阶段处理 |

[整合遗留记录](https://gogs.swut.cn/202401070931/accounting-training-platform/src/a90f2cf966fadddc4fcb374025504a0d53aa3c9e/docs/v0.3.0-ui-round1-integration.md) · [Gogs 工单](https://gogs.swut.cn/202401070931/accounting-training-platform/issues)

## 3B-2W-W-R 后续记录

- G-10 界面容量提示延期至 UI-06。生产部署及多进程验证、非 SQLite、动态财务报表、其他教学功能及历史数据导入继续待办。
- WA-D01 已撤销。修订冲突参数仅含 `current`，符合实施补充契约 §10.3。G-10 对应矩阵状态为部分验证，容量读写已通过，界面提示延期属非阻塞。
- 下一阶段为第五次业务与 UI 双线整合，尚未启动。业务线 `fe7ebd4d49f98e6342d2c4e1658f0c8874812c20`，UI 线 `f5354ed228bdfef038ba521b91f09b0072c7ca2a`，第四次共同祖先 `f5354ed228bdfef038ba521b91f09b0072c7ca2a`。[模块发布说明](https://gogs.swut.cn/202401070931/accounting-training-platform/src/fe7ebd4d49f98e6342d2c4e1658f0c8874812c20/docs/3B-2W-W-R-release-notes.md)

## 第五次整合后续

- 下一阶段为 UI-06 动态教师会计工作台，开工基线为 `925d04051ef20c947c46307d177af0d64372aac7`，待人工审核与独立立项。G-10 界面容量提示继续延期至 UI-06。
- 站点图标 404（S02-N01）已登记为非阻塞 UI 事项。
- 财务报表与评分集成依原工单跟踪，尚未启动。 [#22](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/22)

> 上表及本节多为 UI-06 关闭前的登记，部分条目（如「UI-06 待启动」「动态财务报表未开发」「学生动态实训未接入」）已被后续阶段 supersede。当前阶段状态以 [首页](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/Home) 与 [开发计划](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/Development-Plan) 为准；历史条目按「历史记录不删除」原则原样保留。

## S0-R1 登记：Wiki 权威来源（2026-12-21）

项目存在两处 Wiki 目录，权威来源唯一：

| 目录 | 角色 | 版本控制 | 使用规则 |
| --- | --- | --- | --- |
| `wiki-tmp/` | **当前待发布 Wiki（权威来源）** | git 克隆，`origin` 指向 Gogs Wiki，`master` 已同步远端 `a1c002a` 并推送本轮更新 | 所有 Wiki 更新一律在此进行 |
| `project-management-v030/wiki/` | **历史编辑目录（过期快照）** | 非 git 纯目录，内容停在约 2026-12-10（3B-2A 时期） | 仅作历史留存，**不得作为更新目标** |

**强制规则**：不得使用过期 Wiki 目录直接覆盖当前 Wiki。历史编辑目录落后约 3 天，且缺少 UI-06 关闭、集成归档、FINAL–RELEASE、DATA-05／06／07 全部内容，覆盖会丢失这些记录。

## S0-R1 登记：后续维护事项

| 编号 | 事项 | 状态 |
| --- | --- | --- |
| WIKI-M01 | 现有同步脚本与当前 Wiki 布局不兼容：`project-management-v030/` 下 `update-wiki-3b1cr1.py`、`update-wiki-ui05r1-release.py` 等脚本内硬编码 `WIKI = Path(__file__).resolve().parent / "wiki"`，指向已停更的历史编辑目录，直接运行会把内容写错过期目录。后续须改指向 `wiki-tmp/` 或参数化 | 待维护，S0／S0-R1 未修改任何脚本 |
| WIKI-M02 | `Home.md` 行尾与其余页面不一致：仓库中以 CRLF 存储（`git ls-files --eol` 为 `i/crlf`），其余 11 页为 `i/lf`；配合 `core.autocrlf=true` 使默认 `git diff --check` 对其新增行报 48 条 trailing whitespace。经 `core.whitespace=cr-at-eol` 对照证实**非真实空白缺陷** | **经人工批准延期处理** |
| WIKI-M03 | 历史编辑目录 `project-management-v030/wiki/` 去留待裁决：已停更且不受版本控制，建议归档或移除以避免误用 | 待人工裁决 |

## S0-R1 登记：经批准延期处理的事项（2026-12-21）

以下四项经人工批准延期，本轮不处理：

| # | 事项 | 现状 |
| --- | --- | --- |
| 1 | Gogs 远端网络阻塞 | `git ls-remote` 返回 `CONNECT tunnel failed, response 502`，无法只读核验远端 Wiki 现状。**2026-12-23 已解除**：远端可达，源码 `release/v0.3.0-final` 已推送并回读一致，本 Wiki 已推送 |
| 2 | 交付仓库未配置 remote | `v030-delivery` 无任何 git remote，「未推送」为结构性状态。**2026-12-23 已解决**：`DATA-08-release-candidate` 已配置 `origin` 指向 Gogs 并完成推送（`7bd2eff..2210598`，7 提交、269 文件） |
| 3 | 本地提交与远端发布版本差异 | 本地 HEAD `7bd2eff` 领先 Gogs 发布提交 `734891e` 2 个提交（`88cb447`、`7bd2eff`，18 文件 +384/−71，主要为教学 UI 模板）。**2026-12-23 已消除**：候选 HEAD `2210598` 已推送，领先 `v0.3.0` 标签 7 个提交，工作树干净；`v0.3.0` 标签与 `master` 未改动 |
| 4 | Wiki 行尾规范化 | 即 WIKI-M02，见上。仍经人工批准延期，未处理 |

## DATA-07-A6 验收观察与遗留边界（2026-12-21）

- A6 已正式关闭，开发自验及独立验收各 8/8 通过，新增阻塞恢复缺陷 0。
- MySQL 检查的四条 models.W036（条件唯一约束）及一条 mysql.W003（长字符唯一字段）为已知兼容性警告，原始开发与独立验收日志保留。
- 首轮 28 张表 DDL 文本差异为冗余字符集声明，独立诊断及后续真实恢复的有效列元数据与表内容一致；首轮证据保留。
- 本轮同机隔离合成环境恢复观察到恢复点无数据缺失；正式环境恢复、真实校园网、生产部署及生产规模 RPO/RTO、跨物理磁盘或异地容灾仍待后续任务验收。

## DATA-07-A2 正式关闭与现场待办（2026-12-21）

- DATA-07-A2 已正式关闭，R1 接续验收及关闭核验通过；定向回归 32/32，无新增业务阻塞缺陷。历史已有 MySQL 兼容性警告与验收工具问题记录保留。
- 正式默认库 kuaiji_platform 经批准仅迁移 0016、0017，历史教学库 kuaiji_demo 仍有 0014—0017 四项待迁移，历史数据保持完整。现场展示范围依用户决策确认。
- 最新交付准备报告记录本机 8000 入站防火墙规则尚待现场管理员确认/放行；实际校园 WLAN IP 和多设备访问待现场核验。
- S3 延期至 2026-12-22，本地部署预检 18/18、全量回归与冷备归档已完成，真实校园网及生产部署现场验收、S4 DATA-07 整体关闭、最终发布批准仍待执行。当前现场清单 docs/V0.3.0-FINAL-campus-acceptance-checklist.md。

## 2026-12-22 · S3 关闭及 S4 审查后留存事项

- S3 已正式关闭。Linux 目标机 8444 校园 HTTP 访问、三角色、数据恢复和四服务停启已获用户批准。Windows 现场手机不可达原始证据保留。
- 旧 Kafka 测试组引用缺失主题告警保留，当前业务消费组独立核验 LAG=0。
- Linux Nginx 双进程、HTTPS 和整机重启自动启动未实测；四项服务均 enabled/active，Linger=yes。应用账户已收敛到目标库 DML。
- S4 整体审查完成，DATA-07 正式关闭及最终发布待审批。

## DATA-07 正式关闭后的 DATA-08 交付评审事项（2026-12-22）

- DATA-07 整体 CLOSED，S0～S4 全部关闭。旧组 Kafka 告警、Linux Nginx/HTTPS/整机重启未实测边界保留。
- DATA-08 已完成包验证、交付索引及实际 Linux 运维交接。部署后新目标一致性备份待负责人在批准维护窗口执行；源恢复包原有校验保留。最终交付及发布批准待评审，Wiki 本地同步。

## 2026-12-22／23 · DATA-08-GIT 候选、R2 并发修复与 G3 关闭后留存事项

- **待发布候选未部署**：Gogs `release/v0.3.0-final` @ `2210598` 含 R2 并发一致性修复、双 Waitress／Nginx 部署脚本与 G3 关闭记录，仅在隔离环境验证。生产仍为 2026-12-22 的单 Waitress 8444（`accounting-web.service` 持有 8444，`accounting-campus.service` 为遗留 8443，另有遗留 127.0.0.1:8000）。**P5 正式部署需维护窗口批准**，切换前须按 `docs/DATA-08-R1-backup-plan.md` 与 P4 回滚清单建立新恢复点，并现场再次确认 8444 实际 owner，严禁停止遗留服务。
- **标签与发布未动**：`v0.3.0` 标签仍指 `734891e`，未创建新标签／Release（需独立授权）；`master` 仍为 V0.2.2（`e4d12c8`），升级需单独批准。
- **部署包口径**：Linux 交付包 R1（2026-12-23 重建）为纯程序源码＋配置＋部署说明，不含数据库、账号清单或密钥；`docs/swut` 3 项仍只在 `v030-delivery` 工作树、未纳入候选包。旧包 `Linux-delivery-v0.3.0-20261222/` 保留作为 DATA-08 证据链。
- **K8s 仅设计**：`DEPLOY-K8S-design/DEPLOY-K8S-D1-design.md`（阶段一主机 Nginx 8444 → 双 Waitress 8001/8002；阶段二 k3s），6 个决策点待确认，未进入实施；需 3 处应用适配（`--host/--trusted-proxy`、`/healthz` `/readyz` 探针、日志 stdout／ready 文件路径）。
- **R2 修复边界**：1213 死锁整事务有限重试、1205 锁等待返回 503 + `Retry-After`、`DatabaseBusyMiddleware` 与回执幂等在真实 MySQL 8.0.23 + 双 Waitress + Nginx 1.26.2 隔离栈 12/12 场景通过；生产未部署，生产库并发表现以部署后现场验收为准。
- **Wiki 维护事项**：WIKI-M01（同步脚本硬编码指向过期目录）、WIKI-M02（`Home.md` 行尾 CRLF 不一致，`git diff --check` 假阳性）与 WIKI-M03（历史编辑目录去留）仍未处理，继续挂起。
