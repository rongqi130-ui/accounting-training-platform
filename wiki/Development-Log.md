# 开发日志

## 2026-12-05 · 项目初始化

- 建立私有项目仓库，创建 v0.1.0 和 v0.2.0 两个版本里程碑及六条开发工单。
- 记录模块边界、需求、教学流程、迭代顺序及首版验收条件。
- 定稿 A01、B01 的参考结果、百分制评分和三人分岗。确认首版技术选型并关闭 #1。
- 在 #2 写明共享教学最小流程、访问边界和回归用例。首个实现目标为建班、发布任务与进度反馈。
- 课堂试用在演示与回归完成后安排。

后续日志按日期记录相关 Issue、实现或决策、验证结果及待办。

## 2026-12-06 · V0.3.0 技术验收与项目记录

- 资源中心、动态案例编辑器与动态评分分别在 `53dce8d`、`90e6c70`、`a59cd10` 交付。A-R1 至 A-R3 最终验收基线为 `3697422`，110 项自动化测试通过。
- 教师首页、设计规范和学生首页经独立整合分支合并至 `a90f2cf`。自动化维持 110 项通过，Chrome 场景 33 项通过，合并冲突 0 个。
- 业务和 UI 线同步技术基线并完成 Gogs 备份。两个开发环境同时运行、数据及附件隔离通过，32 个 UI 证据文件校验一致。
- 技术验收工单、人工视觉确认、下一阶段和维护项分别登记。下一阶段 3B-1A 与 UI-03 待启动。

[仓库开发日志](https://gogs.swut.cn/202401070931/accounting-training-platform/src/ef78da468319b51dce8d00322126ccec51506f64/docs/development-log.md) · [首次整合报告](https://gogs.swut.cn/202401070931/accounting-training-platform/src/a90f2cf966fadddc4fcb374025504a0d53aa3c9e/docs/v0.3.0-ui-round1-integration.md) · [V0.3.0 工单](https://gogs.swut.cn/202401070931/accounting-training-platform/issues?milestone=3)

## 2026-12-06 · 第三阶段 B-1A 待独立验收

- 业务工作树提交 `37be5e1cddcbc0b385bc509ee229a88b01384e5e` 实现内部动态账套初始化。以案例版本或准确草稿修订绑定独立快照，标准答案与评分规则经教师归属校验读取。
- 124 项 Django 测试通过，其中 14 项为本阶段新增。旧 SQLite 副本升级、两个独立连接并发幂等、配置及迁移一致性检查均通过。真实 Chrome 34 项现有流程回归通过。
- [工单 #18](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/18) 保持开放。专项报告位于业务工作树的 `docs/v0.3.0-phase3b-1a-acceptance.md`。3B-1B 等待独立验收后安排，稳定版仍为 V0.2.2。

## 2026-12-07 · 3B-1A-R1 待独立复验

- 业务工作树提交 `18b7afc520b716b6ffaca5db7ce87953d826ef56`，修复账套科目父级编码保留与当前账套内引用校验，上传和初始化共用 PNG、JPEG、PDF 实际字节及结构解析。业务源码尚未推送。
- 137 项 Django 测试通过，其中新增 13 项；真实 Chrome 158 的 41 项场景通过且零运行时异常。接手复核在隔离 SQLite 副本重跑 137 项测试通过，配置、迁移一致性、完整性及外键检查通过，本轮无需新增迁移。
- 专项报告位于业务工作树的 `docs/v0.3.0-phase3b-1a-r1-repair.md`。[工单 #18](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/18) 保持开放并等待独立复验。教师端层级编辑和历史附件排查分别由 [#36](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/36)、[#37](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/37) 跟踪；未启动 3B-1B。

## 2026-12-07 · 3B-1A 发布与项目收尾

- 独立验收通过的提交 `18b7afc520b716b6ffaca5db7ce87953d826ef56` 已正常（非强制）推送至 Gogs `feature/v0.3.0-resource-center`（`ef78da4..18b7afc`），远端回读与本地验收提交逐字节一致；`master` 与 UI 分支均未改动。
- 复验结果：137 项自动化测试、83 项独立服务审计、7 项多进程并发、8 项旧库升级兼容、10 项真实 Chrome 验证全部通过；阻塞性缺陷 0 项，新增维护项 0 项。复验报告与日志保存在审计证据目录。
- [#18](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/18) 已追加独立复验结论（#34）和发布收尾评论（#35）并关闭，标签仅保留「业务」；[#36](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/36)、[#37](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/37) 保持开放。
- UI-03 [#25](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/25) 开发记录已同步：UI 线本地提交 `94b9359d51b36b95963b21f1e8263e382e186131`，共同基线 `ef78da4`，开发者侧 110 项 UI 自动化通过，Chrome 场景与截图见 `docs/ui-03/acceptance.md`；源码未推送，工单标记待独立验收与人工视觉确认，不合并业务分支或 `master`。
- Wiki 首页、路线图、开发日志和版本记录随本次文档提交更新；3B-1B 等待 UI-03 验收结果，未提前启动或执行第二次双线合并。

## 2026-12-07 · 第二次双线整合

- 业务验收提交 `18b7afc` 与 UI 验收提交 `94b9359` 自共同祖先 `ef78da4` 合并，唯一冲突为开发日志，双方原文保留。两条本地和 Gogs 功能分支共同基线为 `3bc59c30c6235ab89e7ae2df916d25c4151acd13`。
- 137 项 Django、49 项 Chrome 场景及 27 张旧表的保留检查通过。8001 与 8002 用独立副本完成并行登录、附件访问及 Cookie 隔离验证。65 个重点文件备份复核通过。
- UI-03 [#25](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/25) 与整合 [#38](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/38) 技术闭环。人工视觉 [#27](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/27) 和遗留 [#39](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/39)–[#42](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/42) 保持开放。正式稳定版本继续为 V0.2.2。[第二次整合报告](https://gogs.swut.cn/202401070931/accounting-training-platform/src/3bc59c30c6235ab89e7ae2df916d25c4151acd13/docs/v0.3.0-ui-round2-integration.md)

## 2026-12-07 · 3B-1B 动态凭证录入待独立验收

- 本地业务提交 `09dfa151b65661ace177cdfc0a6a3bab9f1633e2`。教师内部凭证服务使用账套快照、末级科目、精确金额和事务保存。区分未完成凭证及有效凭证，重放保护创建，修订号保护编辑。
- 152 项自动化及 49 项真实 Chrome 既有流程通过。两份隔离旧 SQLite 副本应用 `0006`，各保留 28 张既有数据表的原记录，完整性及外键检查通过。
- 报告位于业务工作树 `docs/v0.3.0-phase3b-1b-acceptance.md`。[#19](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/19) 保持开放，等待独立验收。两条远端功能分支的共同基线仍为 `3bc59c3`。

## 2026-12-07 · 3B-1B 独立验收不通过

- 固定提交 `09dfa15` 的独立验收发现 1 项高严重度的读取一致性缺陷：凭证表头与分录由两条语句分别读取，两次之间提交的写入会使服务返回旧有效表头配新草稿分录。数据库最终记录仍一致，但返回的凭证不能安全交给后续核算。
- 其余复验通过：152 项自动化、49 项 Chrome 原有流程、4 线程与 4 进程重放、同修订号并发编辑、故障回滚，以及两个隔离旧库的 `0006` 升级。
- [#19](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/19) 转待修复，要求以单次一致读取或与写入协调的锁/快照策略修复，并补独立连接交错读取回归。

## 2026-12-07 · 3B-1B-R1 并发读取修复待独立复验

- 业务工作树修复提交 `9ddc12573dc2fbeebc86caeb93309472a25dbc0f`。读取改为单条 `LEFT OUTER JOIN` 语句一次取出表头与按顺序的分录，表头与分录同处一个数据快照，不依赖数据库隔离级别或读锁；空草稿仍返回表头且无幻影分录。创建、修改与重放的响应共用同一装配函数，去掉对陈旧实例的 `refresh_from_db` 依赖。源码未推送。
- 新增 10 项专项测试，覆盖线程与独立进程 WAL 下 `ready → draft`、`draft → ready`、`ready → ready` 的交错读取。同一批测试在缺陷提交上 8 项失败。完整 162 项自动化测试通过。
- 用上一轮审计方原始脚本复验：幂等、并发、权限、回滚、快照冻结等 17 项前置检查通过，脚本末尾的 P1 断言不再成立。配置与迁移一致性检查通过，本轮无新增迁移。
- 报告位于业务工作树 `docs/v0.3.0-phase3b-1b-r1-repair.md`。[#19](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/19) 转待验收并保持开放。未启动 3B-1C，稳定版仍为 V0.2.2。

## 2026-12-08 · 3B-1B-R1 独立复验通过

- 固定审计提交 `9ddc12573dc2fbeebc86caeb93309472a25dbc0f`（树 `ea19cf1`），原缺陷提交 `09dfa15`（树 `3c6cc83`），两者分别用 `git archive` 导出独立副本并新建隔离库、附件与上传目录。修复副本三个文件的 Git 对象哈希与提交一致。
- 原 P1 在缺陷副本复现：表头为 `ready`、修订号 0、旧摘要，分录却是另一修订的单条借方 `9.01`；有效改有效的交错同样混合。修复副本在同一批交错下（分录语句执行前、表头语句执行前、有效改有效）均返回整套新修订；把同步点移到「语句已执行、结果行未取回」返回整套旧修订，说明一致性来自语句快照而非时序。
- 实际 SQL：缺陷版本读取需 4 条语句，修复版本为 2 条，凭证读取本身仅一条 `LEFT OUTER JOIN`，账套授权以子查询进入同一语句；返回后访问全部字段与分录不产生新语句。
- 十个并发场景（含 2 进程读 1 进程写 WAL、写入中途失败回滚、创建重放并发编辑）在默认日志模式与 WAL 模式各跑一遍全部一致，缺陷副本同批 9 项中 6 项撕裂。162 项自动化通过，失败 0、跳过 0；新增 10 项在缺陷副本 8 项失败。26 项边界安全与 37 条错误语义两版本一致，配置、迁移、完整性与外键检查通过，49 项 Chrome 证据复核为 49 PASS。
- 未发现阻塞性缺陷。报告位于 `E:/software/kuaiji/audit-3b1b-r1-9ddc125/3B-1B-R1-independent-recheck.md`。[#19](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/19) 保持开放，等待正式推送与关闭。未推送源码，未启动 3B-1C，未执行第三次双线整合。

## 2026-12-08 · 3B-1B-R1 发布与工单关闭

- 推送前核查：`feature/v0.3.0-resource-center` 工作树无跟踪改动，`9ddc125..95f44a4` 只含 `docs/development-log.md` 追加 8 行与新增 `docs/v0.3.0-phase3b-1b-r1-repair.md`，无业务源码改动、无凭据、无临时库与二进制文件。技术验收提交 `9ddc125`，发布提交 `95f44a4`。
- 以快进方式两次推送：`v030-resource-center → 本地主仓库`（`a59cd10..95f44a4`）、`本地主仓库 → Gogs`（`3bc59c3..95f44a4`）。未使用强制推送。回读远端提交 `95f44a4`、树 `09d3c955` 及关键文件 Blob 与本地一致。`master` 仍为 `e4d12c8`（V0.2.2），`feature/v0.3.0-ui` 仍为 `3bc59c3`。
- Gogs [#19](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/19) 已补发发布评论并关闭，标签保留「业务」，移除「待验收」。评论记录原缺陷、修复方案、独立验收结论、固定验收提交、最终远端提交、测试与并发证据，以及非 SQLite 数据库与长期并发压力未验证事项。

## 2026-12-10 · 3B-2A 动态明细账正式发布

- 基线与范围：第四次双线共同基线 `f5354ed`，已验收代码提交 `fae5f52`（树 `56fb61b`），当前 HEAD `3d3658f`（树 `14f22c9`）。I1、I2、I3 三阶段完整实现动态明细账服务层，未接入 HTTP 或页面，未开发总账、试算平衡或财务报表。
- 服务入口：`teaching.dynamic_ledgers.read_account_ledger`，仅授权教师读取自有账套，仅纳入当前 `ready` 凭证，实时派生不持久化过账，整数分精确计算。成功路径 4 条业务 SELECT，父级直接期初通过结构化 warnings 提示，超限或损坏数据整次拒绝。
- 容量常量：`MAX_LEDGER_VOUCHERS=2000`、`MAX_LEDGER_LINES=20000`、`MAX_LEDGER_ENTRIES=5000`、`MAX_LEDGER_RESPONSE_BYTES=8388608`（8 MiB）、`MAX_JOIN_ROWS=22000`。实际联合查询最多读取 22001 行（含哨兵）。
- 独立验收：外部目录 `E:/software/kuaiji/audit-3b2a-fae5f52/`，29 份证据路径唯一、无缺失、SHA-256 全部一致；338 项全量自动化测试、134 项明细账专项测试、247 项独立探针断言通过。历史证据 I1 原始 6 份、I1 最终 7 份、I2 9 份、I3 12 份，合计 34 份；加独立验收 29 份共 63 条清单记录全部校验通过。
- 发布前补充核查：SQLite 金额精度边界（0.005/100.001/100.005/100.009）ORM 读取无精度损失；8 MiB 容量边界精确验证（8388608 通过、8388609 拒绝）；`default=str` 登记为后续 HTTP 接入阶段技术债。
- 归档：[独立验收报告](3B-2A-independent-acceptance.md)、[证据清单副本](3B-2A-evidence-manifest.sha256)、[发布记录](3B-2A-release.md)。产品源码 Blob 与 `fae5f52` 保持一致，`dynamic_ledgers.py` Blob `1962e82`，`test_dynamic_ledgers.py` Blob `7c1243d`。
- 正式发布：发布提交 `513f17034f7b66bbc98f3085a98d8011ebc4d073`（树 `78411bd23d6f1d080a696ddd0f13ae0f4161319b`），父提交 `3d3658f`。已普通快进推送 `feature/v0.3.0-resource-center`（`12968fa..513f170`）并回读一致。`master` 保持 `e4d12c8`（V0.2.2），UI 分支保持 `f5354ed`。
- 工单：[#21](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/21) 追加 3B-2A 阶段完成评论。工单当前为关闭状态，尝试重新打开失败，需人工处理。3B-2B 总账及试算平衡待启动。
- 遗留风险：8 MiB 严格理论上界尚未证明；`default=str` 防御性类型检查；SQLite 之外的数据库兼容性；SQLite 原始存储精度异常检测边界；HTTP 实际响应字节及权限接线；长期并发及正式部署验证；持久化过账、冲销、结账与历史快照。
- 边界：本轮为第五轮业务开发，仅发布动态明细账服务层。不修改产品源码、不启动新的功能开发、不更新 master、不推送 UI 分支。正式发布提交仅包含文档归档，产品源码与 `fae5f52` 保持一致。
- UI-04（历史成绩与错题记录视觉改造）本地提交 `0865521`，含五个模板与 `student_navigation.html`、`practice.css` 调整，137 项自动化通过，报告 `docs/ui-04/acceptance.md`。该线无独立工单，按「避免重复建单」登记在后续 UI 改造 [#26](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/26)，标记待验收并保持开放。UI 源码未推送、UI 工作树未改动。
- 3B-1C 保持待启动，未执行第三次双线整合。

## 2026-12-08 · UI-04-R1 独立复验通过并推送

- UI-04 视觉改造审计固定提交 `08655215573aca5e094d05e961dd0337da9112ce`（基线 `3bc59c3`）判为有条件通过，发现 D1 知识点解析丢失、D2 分组误导、D3 教师试评分页样式退化三项中级缺陷与四项低级/观察项。修复提交 `3d04e22c2bcb17c1a59e7c9013d3815af3ee798e`，文档提交 `00341439c0f77a49324104e7bc5b8c82eed39545`。
- 修复范围限于 8 个展示层文件：`grading_details.html` 改为逐项渲染解析并去掉 `regroup`，新增作用域限定的 `grading_details.css` 供成绩详情、错题详情与教师评分测试三个调用点共用，删除无业务依据的 90/60 分档与零满分判定，空业务文本与 `aria-label` 兜底。Python 视图、模型、迁移、评分算法、权限与自动保存零改动。
- 独立复验：审计自建断言 163 项通过 162 项，唯一失败项为 D2 低级别残留（满分记录下科目汇总文本与凭证文本相同时被并入上一分段，评分对象留空）；开发方 18 项专项断言通过；137 项自动化测试通过；真实 Chrome 90 项断言通过；六个公共页面与基线逐像素差异 0；B01 分岗七项检查通过；真实浏览器双标签页冲突复现 409。
- 已正常（非强制）推送 `feature/v0.3.0-ui`：`v030-resource-center → 本地主仓库`、`本地主仓库 → Gogs` 两次快进，范围 `3bc59c3..0034143`。回读远端提交 `0034143`、树 `2bd5599` 与本地一致。`master` 仍为 `e4d12c8`，业务分支仍为 `95f44a4`。
- [#26](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/26) 已补发 UI-04 阶段完成评论（逐项结论、验证结果、D2 残留、教师绿色徽章观察项、四项后端需求），标签保留「UI」「待验收」，工单保持开放供后续 UI 任务跟踪；人工视觉确认继续由 [#27](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/27) 跟踪，未重复建单。

## 2026-12-08 · 第三次双线整合发布

- 业务发布提交 `95f44a4f8b19b82fdb03770b37ca3dded4ad3b68`（3B-1B 动态凭证与并发读取一致性修复）与 UI 固定验收提交 `00341439c0f77a49324104e7bc5b8c82eed39545`（UI-04 与 UI-04-R1）自共同基线 `3bc59c3` 合并。整合分支 `integration/v0.3.0-round3`，工作树 `v030-integration-03`，`--no-ff` 保留两条开发线完整历史，整合合并提交 `ed79e4bfa602a86ad820b63ad078a908b7a9ab45`。
- 双方共同修改的文件只有 `docs/development-log.md`，冲突为双方在同一位置追加条目，按日期顺序保留双方全部内容，未使用 `ours`/`theirs` 整体取舍。业务源码与展示层文件无交集。
- 全量 162 项自动化测试通过（失败 0、跳过 0），与预计基线一致；UI-04 未新增 Django 用例。动态凭证并发专项 10 项、UI-04-R1 展示断言 18 项、独立审计关键断言 73 项（72 通过，唯一失败为已登记 D2 残留）、B01 分岗 7 项、数据库级权限与隔离 24 项全部通过。配置、迁移一致性、JS 语法与 `git diff --check` 正常。
- 真实 Chrome 覆盖 23 个页面 × 1920/1366/390 三视口，61 张截图、304 项断言、失败 0；双标签页版本冲突在真实浏览器复现 409 并显示明确提示，本标签页输入保留。共享模板兼容性以同一隔离库并行运行业务分支对照，10 个共有页面逐像素差异全部为 0。
- 数据库：全新隔离库迁移 31 张表并应用 `0006`；`v030-dev-env/ui` 旧库副本由 28 表 / 22 条迁移升级为 31 表 / 24 条迁移，16 张非空旧表数据全部保留，`auth_permission` 96 → 108 为新增模型权限；完整性 `ok`、外键违规 0。正式库与两条线的开发库未执行迁移或测试写入。
- 发布提交 `e123c4e587235af094158d6b6fee50471ed0ff10`（树 `b7145b9812878dcb95664333c87a914ba0044539`）以快进方式推送两条功能分支并回读四个引用统一；`master` 保持 `e4d12c8`（V0.2.2）。两条工作树的未跟踪证据（33 / 13 个文件）在快进后保持原状。
- [#43](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/43) 已建立并关闭；[#26](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/26) 保留 UI-04 阶段完成记录并继续开放；人工视觉由 [#27](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/27) 跟踪。3B-1C 与 UI-05 未启动。

## 2026-12-08 · 3B-1C 草稿及数据保护待独立验收

- 基线为第三次整合发布提交 `e123c4e`（合并提交 `ed79e4b`）。本轮为服务层交付，不新增浏览器录入入口；多标签页与断网恢复按 V0.2.2 的客户端本地草稿方案定位，服务端只提供自动保存、冲突载荷、最新版本读取、幂等重放与放弃草稿的契约。
- 服务器每个凭证只保留一份草稿，沿用 `draft`/`ready` 状态，不新建草稿表，避免两套状态与两套校验。迁移 `0007_dynamicvoucher_session_id` 新增可空 `session_id`，记录最近写入的编辑会话，只用于冲突归因与草稿归属，不参与授权。
- 新增 `save_draft` 自动保存入口：未完成、缺行与暂时不平衡的草稿原样回显，空草稿无幻影分录，不会把草稿升级为有效凭证，也不会把已校验凭证静默退回。冲突改为 `VoucherConflict` 并携带服务器当前完整版本；重放按内容指纹幂等确认。补齐 `reopen_voucher` 与 `discard_draft`，放弃后编号释放、分录级联删除、重复放弃安全。
- 183 项自动化通过（原 162 项 + 自动保存 15 项 + 生命周期 6 项）。保存与读取仍为单条 `LEFT OUTER JOIN`，3B-1B-R1 的 10 项读取一致性专项继续通过。隔离 SQLite 库验证 `0006 → 0007` 升级逐列保留既有凭证，完整性 `ok`、外键违规 0，升级后读取与编辑正常。
- 未改动任何展示层文件，仍以真实 Chrome 回归既有页面：22 个页面 × 三视口 58 张截图、262 项断言、失败 0。A01 自动保存状态转「已保存」且刷新后服务器版本保留该输入；双标签页冲突显示明确提示、本标签输入不丢失，恢复态差异面板逐条列出本机与服务器不同值并锁定表单；B01 分岗四步、教师试评分与 UI-04 页面全部通过。`/tasks/1/payment/` 对 A01 返回 404 为基线 `e123c4e` 既有现象，回归条目改用 `/tasks/7/payment/`。
- 报告位于业务工作树 `docs/v0.3.0-phase3b-1c-acceptance.md`，提交 `3c76abb`（实现与测试）、`4d05b7c`（文档）、`2bc4cc1`（浏览器回归证据）、`a9e722c`（F05 服务契约与 F06 数据保护章节）、`cccdebf`（措辞修正，当前 HEAD）。[#20](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/20) 转待验收并保持开放。源码未推送，`master` 仍为 `e4d12c8`（V0.2.2）。

## 2026-12-08 · 3B-1C 独立验收通过

- 固定审计提交：功能提交 `3c76abb5b4263d0981450ea622ec1501fb1aa9a4`，验收快照 `4d05b7c`，审计期间 HEAD `cccdebf`（后三个提交为纯文档，`dynamic_vouchers.py` `6c5411e`、`models.py` `ed7bb1e`、`0007` `5718174` 与 `git archive` 副本逐文件哈希一致）。基线 `e123c4e`，合并提交 `ed79e4b`。独立副本、四个隔离库（默认日志、WAL、0006 历史库、浏览器副本）与证据目录均在 `audit-3b1c-4d05b7c`，未覆盖既有审计证据。
- 源码范围：业务源码 6 个文件 +678/−14（含 `docs/` 两个文件共 8 个文件 +875/−14），仅 `models.py` 加可空 `session_id`、新增迁移 `0007`、`dynamic_vouchers.py` 新增草稿与生命周期入口、两个新测试文件、`test_dynamic_vouchers.py` 只改迁移目标一处。断言未删除或弱化；评分算法、A01/B01、权限与展示层未改动。
- 自动化：183 项通过（失败 0、跳过 0），基线代码实测 `Found 162 test(s)` 通过，差额 21 项为新增；新增 21 项与 3B-1B-R1 的 10 项读取一致性单独执行全部通过。Django 检查、`makemigrations --check`、未应用迁移 0、四个库完整性与外键全部通过。
- 审计方独立构造 191 项检查全部通过：草稿保存 43（65536 字节边界、120 汉字、30/31 行、14 类非法输入均具名字段拒绝且无静默丢弃）、修订号与幂等 28、多会话与权限 29（9 条越权全拒且不携带 `current`）、生命周期 25、并发 20（1189 次交错读取全落在 7 个真实提交版本内）、跨进程 WAL 7、锁竞争 6（重试成功与重试耗尽两条分支）、实际 SQL 15（凭证读取仍单条 `LEFT OUTER JOIN`，`session_id` 与分录同语句）、迁移 18（0006→0007→0006→0007 逐字段一致）。
- 真实 Chrome 27 项断言、17 张截图、三视口失败 0：A01 自动保存 `200 saved rev 1`、陈旧 `409 conflict`、重放 `200 rev 1` 不推进，第二标签页载入同一修订可继续保存，教师试评分真实提交生成明细，历史与错题无溢出。
- 非阻塞缺口 2 项：放弃草稿后同 `request_key` 同内容的创建请求会新建一条修订号 0 的草稿（中等，建议 3B-2 前决定是否留墓碑）；`update_voucher(ready=False)` 默认 `allow_downgrade=True`，可绕过显式退回（低，当前无视图或路由调用）。
- 未验证：非 SQLite 数据库、长时间并发压力、客户端防抖与断网恢复、部署库上的 0007 迁移，均不阻塞。报告位于 `E:/software/kuaiji/audit-3b1c-4d05b7c/3B-1C-independent-acceptance.md`。[#20](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/20) 已发验收评论（#issuecomment-64）并保持开放，等待正式发布。源码未推送，未启动 3B-2，未执行第四次双线整合。

## 2026-12-08 · 3B-1C 发布

- 发布前核查：`feature/v0.3.0-resource-center` 工作树只有既有未跟踪证据（`.handoff-backup-3B-1A-R1/`、`.workbuddy-ai/`），HEAD `cccdebf`，`e123c4e..cccdebf` 共 5 个提交。`3c76abb` 是唯一业务提交（6 个文件 +678/−14），`4d05b7c`、`2bc4cc1`、`a9e722c`、`cccdebf` 只改 `docs/`，不存在未经复验的业务源码改动。
- 源码 Blob 复核：`dynamic_vouchers.py` `6c5411e`、`models.py` `ed7bb1e`、`0007` `5718174`、`test_voucher_autosave.py` `8b399b0`、`test_voucher_lifecycle.py` `0d65986`、`test_dynamic_vouchers.py` `92f330a`，与验收报告固定值逐项一致。待推送内容不含凭据、临时数据库、正式业务数据或无关文件。
- 发布门禁：在 `git archive cccdebf` 的独立副本上重跑全量回归，`Found 183 test(s)`、183 项通过、0 失败 0 跳过（72.7 s）；基线 162 项、迁移 `0007` 三向验证与 191 项审计检查结论沿用验收报告，阻塞性缺陷 0 项。
- 发布：`git push origin feature/v0.3.0-resource-center` 快进 `e123c4e..cccdebf`，未使用强制推送。远端 `refs/heads/feature/v0.3.0-resource-center` = `cccdebf3113114799a156c0155402823d14ea2c6`，六个关键源码 Blob 回读一致；`master` 保持 `e4d12c8`，`feature/v0.3.0-ui` 保持 `e123c4e`，UI 工作树未触碰。
- [#20](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/20) 已发发布评论（#issuecomment-65）并关闭，记录固定审计提交、最终发布提交、162/183 测试结果、21 项新增、独立验收结论、真实 Chrome 27 项断言、迁移 0007 验证、2 项非阻塞遗留与 4 项未验证事项。3B-2 与第四次双线整合均未启动。

## 2026-12-08 · 3B-1C 复验（审计侧第二轮）

- 固定审计 SHA `cccdebf3113114799a156c0155402823d14ea2c6`（基线 `e123c4e`）。`git archive` 只读副本 + 独立 SQLite 库 + 开发库副本另起 `127.0.0.1:8009`，未改业务源码、UI 工作树与正式库。提交链五个提交逐一核对：`3c76abb` 为唯一源码提交，`4d05b7c`／`2bc4cc1`／`a9e722c`／`cccdebf` 只改 `docs/`，**`a9e722c` 不含源码改动**，展示层改动为空。
- 自动化 183 项通过（91.6 s）；`check`、`makemigrations --check` 干净；已迁移库 `migrate --plan` 无待应用项。离线专项 284 项断言全通过（服务契约与风险 266：草稿 43、修订号 28、会话与权限 29、生命周期 25、并发 20、跨进程 7、锁竞争 5、SQL 15、契约 56、核心风险 38；迁移专项 18），覆盖七种用法、错误表逐行、64 KB／30 行、`Decimal` 精度、答案隔离、单语句读取与删除后重放、跨会话归因、陈旧覆盖、状态机绕过、三类竞争、完整恢复、事务回滚。
- 迁移 `0007` 在独立库完成 `0006 → 0007 → 0006 → 0007`，历史 4 张凭证 8 条分录逐字段一致、`session_id` 为空、完整性与外键通过。“`migrate --plan` 仍有 `0007`”来自运行库未迁移（业务开发库停在 `0004`），不是配置差异。
- 真实 Chrome：22 页 × 三视口 + 6 张流程截图 = 72 张、289 项断言失败 0。A01 自动保存与刷新恢复、双标签页冲突（输入不丢、恢复态差异 2 条、具名字段锁定）、B01 四步 25 项（含越权、错误回执、重复付款幂等）、成绩详情 18 行／18 解析／18 徽章／3 标签／0 行归属不明、错题详情 3 行 3 标签。
- 两处测试修正独立核对：错题详情扣分项下限 4→3 与真实载荷（3 条 `reason`）一致，不是降低标准；`/tasks/7/payment/` 归属正确（B01 团队任务、team 1），`/tasks/1/payment/` 基线同样 404。
- 低级遗留 3 项：`update_voucher(ready=False)` 仍可静默降级（无 HTTP 入口，建议默认 `allow_downgrade=False`）；放弃后同一 `request_key` 可重新创建（新 id，不恢复旧数据）；开发方成绩详情解析断言下限 6 而实际 18。未验证：PostgreSQL、长时间压测、真实断网与崩溃恢复、部署库迁移。
- 报告位于 `E:/software/kuaiji/audit-3b1c-cccdebf/evidence/3B-1C-acceptance-report.md`。[#20](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/20) 已发复验评论（#issuecomment-67）。工单此前已因发布关闭、分支已在 origin 为 `cccdebf`，本轮未改状态、未再推送源码，3B-2 与第四次双线整合未启动。

## 2026-12-08 · 3B-1C-R1 草稿生命周期安全修复待独立复验

- 基线为 3B-1C 发布提交 `cccdebf`。修复提交 `77ce036b210001521ef594d0046569874584a1dd`，分支 `feature/v0.3.0-resource-center`，源码未推送。原 3B-1C 发布记录与发布提交保持不变。
- D1 已放弃请求键复活：新增轻量墓碑表 `teaching.DiscardedVoucherRequest`（迁移 `0008`），只存账套、请求键、创建内容指纹与放弃时间，不保存被放弃草稿的编号、摘要、业务、原始凭证、金额与分录。墓碑写入与凭证（含分录）删除在 `write_voucher` 同一事务内，只有真正删掉草稿才写，留痕失败整体回滚；作用域 `(book, request_key)` 唯一，与既有幂等约束一致。旧键再次到达抛 `VoucherDiscarded`（`request_key` / `voucher_discarded`，带 `same_content` 与 `discarded_at`）；墓碑不占编号，编号可被使用新请求键的合法新草稿复用；重复放弃幂等。本轮不设自动清理，避免早于客户端重试窗口的清理让缺陷重新成立。
- D2 有效凭证静默降级：`update_voucher` 的 `allow_downgrade` 默认值改为 `False`，已校验凭证收到 `ready=False` 抛 `VoucherLocked`；显式退回只保留 `reopen_voucher`。仓库内该函数无视图、路由或管理命令调用方。
- 缺陷复现：在 `cccdebf` 副本上用公开服务函数复现两项缺陷，修复后同脚本分别得到 `VoucherDiscarded`（账套内 0 凭证 0 分录）与 `VoucherLocked`（仍 `ready`/rev 0）。
- 新增 18 项专项测试：同键同内容/不同内容重放、编号复用、重复放弃、墓碑写入失败回滚、放弃与旧创建并发、双线程重放、跨进程重启重放、跨账套跨用户隔离、降级拒绝、显式退回、陈旧退回、单语句读取、分录完整性。全量 **201 项通过**（原 183 + 新增 18），3B-1B-R1 的 10 项读取一致性继续通过。
- 迁移 `0008` 在隔离库验证全新初始化、`0007 → 0008`、`0008 → 0007` 回退与再升级：4 凭证 / 6 分录逐字段不变，`integrity_check` = ok、外键违规 0，16 项比对全部通过。`check`、`makemigrations --check`、`git diff --check` 干净。
- 兼容性：三处依赖默认降级的读取一致性测试改为「显式退回 + 草稿保存」两步，修订号相应 +1，单语句与整版本断言原样保留；`test_dynamic_vouchers.py` 的迁移目标由写死 `0007` 改为迁移图叶子节点。`allow_downgrade=True` 保留为无调用方的兼容面，建议后续清理。
- 报告位于业务工作树 `docs/v0.3.0-phase3b-1c-r1-repair.md`。[#44](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/44) 转待验收并保持开放。未启动 3B-2，未执行第四次双线整合，`master` 与 UI 工作树未改动。

## 2026-12-08 · 3B-1C-R1 独立复验通过

- 固定修复提交 `77ce036b210001521ef594d0046569874584a1dd`（树 `5b21e09`），缺陷提交 `cccdebf`，复验时 HEAD `0b90ba8`（`3d46549`、`0b90ba8` 仅改 `docs/`，+225/−0）。源码 Blob：`dynamic_vouchers.py` `7998cb4`、`models.py` `6313542`、`0008` `b461449`、`test_voucher_discard_guard.py` `d313377`。源码范围 7 个文件 +596/−40，无视图、路由、模板、CSS、JS 改动。
- 独立副本 `audit-3b1c-r1-77ce036`（`before/` = `cccdebf` 导出，`after/` = `77ce036` 导出），四个隔离库；此前 3B-1C 的 97 个证据文件按清单复核 97/97 一致。
- D1：缺陷提交上七条重放路径全部复现弃稿复活（含 `create_voucher(ready=True)` 直接重建有效凭证、全新进程重放），修复提交上全部 `VoucherDiscarded` 且事后 0 凭证；库中 58 条墓碑键逐一重放结果集合 `{VoucherDiscarded}`。异常契约 `request_key` / `voucher_discarded` / `same_content` / `discarded_at` 实测，`same_content` 比较原始创建指纹。
- 墓碑与事务 23 项：唯一约束、跨账套隔离、不存会计数据、不占编号、`BEGIN IMMEDIATE` 单事务（删分录→删凭证→写墓碑→`COMMIT`）、注入写入失败整体回滚、删除失败无多余墓碑、重复放弃幂等、无清理路径、账套 `PROTECT`。
- D2：缺陷仅在 `update_voucher` 默认值（`save_draft` 当时已受保护）。修复后普通修改与自动保存均 `VoucherLocked`，显式退回保留全部内容，陈旧退回 `VoucherConflict`，重复退回幂等，退回后可继续编辑；`allow_downgrade=True` 业务调用点为 0，属技术债。
- 并发 16 项：放弃与重放两种事务顺序、12 轮竞争每轮留 1 条墓碑且 0 凭证、双线程重放全拒、放弃 vs 保存无半成品、退回 vs 校验保存恰一方生效、交错读取全在真实提交版本内、读取仍单条 `LEFT OUTER JOIN`。
- 迁移 18 项：真实 0007 库（2 凭证 7 分录带 `session_id`）升级逐字段不变；表结构、唯一约束、外键、完整性正确；回退 0007 只删表；再升级墓碑为空，实测同一请求键重新可用 —— 回退丢失墓碑历史登记为风险，正式环境回退前须备份并回灌。
- 测试：修复提交 201 项（48.0 s，0 失败 0 跳过）、缺陷提交 183 项、新增 18 项与既有 52 项单独执行均通过；原 183 项仅 3 个测试文件适配，断言数 80→80 / 32→33 / 13→15，无 skip 与删除，中间退回版本纳入合法快照。
- 浏览器：动态凭证无视图与路由入口；此前 289 项断言 / 72 张截图属 `cccdebf` 证据，本轮未重跑也不标注为本轮结果。
- 报告 `E:/software/kuaiji/audit-3b1c-r1-77ce036/3B-1C-R1-independent-recheck.md`。[#44](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/44) 已发复验评论（#issuecomment-71）并保持开放，#20 保持关闭。源码未推送，`master` 仍 `e4d12c8`，UI 工作树仍 `e123c4e`，3B-2 未启动。

## 2026-12-08 · UI-05 A01 凭证录入工作台视觉改造

- 从第三次整合合并提交 `ed79e4b`（树 `8b4255a`）接手，UI 线 HEAD `e123c4e`。A01 有两个入口：自主实训 `/practice/<pk>/edit/`（带自动保存）与班级任务 `/tasks/<id>/vouchers/`（无自动保存），两者共用 `basic_accounting/voucher_fields.html`；`report_content.html` 另被成绩详情页复用，本轮未改。
- 两页改为七段工作台：224px 深色导航（含三笔业务锚点）、48px 工具栏、期初与评分口径汇总条、草稿状态条、原始凭证与借贷分录并排的业务卡片、贴底合计与提交条、口径脚注。控件 28px、圆角 4px、金额右对齐并使用等宽数字。
- 新增 `voucher_workspace.css` 与 `voucher_workspace.js`，全部限定在 `.a01-workbench` 作用域：只读表单值计算每笔借贷差额与页内合计、补 `aria-invalid`；未改 `autosave.js`、视图、表单、模型、迁移、评分与权限。后端不存在的日期字段与分录增删接口未伪造，改为侧栏锚点切换三笔业务。
- 表单载荷字段名与顺序不变，改造前的本机草稿仍可按索引恢复。学生侧公共导航只做加法，七个复用页面逐像素差异 0。
- 162 项自动化测试通过（44.1s）；真实 Chrome 79 项断言 0 失败、31 张截图，覆盖三视口、必填与借贷不平错误态、自动保存、保存失败与重试、刷新恢复、双标签页冲突与恢复、提交评分、错题跳转、新开始、班级任务保存与 B01 回归。
- 提交 `a7c91a0` `style(accounting): redesign A01 voucher workspace`，**未推送**；`master` 仍 `e4d12c8`，业务工作树与正式库未动。新建专项工单 #45 并关联 #26，验收记录 `v030-ui/docs/ui-05/acceptance.md`（含 45 张前后截图与可重复执行的 `capture.mjs`）。

## 2026-12-09 · UI-05 独立验收（A01 凭证录入工作台）

- 固定审计基线 `ebf0cb9`（树 `7139fab`，含改造提交 `a7c91a0` 与文档证据提交），共同基线 `e123c4e`。用 `git archive` 导出 `baseline/` 与 `source/` 到 `audit-ui-05-ebf0cb9`，配自建 `audit_settings.py`、两套独立 SQLite 库、独立媒体与上传目录、端口 8010/8011；未触碰正式库、业务库与 UI 开发库。审计结束后被审计工作树 HEAD 与未跟踪文件原状，重新导出与 `source/` `diff -r` 为 0 行。
- 修改范围复核：仅 6 个展示层文件 `+486/−53`（两个入口模板、共用分录片段、新增 CSS/JS、公共导航），无 Python、模型、迁移、评分、权限、`autosave.js`、B01 改动。新增 `voucher_workspace.js` 经八项检查确认：不修改字段值、不拦截提交、不改保存请求、不调自动保存接口、不改修订号、不干扰冲突、无未转义注入、无重复绑定。
- 表单契约与基线逐项一致：自主实训 17 字段、班级任务 18 字段，字段名与顺序、CSRF、`revision`、`draft_version`、按钮 `name/value`、`novalidate`、提交地址、`data-storage-key` 全部相同；提交载荷不含任何派生字段。权限矩阵：他人任务/练习 404、教师访问学生练习 403、未登录 302、他人自动保存 404。
- 发现 1 项需业务确认的行为变化：按钮 DOM 顺序由「提交,保存」改为「保存,提交」，Enter 隐式提交因此从「提交评分」变为「保存」，自主实训下 Enter 还会跳回实训中心（基线 `submitter=submit`，最终 `submitter=save`）。另有 3 项低风险记录：班级任务入口「自主实训」不再标 `aria-current`（有意修正）、非法金额随本机草稿静默恢复导致持续 400（`autosave.js` 既有行为）、`0/0` 显示平衡与 `600.255` 显示 `600.25` 的展示口径。
- 证据：最终提交 215 项断言、基线 23 项断言，合计 238 项 0 失败，86 张截图；162 项全量测试通过（43.8 s）；金额专项 16 组输入 + 多笔抵消；自动保存八态中 `invalid` 由接口 400、`conflict` 与 `completed` 由接口 409 真实触发；多标签页与历史草稿 11 项含改造前旧草稿（裸 storage-key）恢复与恢复后差额重算；三视口两入口无溢出无裁切、390px 贴底条不遮挡；13 组既有页面逐像素差异 0；B01 五项流程测试通过且两页 0 差异。
- 结论：通过，无阻塞性缺陷。报告 `E:/software/kuaiji/audit-ui-05-ebf0cb9/UI-05-independent-acceptance.md`，证据清单 `evidence/SHA256SUMS.txt`。[#45](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/45) 已发验收评论并保持开放等待发布收尾。源码未推送，`master` 仍 `e4d12c8`，未启动 UI-06。

## 2026-12-09 · 3B-1C-R1 发布收尾

- 发布前核查：本地业务分支 `feature/v0.3.0-resource-center` HEAD `0b90ba8`，Gogs 同名分支此前停在 `e123c4e`（`cccdebf` 未单独推送），`cccdebf` 与 `77ce036` 均为 HEAD 祖先，本地领先 3 个提交、落后 0。`77ce036..0b90ba8` 只有 `docs/development-log.md` 与 `docs/v0.3.0-phase3b-1c-r1-repair.md` 两个文档文件 +225/−0，无源码改动。
- 源码一致性：`git diff 77ce036 HEAD -- teaching/` 为空；关键 Blob 与验收记录逐项相符 —— `dynamic_vouchers.py` `7998cb4`、`models.py` `6313542`、`0008_discardedvoucherrequest.py` `b461449`、`test_voucher_discard_guard.py` `d313377`。待推送 9 个文件全部为文档或 `teaching/` 下的源码与测试，凭据、数据库、临时文件 0 项。
- 发布门禁复跑：`manage.py test` 201 项通过（49.6 s，0 失败 0 跳过），`git diff --check` 通过，业务库 `db.sqlite3` 仍为空文件（`e3b0c442…`），未对正式数据库执行迁移。
- 推送：`cccdebf..0b90ba8` 由业务工作树快进推送至本地主仓库，主仓库再快进推送 Gogs（`e123c4e..0b90ba8`），全程未使用强制推送。回读远端 `feature/v0.3.0-resource-center` = `0b90ba8592b519250635ccc4f4c22ecbec119d4d`，提交树 `5d98c40839330eb48805b9b4b67cec5c8988c975` 与本地一致，四个关键 Blob 逐一相符。`master` 保持 `e4d12c8`，`feature/v0.3.0-ui` 远端保持 `e123c4e`，UI 工作树未改动。
- 证据保护：`phase3b1a` 至 `phase3b1c-r1` 六个证据目录（149 / 1177 / 888 / 16 / 102 / 401 个文件）与 `.handoff-backup-3B-1A-R1` 原状保留，本轮未清理、未改写。289 项 Chrome 断言与 72 张截图属 `cccdebf` 历史证据，本轮未重跑，不计入本轮结论。
- 工单：[#44](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/44) 已发发布收尾评论并关闭，[#20](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/20) 保持关闭。
- 遗留风险登记入开发计划与运维规范：`0008` 回退会删除墓碑历史；回退前须暂停相关写入并备份墓碑表；再升级后恢复墓碑并验证旧请求仍被拒绝，方可恢复服务；凭证放弃统一走 `discard_draft`；3B-2A 开发前移除无生产调用方的 `allow_downgrade=True` 并完成专项回归；不得随意清理墓碑历史；非 SQLite 数据库、长期并发与容量压力留待后续专项验证。
- 第四轮后端开发完成，本轮未修改任何已验收业务源码。3B-2 未启动，第四次双线整合保持待启动，等待 UI-05 发布收尾（其独立验收已于 2026-12-09 记录通过）。[3B-1C-R1 专项报告](https://gogs.swut.cn/202401070931/accounting-training-platform/src/0b90ba8592b519250635ccc4f4c22ecbec119d4d/docs/v0.3.0-phase3b-1c-r1-repair.md)

## 2026-12-09 · UI-05-R1 凭证工作台交互与金额展示专项修复

- 起点 `ebf0cb9`（UI-05 独立验收提交），共同基线 `e123c4e`。针对验收报告的三条阻断项：D1 Enter 隐式提交由「提交」变成「保存」；D2 空白态合计显示 `0.00` 且标为已平衡、非法金额静默计入 0；D3 `Number()` + `toFixed(2)` 与服务端 `DecimalField` 契约不一致。另修复审计证据 D4：两组「空白/已填」截图 SHA256 相同。
- D1 只把提交按钮移回 DOM 首位，视觉主次改由 CSS 表达，未加全局键盘监听、未模拟点击、未改 `autosave.js` 与后端视图。D2/D3 重写展示层解析：全角数字转半角后按与 `DecimalValidator` 等价的规则判定，结果统一折算为整数分值，合计与差额全程整数运算，不做舍入；解析失败既不进入合计也不显示 `0.00`，合计与差额显示 `—`。分录级 7 态、合计级 6 态（含整体差额为 0 但单笔不平的 `offset`）。
- 修改范围 `4 files changed, 276 insertions(+), 55 deletions(-)`：两个入口模板、`voucher_workspace.css`、`voucher_workspace.js`。未改 `.py`、模型、迁移、评分、权限、`autosave.js`、业务工作树与正式库。提交载荷键集合与修复前一致（自主实训 17 项、班级任务 18 项）。
- 服务端契约实测 29 条（17 合法 / 12 非法）：接受 `+600`、`" 600 "`、`600.`、`.5`、`1e3`、`1_000`、全角 `６００`；拒绝 `1,234.50`、`6 00`、`600.255`、`0`、`-600`、`" "`、`100000000`。金额专项 20/20 通过，含与服务端逐条判定一致与「非法金额时合计显示不可用」新增断言。
- Enter 三树对照：基线 `submit`、缺陷 `a7c91a0` `save`、修复 `submit`；两入口 Tab 焦点顺序三树完全相同，说明按钮回位未改变键盘路径。
- 真实 Chrome：两入口 × 三视口 × 空白/已填/长摘要/非法/焦点 + 抵消态共 32 张截图 0 失败，无横向溢出与裁切；自动保存八态全部真实构造（`invalid` 由接口 400、`conflict` 与 `completed` 由 409 触发），补齐 UI-05 遗留的 `completed` 截图；冲突 → 加载服务器草稿 → `recovery` → 保留服务器草稿，以及「用本机草稿继续」两条路径均通过；B01 分配 → 制单 → 出纳提前被拒 → 审核退回 → 补充重提 → 审核通过 → 出纳付款（借应付 1200.00 / 贷银行 1200.00，余额 0.00 / 3800.00）→ 教师通过，15 项断言通过。
- D4 修正：审计脚本直接赋值未派发 `input` 事件导致「已填」与「空白」渲染相同；本轮用真实键盘输入重采，四组 SHA256 全部不同，并附 97 个文件（截图 90 张、证据 JSON 7 个）的校验清单，`sha256sum -c` 全部 OK。原始审计目录 `audit-ui-05-ebf0cb9/` 全程只读。
- 13 个既有页面与基线树逐像素差异 0（像素回归前把修复库还原为与基线同源副本，避免浏览器实测产生的账套状态造成内容差异）。162 项自动化通过（45.074 s），`check`、`makemigrations --check`、`node --check`、`git diff --check` 通过。
- 提交 `b4d4debdc4f1db126777ecbc857a5a530a8a9c2e` 与证据提交 `76009e4`，**未推送**；`master` 未动，业务工作树与正式库未动。报告 `v030-ui/docs/ui-05-r1/acceptance.md`。[#45](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/45) 已发 R1 评论（#issuecomment-77）、标签改为「UI」+「待验收」并保持开放，等待独立复验。未启动 UI-06，未执行第四次双线整合。

## 2026-12-09 · UI-05-R1 独立复验通过

- 修复提交 `b4d4deb` 独立复验通过，无阻塞缺陷；原 UI-05「通过」结论保持准确。复验覆盖四项修复：Enter 提交语义、空白平衡、合计口径、非法输入合计。
- 三树（`e123c4e`/`ebf0cb9`/`b4d4deb`）各自导出，独立库与端口隔离；真实 Chrome 689 项断言（修复树 550、基线 48、缺陷树 35 项按预期复现），89 张截图。
- 服务端 70 例金额契约与展示层逐条比对，65 例一致、5 例展示层更严格（下划线位置、阿拉伯-印度与天城文数字），如实记录不作等价表述。
- 自动保存八态含真实双标签冲突与两种恢复、班级任务闭环、B01 九步流程（重复付款不产生第二笔账务）全部通过；162 项自动化通过（44.485 s）。
- 遗留：展示层 5 处口径更严格；开发方 F04 证据缺 4 张抵消态、长摘要仅视口截图、双标签截图重复，本次已独立补齐。#27 保持开放，#45 保持开放等待发布。

## 2026-12-09 · UI-05-R1 发布收尾

- 发布前现场复核与阶段一一致：UI HEAD `07e4d3b`，业务 `0b90ba8`，`master` `e4d12c8`；两树无已跟踪改动，未跟踪项仍为 UI 的 `.workbuddy-ai/`、`docs/ui-01/`、`docs/ui-02/` 与业务的 `.handoff-backup-3B-1A-R1/`、`.workbuddy-ai/`。四个核心 Blob 与阶段一记录相同（`a2d2e34` / `711c217` / `7fe70af` / `de3fc47`）。
- 远端身份核实：`origin` 指向本地主仓库，不能代表 Gogs。推送前后各用两条独立通道读取真实 Gogs —— 网页提交页与直连 `https://gogs.swut.cn/202401070931/accounting-training-platform.git` 的 `git ls-remote`。发布前读数 `feature/v0.3.0-ui` `e123c4e`、业务 `0b90ba8`、`master` `e4d12c8`，与本地引用一致；未修改任何 remote 配置。
- 文档收尾：`docs/ui-05/acceptance.md` 第 8 行「待独立验收与人工视觉确认」更正为已验收、已确认、已发布，并列出两份独立报告与发布记录位置；新增 `docs/ui-05-r1/release.md` 记录提交链、验收与复验结论、四项修复、四个文件 Blob、证据位置与推送区间。提交 `6f4c341`（树 `d2390c3`），只暂存这两个文件，`docs/ui-01/`、`docs/ui-02/`、`.workbuddy-ai/` 保持未跟踪原状。
- 发布：`e123c4e..6f4c341` 由 UI 工作树快进推送本地主仓库，主仓库再快进推送 Gogs，共 6 个提交，未强制推送。回读远端 `feature/v0.3.0-ui` = `6f4c341b1e61a0c81f62923f653bd3422e84534e`，与本地 HEAD 一致；业务分支 `0b90ba8`、`master` `e4d12c8` 未变。
- 工单：[#45](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/45) 追加发布评论并关闭，标签由「UI、待验收」调整为「UI」；[#20](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/20) 移除与关闭状态矛盾的「待验收」标签，保持关闭；[#27](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/27) 保持开放且范围仍为 UI-01/02/03；[#38](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/38) 未改动。
- 边界：未合并业务分支、未创建第四次整合提交、未改 `master`、未启动 3B-2A 或 UI-06、未改 UI-05-R1 核心实现、未删除任何证据、未动正式库。第四次双线整合为下一阶段。[UI-05-R1 发布记录](https://gogs.swut.cn/202401070931/accounting-training-platform/src/6f4c341b1e61a0c81f62923f653bd3422e84534e/docs/ui-05-r1/release.md)

## 2026-12-09 · 第四次双线整合与验收发布

- 双线原始基线：第三次整合共同基线 `e123c4e`，业务线原发布提交 `0b90ba8`（3B-1C + 3B-1C-R1），UI 线原发布提交 `6f4c341`（UI-05 + UI-05-R1）。
- 合并：`--no-ff` 生成整合提交 `222c13e`（树 `b3e6aeef1c0707499f318848aba87ed2ff2905ec`），两父保持不变。唯一冲突为双方在同一位置追加的 `docs/development-log.md`，按日期顺序保留双方全部内容，未使用整体取舍；业务源码与展示层文件无交集。
- 自动化与数据库：201 项 Django 测试通过（较 183 项净增加 18 项）、20 项 Node 金额展示层、41 项数据安全专项、14 项墓碑专项；空库初始化与旧库升级/回退/再升级迁移断言 31/31 通过，隔离库完整性 ok、外键违规 0。
- Chrome：主体 150 项断言（权限 28 + 教师 47 + 学生 14 + A01 24 + 自动保存 15 + B01 17 + 视口 5）、补验 42 项断言，累计 192 项；视觉对照 28 组逐像素一致（原 15 + 补充 13）；浏览器截图累计 140 张；330 行教师试评分 100.00/100.00。468 为跨类型混合累计，31 项迁移断言与 28 组视觉对照单独统计。
- 历史 stash 保护：`backup/v021-original-ui-stash` 指向 `cf7a4a0`，stash 三对象（`cf7a4a0`、索引 `147d377`、未跟踪 `2e6ee6f`）全部可达；未执行 apply/pop/drop、gc、prune。
- 正式发布：发布提交 `f5354ed228bdfef038ba521b91f09b0072c7ca2a`（树 `e8a636e600e0add19316a0e83cd62a40fa293762`），为 `222c13e` 的直接文档后继，差异仅 `docs/integration/round4/` 13 个文件 +2107 行，产品源码零变更。本地业务/UI/整合三线及 Gogs 两条功能分支统一指向 `f5354ed`；推送为普通双分支快进推送（RC → 本地主仓库 → Gogs 两跳），无 `--atomic` 日志证据，不宣称原子推送。`master` 保持 `e4d12c8`（V0.2.2），未推送。
- 文档归档：版本库 `docs/integration/round4/`（发布说明、七份阶段报告、三份证据清单、README、stash 保护记录）；外部证据 `E:/software/kuaiji/v030-round4-evidence/stage-04/` 至 `stage-07/` 各阶段独立目录。
- 工单与收尾：专项工单 [#46](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/46) 创建、追加阶段七最终验收评论后关闭（无标签，与 #38/#43 惯例一致）。历史工单 #20/#44/#45/#38/#43 保持关闭，#26/#27 保持开放。阶段七完成最终 Git 核查、Gogs 网页补验（三分支提交页与 12 个归档文件全部核验一致）、release.md Blob 三方逐字节比对与 Wiki 同步。
- 遗留与证据异常：阶段四清单 42 项中 41 项哈希匹配，`f08-protected-assets-verify.json` 为派生产物被阶段五 F11 合法再生，原始快照无法独立复核，属证据管理问题非产品缺陷，详见 `stage-07/evidence-integrity-note.md`。下一轮优先清理 `allow_downgrade=True` 兼容参数；3B-2A 与 UI-06 未启动。
- 边界：本轮为 V0.3.0 开发分支共同基线发布，非稳定版本上线；未修改产品源码、未更新 `master`、未删除任何历史证据。[第四次整合发布说明](https://gogs.swut.cn/202401070931/accounting-training-platform/src/f5354ed228bdfef038ba521b91f09b0072c7ca2a/docs/integration/round4/release.md)

## 2026-12-09 · 3B-2A-P0 凭证生命周期安全收尾发布

- 基线：第四次双线共同基线 `f5354ed`，已验收 P0 代码提交 `84404b7`（树 `81c96d1`）。发布前业务 HEAD `d523eb7`（树 `087a6f3`），`84404b7..d523eb7` 仅新增开发报告。
- 变更：移除 `update_voucher` 的 `allow_downgrade` 兼容参数，普通 `ready=False` 保存始终抛 `VoucherLocked`；`reopen_voucher` 成为有效凭证退回草稿的唯一合法服务入口。仓库内无生产调用方，接口收缩不产生运行时破坏。
- 独立验收：外部目录 `E:/software/kuaiji/audit-3b2a-p0-84404b7/`，30 份证据路径唯一、无缺失、SHA-256 全部一致；旧版 201/201、新版 204/204、凭证安全专项 21/21，生命周期 18 场景与并发墓碑 9 项通过，无新增迁移。
- 覆盖缺口补充核查 7 项：竞争 5 轮均单赢家、最终修订号 1 且胜方状态与分录一致；省略 `expected_revision` 抛 `ValidationError` 且无副作用；废弃键 `ready=True` 重放被拒且不创建凭证；幂等重放保留最后写入会话；六类失败操作前后计数与快照不变。
- 发布：文档提交 `12968fa2561b06fd5f8cf5b9d4a0e5487b0a7093`（树 `7922409`，父 `d523eb7`，仅新增验收、发布、证据清单并更新开发日志），产品源码、迁移与测试 Blob 与 `84404b7` 一致。`f5354ed..12968fa` 由业务工作树快进推送本地主仓库，主仓库再快进推送 Gogs，未强制推送；回读 `feature/v0.3.0-resource-center` = `12968fa`，`feature/v0.3.0-ui` 保持 `f5354ed`，`master` 保持 `e4d12c8`。
- 工单：[#21](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/21) 追加 P0 完成与发布评论（#issuecomment-83），标签调整为「业务、开发中」，保持开放；未新建重复工单，未改其他工单状态。
- 技术债：`allow_downgrade` 兼容参数清理完成，从已知债务中移除；`0008` 回退删除墓碑历史、非 SQLite 数据库、长时间并发压力等风险继续保留。
- 边界：仅发布 P0；3B-2A 明细账设计、3B-2B、3B-3、3C、3D 与 UI-06 均未启动；未修改产品源码、未更新 `master`、未删除历史证据。[3B-2A-P0 发布记录](https://gogs.swut.cn/202401070931/accounting-training-platform/src/12968fa2561b06fd5f8cf5b9d4a0e5487b0a7093/docs/3B-2A-P0-release.md)

## 2026-12-10 · 3B-2B 动态总账及试算平衡正式发布

- 基线：I1 `58f425ca`、I2 `373b6cb2`、I3 `dbedab40`（树 `9d4ba47c`，父 `5583e1f8`）整体独立验收通过。发布前业务 HEAD `ab23d856`（树 `a40e752c`），`dbedab4..ab23d85` 仅新增 I3 开发报告与证据清单。发布提交 `5dcf29a8`（树 `af3f4ae4`，父 `ab23d856`，仅文档）。
- 契约：三家服务入口 `read_account_ledger`、`read_general_ledger`、`read_trial_balance` 共用授权与一致性读取；成功路径 4 条业务 SELECT；核算、汇总、闭合与序列化不产生额外查询。总账保留全部科目，试算平衡省略六个展示金额全为零的科目并满足 `listed + omitted = total`；试算期初为范围起始余额（R02）；金额统一整数分；父级直接期初不分摊；源身份保持完整集合比对。
- 容量：`MAX_GL_ACCOUNTS=2000`、`MAX_ACCOUNT_DEPTH=64`、`MAX_GL_RESPONSE_BYTES=8388608`、`MAX_LEDGER_VOUCHERS=2000`、`MAX_LEDGER_LINES=20000`、`MAX_JOIN_ROWS=22000`，`MAX_LEDGER_ENTRIES=5000` 仅作用于明细账。
- 验收：新版全量 436 项、旧版（`513f170`）338 项、原明细账专项 134 项、总账及试算平衡专项 98 项；独立核算断言 2981 项、错误注入 16 项、并发用例 11 项（另加本次 12 项双接口并发用例）、明细账兼容对照 27 组。436 已含 98 与 134，不重复累计。
- 证据核查：I1 22 条、I2 19 条、I3 34 条、独立验收 46 条，合计 121 条全部通过（独立验收清单为三字段格式：哈希 / 字节数 / 路径）；D1-R1 设计证据 14 条全部通过。独立验收报告 42862 字节、SHA256 `e600091e…` 与清单 `d6f5bbb4…` 均与上传值一致，归档副本逐字节相同。
- 发布前勘误：JOIN 哨兵的凭证分支**可达**（独立复现 `scope=vouchers, actual=20103, truncated=true`），更正开发报告「不可达」结论；`allow_downgrade` 确认已移除且未重新引入，原遗留项转为已解决；重新晋升版本语义改为条件表述并由 12 项双接口并发用例补齐；单行金额上限 `999999999999.99` 元与累计序列化上限 `99999999999999999.99` 元分属不同层级，后者在首版容量下理论上界仅为其 0.6 倍，属纯防御性检查。
- 补充证据：2000 科目全非零行试算平衡响应 367 345 字节、列出 1999、省略 1、六项合计平衡、min 75.6 ms、峰值 8.92 MiB；科目名称表单上限 120 字符而服务层无上限，37 MB/36 MB 样本只能由绕过表单直接写快照产生；`vouchers2000_lines20000` 与 `combo_2000_2000_20000` 使用同一夹具，应视为一个规模证明；既有测试方法名与断言行数逐一未变，断言总数 134 → 292 → 377 单调递增。
- 推送：业务工作树 → 本地中转仓库（`12968fa` → `5dcf29a`）→ Gogs，普通快进 `513f170..5dcf29a`，未强制推送。回读 `feature/v0.3.0-resource-center` = `5dcf29a`，`feature/v0.3.0-ui` = `f5354ed`，`master` = `e4d12c8`。
- 工单：[#21](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/21) 保持开放。本轮未取得登录会话（页面重定向到 Sign In），未改标签、未追加评论、未关闭工单；按正文范围（账簿生成、余额方向、期初结转、试算平衡，不含 HTTP 与页面）三项服务层已全部完成并通过验收，是否结项待人工确认。
- 边界：未修改产品源码、既有测试、模型、迁移与凭证生命周期服务；未改 `master` 与 UI 分支；未修改正式库与开发库；未启动 HTTP 接入、UI-06、3B-3 财务报表与第五次双线整合。[发布记录](https://gogs.swut.cn/202401070931/accounting-training-platform/src/5dcf29a8ec7e703826c72cdac3a786c9beb41561/docs/3B-2B-release.md)

## 2026-12-11 · 3B-2H 动态账簿 HTTP 模块正式发布

- 基线：已独立验收产品源码 `101da96`（树 `a0d40926`，父 `786b7c3`），经 H-A-R1-A 针对性独立复验通过后发布。发布提交 `666c817`（树 `5a24b6f`，父 `e98f7f6`，仅文档）。发布范围为**动态账簿 HTTP 模块进入 Gogs 业务开发分支**，不代表整个 V0.3.0 发布或生产部署。
- 接口：`GET /ledgers/books/<uuid>/account/`、`.../general/`、`.../trial-balance/`。URLConf 为新增 `teaching/ledger_urls.py`（`app_name="ledgers"`），未改动 `teaching/urls.py` 的无 namespace 结构；`<uuid:book_id>` 转换器使非法 UUID 由框架返回 404，不进视图。处理顺序固定「方法 → 身份 → 资源无关参数 → 授权 → 安全快照 → 资源相关语义 → 核算 → 响应」。
- 安全读取：安全双查询。探测只读 `snapshot_id` 与五字段 `length(CAST(... AS BLOB))`，不取正文；判定时科目数组超限优先于总量超限；条件读取同时绑定 `snapshot_id` + 已授权 `book_id` + 双容量谓词，只取符合容量的 JSON；零行即 `ledger_snapshot_damaged`（`replaced_between_reads`），**不伪造字节数、不补读**。存储字节按数据库实际存储计（`JSONField` 在 SQLite 上 `ensure_ascii=True`，中文 6 字节、四字节字符 12 字节），不用紧凑 UTF-8 替代。
- 已关闭问题：**P1-C1** 匿名参数检查先于身份（旧 14/18 → 新 18/18；匿名 401 路径守卫 0 次调用、`QueryDict` 0 次构造）；**P2-D1** 四个守卫码伪造状态穿透（旧 47/48 → 新 0/48；17 个已登记码与独立预期表 17/17 一致）；**P2-D2** 2000 科目性能误测（更正为 66.87 ms / 1 410 406 字节）；**P2-D3** 授权失败 SQL 口径（「零条」专指快照 SQL）。
- 发布前置补核：查询字段数量——Django `DATA_UPLOAD_MAX_NUMBER_FIELDS=1000`，**1024 字段仅 4 095 字节**仍在 4 096 内，已登录 400 / 匿名 401；原报告「1500 字段」实为 5 999 字节，被总长度防线先拦，不能作为字段数量防线证据。错误体 16 KiB——原「184 字节」是正常短响应未触发降级（20 000 字符 `reason` 投影后仍 184 字节），测试替身真正触发后为 **500 `internal_error`** 117 字节，`private, no-store` 与 `Vary: Cookie` 保留。A01——班级任务**无分数**，契约为「提交 + 生成账簿报表 + 教师评阅」；科目对调样本使 1001 由期末借 500.00 变贷、1002 由 10 900.00 变 11 900.00，系统不自动纠错。B01——重复支付、制单员提交审批/支付、审核员提交支付四种越权/重复请求**均未改变业务状态**，`postings=1`。自主实训——过期 revision **409 `conflict`**（较新草稿未被覆盖）、已提交后迟到保存 **409 `completed`**，编辑页可恢复最新草稿。
- **竞态口径更正**：上一轮「delete 模式写入被共享锁拒绝」系探针在探测 `with cursor` 块内部写入所致，**不是产品行为**。在正确同步位置（探测游标已关闭、条件查询即将执行）下，delete 模式**写入成功**、条件读取 **0 行**、正确拒绝；delete/WAL × 提交/不提交读事务**四种组合结果一致**。
- 测试：导出固定源码上全量 **568 项通过**、退出码 0、0 失败 0 错误 0 跳过；`manage.py check` 无问题；`makemigrations --check --dry-run` 无变更；`git diff --check` 干净；三项接口 200、字节与公开服务一致、5 条业务 SELECT、0 写。
- 容量：2000 科目/深度 64/名称 120 字符与 480 字节/科目数组 4 MiB/快照 8 MiB/凭证 2000/分录 20000/明细 5000/响应 8 MiB/错误体 16 KiB。
- 证据：454 条清单记录复算，**453 通过、1 条已知差异**（`audit-3b2h-i1-74d1d23/probes/a10_static.py`），无新增差异。
- 同步：worktree `origin` 指向**本地主仓库**，实际 Gogs 为正式目标。普通快进 `5dcf29a..666c817`，无 force；三方 SHA 一致（worktree = 中继仓库 = Gogs = `666c817`）。Gogs 网页与工单 #21 均需登录，未做网页验证，如实记录。
- 边界：未改产品源码、模型、迁移、路由、全局认证与事务配置；未改 `master`（`e4d12c8`）与 UI 分支（`f5354ed`）；未启动教师写接口、UI-06、动态财务报表、3B-3C、第五次双线整合。[发布说明](https://gogs.swut.cn/202401070931/accounting-training-platform/src/666c8177a5e0e6c268804cdd4b9313c1d26e779f/docs/3B-2H-release-notes.md)

## 2026-12-12 · 3B-2W-W-R 动态账套及凭证后端正式发布

- 动态账套初始化、凭证读写及正式生命周期、动态明细账/总账/试算平衡联动。业务发布 `fe7ebd4d49f98e6342d2c4e1658f0c8874812c20` 已快进回读一致。W-A 全量 788/788，W-A-S1 188 项中 187 通过、G-10 部分验证。[模块发布说明](https://gogs.swut.cn/202401070931/accounting-training-platform/src/fe7ebd4d49f98e6342d2c4e1658f0c8874812c20/docs/3B-2W-W-R-release-notes.md)
- 已验收产品 `5400cb2a1d849fa6b32eb4dcfcc1278fcfc10e40`，文档提交树 `889a846a71f44dbb38d79bf712ff28e59f164ab2`。推送区间 `666c817..fe7ebd4`。WA-D01 已撤销。
- [#21](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/21) 核算范围已交付并关闭；[#22](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/22) 已登记后端依赖进度并保持开放；[#26](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/26) 已登记后端依赖进度并保持开放。
- 第五次整合待启动。业务线 `fe7ebd4d49f98e6342d2c4e1658f0c8874812c20`，UI 线 `f5354ed228bdfef038ba521b91f09b0072c7ca2a`，第四次共同祖先 `f5354ed228bdfef038ba521b91f09b0072c7ca2a`。G-10 界面容量提示延期至 UI-06。生产部署及多进程验证、非 SQLite、动态财务报表、其他教学功能及历史数据导入继续待办。

## 2026-12-12 · 第五次业务与 UI 双线整合发布

- 本地和 Gogs 的业务、UI 分支均已快进至 `925d04051ef20c947c46307d177af0d64372aac7`（树 `6f6c08d5f2564e5e5acf647a336406ad29ae2b3d`）。Django 全量 788/788（67.551 秒）、真实 Chrome 89/89、动态会计 HTTP 58/58。空库应用 26 项迁移，两个第四轮历史库副本兼容，SQLite 完整性及外键检查通过，阻塞项 0。 [第五次整合发布说明](https://gogs.swut.cn/202401070931/accounting-training-platform/src/925d04051ef20c947c46307d177af0d64372aac7/docs/integration/round5/release.md)
- 验收候选 `fe7ebd4d49f98e6342d2c4e1658f0c8874812c20`，原 UI 基线 `f5354ed228bdfef038ba521b91f09b0072c7ca2a` 已包含于候选历史。正式发布提交只归档七个文档路径，产品源码与测试继承验收结果。 [Stage-02 综合验收](https://gogs.swut.cn/202401070931/accounting-training-platform/src/925d04051ef20c947c46307d177af0d64372aac7/docs/integration/round5/stage-02-integration-acceptance.md)
- 下一阶段为 UI-06 动态教师会计工作台，开工基线为 `925d04051ef20c947c46307d177af0d64372aac7`，待人工审核与独立立项。G-10 界面容量提示继续延期至 UI-06。 站点图标 404（S02-N01）已登记为非阻塞 UI 事项。 财务报表与评分集成继续跟踪。 [#22](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/22) · [#26](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/26)

> 以下条目由 2026-12-21 S0 文档同步时按交付仓库 `docs/development-log.md` 与验收证据补登。本 Wiki 此前停在 2026-12-12，UI-06 关闭、集成归档、FINAL–RELEASE、Gogs 发布及 DATA-05／06／07 全部缺失。补登内容依据既有记录，未改动任何原始证据。

## 2026-12-13 · UI-06 正式关闭

- 人工确认 `feature/v0.3.0-ui` 的 `e6018973897c3fa2d10a13528f716d5861a258fb` 通过 UI-06-FINAL，批准关闭 UI-06。I1–I7 已全部关闭，F01–F08 通过，已知阻塞性缺陷全部关闭。
- 8 组独立会计核对一致。凭证提交、修订、退回、重交及废弃草稿的整合验证通过，凭证、明细账、总账和试算平衡数据一致。I7-F01 跨标签页竞态、Windows Chrome 三档视口、独立空库迁移与账套初始化通过。容量 JavaScript 11/11，金额 JavaScript 20/20，证据 SHA-256 73/73。
- F07 人工接受已处理的 Windows 测试环境异常。全量 820/820 用例通过、0 项失败、1 次测试库清理异常，原始退出码 1；残留隔离测试库经独占检查后已安全清理，沿用原始日志和退出码。
- 收尾提交仅记录关闭决定、证据和只读集成准备。V0.3.0 集成、剩余业务开工及正式教学交付等待分别批准。

## 2026-12-13 · V0.3.0 集成阶段正式归档

- 人工确认 INT-01、INT-02-A 及 R1／R2、INT-02-B 及 R1、INT-02-C、INT-02-D 全部通过，批准集成阶段正式归档。归档对象为分支 `integration/v0.3.0-ui06` 的 `a3486e908c15f4debd689c7b8196e810567d10c3`（树 `66a835b52f929e1db1dc849b57a5c63481284b90`）。本次只提交文档，业务源码、数据库、迁移及其他分支未改动。
- 旧库升级及恢复 10 项要求通过。22 张业务表 137 行保留，其中业务实体 39 行、框架记录 98 行；新增 6 项迁移（`teaching.0003`–`0008`）成功，恢复后 22/22 张表内容一致。
- INT-02-C 完成 7 组独立账务核算、I7-F01 跨标签页竞态及真实 2,001 张凭证容量验收。INT-02-D 完成 Django 全量 820/820 项断言、容量 JavaScript 11/11、金额 JavaScript 20/20。
- 遗留保留：V0.2.2 旧库凭证、实训及部分分岗表为空，未覆盖真实历史业务迁移；旧 A01／B01 无结构化案例内容；A01 课堂实训为手动保存与人工评阅；生产部署前仍需补充真实历史数据升级验证。

## 2026-12-14 · V0.3.0 FINAL–RELEASE

- 交付仓库从 `d56bdad25540da350f4327671cdc9d713246db22` 建立 `release/v0.3.0`，保护来源仓库。本轮补齐生产配置与维护手册，沿用已确认的教学流程与评分规则。
- Python 3.12.14 文件型隔离 SQLite 执行当前完整 Django 套件，958 项通过。Node 前端金额、容量与报表三份专项套件通过。Chrome 复走从新建案例至退回重提的教学流程，并核对两种报表模式、跨角色隔离、故障归责及默认一次考核的退回约束。
- 全新数据库迁移成功。V0.2.2 历史验收库副本及追加的教学样本升级至 0010，原有字段、账套与附件保留，回读恢复库及附件 SHA-256 一致。
- 生产 Waitress 回环演练通过，正式环境等待批准。

## 2026-12-17 · V0.3.0 Gogs 发布核验

- 按批准范围发布 V0.3.0 最终交付版。Gogs 发布分支和标签均指向本地已验收的最终提交，Release、四份手册和 Wiki 页面已回读核验。
- 源码分支 `release/v0.3.0-final` 与注释标签 `v0.3.0` 均指向 `734891ee8831723bb64a5efb074e7d417018fde5`；Gogs Release 记录 ID 2，已发布、非草稿、非预发布。Wiki 从 `5714e42` 快进到 `a1c002a`，远程引用、独立 fetch 和网页三项核验通过。
- 四份附件（教师／学生操作手册 DOCX 与 PDF）下载后 SHA-256 与本地原件一致。未执行生产部署、迁移或数据库操作。
- **本地交付仓库现状**：本地 HEAD 为 `7bd2efff6d8ab7cab7cadd5feaf9f5e8db5f7297`，领先发布提交 `734891e` **2 个提交**（`88cb447`、`7bd2eff`，18 个文件、+384/−71，主要为教学 UI 模板）。交付仓库**未配置任何 git remote**，因此该分叉无法通过远端回读核对。

## 2026-12-19 · DATA-05 全量回归验收正式关闭

- 人工评审通过 DATA-05-R1 接续验收报告，批准归档并关闭 DATA-05。基线为 `release/v0.3.0-final` 的 `7bd2eff`；357 个源码及资源文件与验收快照逐文件哈希一致，1,025 个唯一用例全部具有有效验证结果。
- 默认顺序全量回归 1025/1025、随机顺序全量回归 1025/1025（seed `20261219`）、跨模块组合测试 65/65，均为 `OK`、退出码 0。P0—P3 业务缺陷 0；环境类问题 2 项均已解决。
- 本轮未修改业务代码。遗留限制：全量为文件型 SQLite 离线环境；Kafka 与 MySQL 8.0.23 真实联调未在本轮复跑；阶段验收不等同于生产环境部署验收。

## 2026-12-20 · DATA-06 真实运行环境综合验收关闭

- 按用户批准关闭 DATA-06 并进入 DATA-07。验收基线为 `release/v0.3.0-final` 的 `7bd2eff`，与 DATA-05 关闭一致。
- 实际范围为本机真实运行环境综合验收与交付准备（A0–A7），不是新功能开发，**无业务代码修改**。环境为 Windows 10.0.26100 单机、Python 3.10.6 / Django 5.2.20 / MySQL 8.0.23 / Kafka 4.1.2 KRaft / confluent-kafka 2.16.2 / Waitress 3.0.2 / Chrome headless CDP。
- 真实业务链路 A2-01～A2-07 全部 PASS，截图 55 张。事务与并发正确性 A3-01～A3-07 全部 PASS：重复事件幂等、消费者强杀恢复（lag 150 → 34.34 s 内归零）、Kafka 不可用不误报成功、MySQL 不可用时消费者重试 5 次后退出且无部分写入、并发一致性收敛唯一记录、500 条积压 4.031 s 排空、重启持久性保持偏移。
- MySQL 兼容性：A2／A3／A4 在**隔离实例**（MySQL 15388 + 独立 `data06` Kafka 命名空间）验证通过；真实历史库 13326 仅只读查询后关闭。本轮**未做 MySQL 兼容性代码修复**，`defects.md` 的 DEF-01～DEF-08 均为容量、部署形态与体验类观察。
- 全量回归：SQLite **未重跑**（无业务代码修改），沿用 DATA-05 关闭结论。容量观察：runserver 30 并发出现 7.84% 连接被拒（停止升级），Waitress 1/10/30/50/100 全部 0 错误、吞吐 5.9–11.6 rps、100 并发 P95 12.6 s。
- 未发现 P0/P1 业务缺陷。255 项证据 SHA-256 已重新核验一致。
- **关闭凭据说明**：批准记录仅见于 `docs/DATA-06-close.md` 自身，没有独立 CLOSE 证据目录（与 `DATA-05-CLOSE/` 不同）。状态按既有文档登记，未升级。
- 转入 DATA-07：校园网现场多设备验收、混合业务压力测试、正式服务管理、备份恢复演练。校园网现场验证 9 项未执行。

## 2026-12-21 · DATA-07-A5 并发正确性与容量验收正式关闭

- 人工评审通过 DATA-07-A5 接续验收报告，批准关闭 A5。基线仍为 `release/v0.3.0-final` 的 `7bd2eff`，关闭前后未变化；工作树完整保留，未代为提交。
- A5-01～A5-07 七项全部通过：请求线程与数据库连接生命周期、草稿与正式凭证并发控制、动态评分与教师操作、Kafka 消费与幂等、逐步加载与读写并发、故障恢复、容量与回归。
- 真实故障恢复 5 模式（consumer／web1／nginx／mysql／kafka）全部通过，最终 lag=0。九轮 20/50/100×3 全部 9/9：26,119 请求、2,324 尝试、0 超时、0 非预期错误，各档 P95 均低于 1500/3000/5000 ms。100 人 600 s 持续压测：48,264 请求、P95 2365.977 ms、0 超时、0 死锁、MySQL 峰值连接 10、Kafka 峰值 lag 46。
- 全量回归**运行 1113 项、通过 1094、跳过 19、失败 0、错误 0、退出码 0**（148.852 s）；A5 定向**运行 119 项、通过 100、跳过 19、失败 0、错误 0、退出码 0**。19 项跳过为明确要求 InnoDB 行锁语义的 MySQL 专项，已由真实 MySQL 证据覆盖，不重复计入 SQLite 通过数。
- 关闭前独立重算证据 SHA-256 **545/545 一致、0 不匹配、0 缺失**（23 份校验清单，含嵌套 118/3/3 三份）；`outcome.json` 共 14 份，通过 9、失败保留 5，与报告逐项对应。失败保留运行原样归档，不覆盖、不删除。
- 证据说明：`A5-07-SOAK/a507r3_58d72caf7406/sustained-result.json` 的 `wave_gate.pass` 为 `false`（`incomplete 20/50/100 x 3 matrix: 1/9`），因该运行按设计只执行 100 人 600 s 一轮、顶层 `pass` 为 `true`；九轮矩阵由独立运行 `a507r3_d63ccc7329f7` 完成并 9/9 通过。两处须并读，原证据未改动。
- **DATA-07 阶段不连带关闭**：A6 备份与恢复演练、A2 正式环境恢复验证、真实校园网链路与生产部署验收仍未执行。未进入 DATA-08。

## 2026-12-21 · S0 Wiki 同步与开发文档修正

- 本轮为纯文档维护，不涉及业务功能开发。修正开发计划中仍以 SQLite 为候选部署目标的过期描述，改为以现有源码与配置为依据的 MySQL + Kafka + Nginx + Waitress 架构，并区分历史 SQLite 部署方案、当前数据库方案、异步事件架构、反向代理与应用服务、SQLite 离线测试环境及尚未完成的正式校园网部署验收。
- 补齐 DATA-06 阶段记录缺口：此前开发日志与开发计划均无 DATA-06 条目，现按既有证据补登，并明确标注关闭凭据仅见于 `docs/DATA-06-close.md`、无独立 CLOSE 证据目录。
- 统一 DATA-07-A5 测试统计口径为「运行／通过／跳过／失败／错误／退出码」，原始日志未改动，仅修正文档统计表述。
- 本 Wiki 从 2026-12-12 补齐至 2026-12-21，首页重写为「版本与基线／已关闭阶段／待完成阶段／验收边界」四段结构。
- 远端 Gogs Wiki 只读核验**未能完成**：`git ls-remote` 返回 `CONNECT tunnel failed, response 502`，属网络受限。本地 Wiki 未提交、未推送。
- 未执行 S0 CLOSE，未进入 DATA-07-A6，未提交或推送远端。

## 2026-12-21 · S0-R1 文档补验与关闭准备

- 接受 S0 已有开发成果，未重复执行 S0-01～S0-05。本轮仅做补验、表述修正、权威来源登记与延期登记。
- **CRLF 空白对照核验**：对 `wiki-tmp` 同时执行两种口径。默认 `git diff --check` 报 **48 条**告警，全部集中在 `Home.md`、全部为 `trailing whitespace`、退出码 **2**；`git -c core.whitespace=cr-at-eol diff --check` 报 **0 条**、退出码 **0**。48 条告警在 `cr-at-eol` 下全部消失，证实**100% 由行尾 CR 引起**。字节级直查 5 个 Wiki 页面（`Home.md`、`Development-Plan.md`、`Development-Log.md`、`Release-History.md`、`Architecture.md`）真实尾随空格／制表符均为 **0**。`git ls-files --eol` 确认 `Home.md` 为 `i/crlf`，其余页面为 `i/lf`。
- 全程**未修改全局或本地 Git 配置**（`core.whitespace` 全局与本地均为空，`-c` 为瞬态参数）、**未改动索引**（暂存区 0 项）、**未强制转换任何文件行尾**、HEAD 保持 `5714e42`。
- **修正 S0 报告表述**：S0 报告第 11 项原写「交付仓库 clean」，易与工作树干净混淆。已改为「交付仓库 `git diff --check` 无输出、退出码 0，即空白检查通过；此处不表示工作树干净——交付仓库工作树实有 225 项未提交」。第 34、258 行的 `clean` 用于描述工作树状态，用法准确，保留。
- **登记 Wiki 权威来源**：`wiki-tmp/` 为**当前待发布 Wiki（权威来源）**；`project-management-v030/wiki/` 为**历史编辑目录（过期快照）**，内容停在约 2026-12-10。**不得使用过期 Wiki 目录直接覆盖当前 Wiki**——后者缺少 UI-06 关闭、集成归档、FINAL–RELEASE、DATA-05／06／07 全部内容。已写入交付仓库 `docs/development-plan.md` 与本页 `Known-Issues.md`。
- **登记后续维护事项** WIKI-M01～M03：现有同步脚本硬编码指向历史编辑目录（M01）、`Home.md` 行尾不一致（M02）、历史编辑目录去留待裁决（M03）。本轮未修改任何脚本。
- **经人工批准延期处理**四项：Gogs 远端网络阻塞、交付仓库未配置 remote、本地提交与远端发布版本差异、Wiki 行尾规范化。
- 保持业务代码、数据库、历史证据、Git HEAD 与未提交修改不变；未运行 Django 全量测试或 A5 压测。
- 未执行 S0 CLOSE，等待人工批准；未启动 DATA-07-A6。

## 2026-12-21 · S0 正式关闭

- 人工批准 S0 及 S0-R1 验收结果，正式关闭 S0。接受 CRLF 兼容口径下的空白检查结果、历史证据清单取代机制及已登记的非阻塞延期事项。不再启动 S0-R2，不重复执行已有验收。
- 关闭基线为 `release/v0.3.0-final` 的 `7bd2efff6d8ab7cab7cadd5feaf9f5e8db5f7297`，三轮均未变化；工作树 225 项（82 修改 + 143 未跟踪）完整保留；暂存区 0 项；未配置 remote；未提交、未推送、未合并。
- 关闭记录归档于交付仓库 `docs/S0-close.md`，关闭证据归档于 `DATA-evidence/S0-CLOSE/`。
- **三轮清单互不覆盖**：S0 历史验收清单（`S0-WIKI/checksums.sha256`，9 条，4 条已被 S0-R1 取代并在文件顶部注明）、S0-R1 补验清单（`S0-R1/checksums.sha256`，10 条，自洽重算 OK=10 BAD=0）、S0-CLOSE 当前归档清单。后一轮修改某文件时前一轮该条哈希即失效，但原值保留不覆盖，确保后续可追溯。
- 关闭前复核：A5 历史证据 545/545 项 SHA-256 全部一致、0 不匹配、0 缺失；业务 SQLite 哈希与 A5 记录逐字一致；Kafka 与校园端口监听数为 0；正式 MySQL 3306 未被操作；Git 全局配置未被修改；未修改历史 Wiki 编辑目录。
- **S0 关闭不改变 DATA-07 状态**：DATA-07 仍保持开放，A6 备份与恢复演练、A2 正式环境恢复验证、真实校园网链路与生产部署验收仍未执行；DATA-08 未启动。
- 进度面板：功能开发完成度 20%（1/5），阶段关闭完成度 20%（1/5）。
- 停在 **DATA-07-A6 开工准备状态，等待下一份正式开发任务书**，未自行开展 A6 备份与恢复操作。

## 2026-12-21 · DATA-07-A6 开发、独立验收及正式关闭

- 用户正式启动 A6，复用 A5 隔离运行框架，完成 MySQL 8.0.23 逻辑备份、Kafka 4.1.2 KRaft 冷备份及恢复演练。首轮发现 28 张表原始 DDL 字符串差异，实际行内容全部一致；独立诊断确认是冗余字符集声明，第二轮增加有效列元数据及完整结构、内容校验后，自验 8/8 通过。两轮原始证据保留。
- DATA-07-A6-A 独立验收固定源基线，重算 737 项证据，使用第三套独立环境恢复，独立验收 8/8 通过。38 张表、467 行全部一致；Kafka 冷备份 278 个文件一致，四条历史消息及消费位点一致。8 项真实 HTTP 200、管理员新登录、A01 100 分、B01 分岗付款、动态实训 74.96/100.00 分历史、Excel 逐单元格一致。历史指令重放 offset 3→4、表内容不变；新增业务后两分区 high/committed 分别为 6/6 和 1/1，冷启动回读一致。拒绝记录 0。
- 人工批准独立验收结果，**DATA-07-A6 正式关闭（CLOSED）**。A6 开发自验 737/737、A6-A 独立验收 58/58 原始证据再次校验一致。首次 DDL 诊断及五条已知 MySQL 兼容性警告原样记录，新增阻塞缺陷 0。关闭材料归档于 DATA-evidence/DATA-07/A6-CLOSE/，历史 S0 清单原值保存，本次文档取代关系另行登记。
- 关闭基线 HEAD 7bd2efff6d8ab7cab7cadd5feaf9f5e8db5f7297，旧工作树保留，关闭新增一份 DATA-07-A6-close.md 文档；无业务代码及正式配置修改。隔离服务已正常停止，未提交、未推送、未合并。
- A6 仅验证本机合成环境同一恢复点的一致性；生产规模 RPO/RTO、跨物理磁盘/异地容灾、正式环境恢复及校园网生产部署仍待后续验收。
- **DATA-07 整体保持开放，DATA-08 未启动。** S0、S1 正式关闭，S2（DATA-07-A2）、S3、S4 待启动。功能开发完成度 40%（2/5），阶段关闭完成度 40%（2/5）。等待下一份 A2 正式任务书。

## 2026-12-21 · DATA-07-A2 正式关闭及交付准备顺序调整

- DATA-07-A2 开发自验 8/8，正式默认校园服务实际启停、应用故障恢复验证通过；正式默认库 kuaiji_platform 经用户授权仅迁移 0016、0017，原业务行及历史库 kuaiji_demo 逻辑摘要一致。A2 独立验收继承 15 项成果，R1-TAKEOVER 补全正式与克隆停服冷回读、隔离克隆 Kafka 意外退出（92）及 MySQL 意外退出（93，未提交事务回滚）恢复验证；定向回归 32/32，R5 完整性 16/16 PASS。
- 人工批准 **DATA-07-A2 正式关闭（CLOSED）**，关闭核验 12/12；原 A2 清单 195/195、R1 接续验收 241/241 一致。关闭记录 docs/DATA-07-A2-close.md；接续验收 DATA-evidence/DATA-07/R1-TAKEOVER/08-final-acceptance-report.md；关闭归档 DATA-evidence/DATA-07/A2-CLOSE/。原始证据及历史日志保留。
- V0.3.0-FINAL 执行顺序调整：F1 完成；F2 本地预检 18/18 通过，校园网部分延期；F3 全量离线回归运行 1113、通过 1094、跳过 19、失败 0、错误 0、退出码 0；F4 冷备份、部署配置快照、交付文档、现场验收清单已归档，最终发布批准延期。F1—F4 执行与阶段关闭完成度均为 1/4（25%，仅 F1）。
- S0、S1、S2 正式关闭，功能开发完成度 **60%（3/5）**，阶段关闭完成度 **60%（3/5）**。S3 真实校园网及生产部署验收延期至 2026-12-22，尚待现场验收；S4 DATA-07 整体关闭依赖 S3。DATA-07 保持开放，DATA-08 仅提前执行无依赖准备，最终发布批准待后续。
- 现场准备依据为 docs/V0.3.0-FINAL-delivery-readiness.md、docs/V0.3.0-FINAL-campus-acceptance-checklist.md 和 DATA-evidence/DATA-08/FINAL-DELIVERY/report.md；本次 Wiki 同步沿用已验收记录，等待校园网现场验收。

## 2026-12-22 · S3 正式关闭及 S4 整体收尾审查

- 用户批准 S3 现场验收，S3 正式关闭（CLOSED）。Linux 现场 17/17、Windows 现场 40/40；用户批准 S3 关闭。目标库 0014～0017 迁移成功、6055 账号（管理员 1）、168 班；三角色及校园网通过，四服务正常停启恢复、enabled/active，Linger=yes；正式消费组零积压、应用 DML 权限。Linux Nginx、HTTPS、整机重启未实测。
- 关闭证据 DATA-evidence/DATA-07/S3-CLOSE/，现场原始证据 DATA-evidence/DATA-08/linux-live-20261222/ 与 campus-live-20261222/ 完整保留。
- S4 整体审查完成：A3 128/128、A4 97/97、A4-R1 19/19、A5 545/545、A6 737/737、A6-A 58/58、A2 195/195、R1 241/241、A2-CLOSE 5/5、FINAL-DELIVERY 38/38。原 S0/A6 文档哈希与当前取代关系逐项登记。审查记录 DATA-evidence/DATA-07/S4-REVIEW/。
- 进度：执行 100%（5/5），正式关闭 80%（4/5）。DATA-07 整体待正式关闭审批，DATA-08 与最终发布批准待后续。

## 2026-12-22 · DATA-07 整体正式关闭、DATA-08 最终交付准备

- 用户批准 S4 整体审查，正式执行 DATA-07 CLOSE。S0～S4 全部正式关闭，执行和阶段关闭进度均为 100%（5/5）。
- S3-CLOSE 13/13、S4-REVIEW 18/18 关闭前直接一致，上一轮历史 3076 项（3036 直接一致、40 项已登记取代、非预期差异 0）。本轮文档哈希取代独立登记，原始清单保留。
- DATA-08 最终交付准备正式开展。实际已部署 Linux 包 396 项内部核验通过，384 项源文件与现行源码一致；两包外层 SHA-256 均一致，继承数据包 326 项解密核验。F1～F4 准备工作 4/4 完成，最终交付审核与发布批准待用户决定。
- Linux 现行运维交接说明、交付索引及新目标备份指引归档于 DATA-evidence/DATA-08/FINAL-PREP/。新目标备份、主机实际重启、Nginx/HTTPS 未实测范围如实登记。未提交、未推送、未改服务器。

## 2026-12-22 · DATA-08-R2-NGINX 补充验收、R2-NGINX-PROD 部署准备与 G3 关闭

- **DATA-08-R2-NGINX**：N0～N7 完成。N0 服务器只读基线（四服务 active，生产入口 `accounting-campus.service` 监听 8444，另有遗留 8443/8000，服务器未安装 Nginx）；N1 审查发现 3 项缺口；N2 最小范围修复（`platform_config/db_errors.py` 1213 整事务有限重试、`db_busy.py` + `DatabaseBusyMiddleware` 锁等待 1205 返回 503 与 `Retry-After`、Kafka 回执幂等）；N3～N5 真实 MySQL 8.0.23 + 双 Waitress + Nginx 1.26.2 隔离栈 12/12 场景通过；N6 定向 49 项、teaching+practice 1112 项通过；N7 证据归档 `DATA-evidence/DATA-08-R2-NGINX/final-20261222-191710/`。
- **DATA-08-R2-NGINX-PROD**：P0 复核 R2 证据 18 文件与 12/12 场景；P1 剩余风险 5/5（P1-1 应用死锁重试、P1-2 503 中间件真实链路、P1-3 Kafka 故障补偿等）；P2 完成 `deploy/linux/prod/` 预检／部署／回滚脚本与 `accounting-web@.service`、Nginx 配置，`bash -n` 与 dry-run 通过；P3 隔离环境单 Waitress 与双 Waitress 10/30/60/100/200 并发对照；P4 沿用 R1 备份方案并补新拓扑对象与回滚清单。**P5 未执行**（服务器 SSH 当时不可达），未触碰生产。
- **G3 正式关闭**：G0～G2 已批准；G3 经 132/132 证据、610 候选文件、398 项逐文件记录、5 项生产补丁复核 CLOSED。全量 Django 1125 项（1106 通过、19 MySQL 专项跳过、0 失败/错误）、真实 MySQL 定向 89/89、R2 12/12、P1 5/5、工具 57/57、P3 双拓扑冒烟 240/240 操作通过。现场只读复核（13:04 UTC）：生产 388 项运行源码与原服务器归档一致，8444 由 `accounting-web.service` 持有，8443 属 `accounting-campus.service`，8000 为遗留 loopback 进程。
- **DATA-08-GIT 候选**：在 `7bd2eff` 基础上固化 G4 源码提交 `f6bf66a`（含 WorkBuddy 生产补丁、R2 修复、双 Waitress/Nginx 配置与部署保护修正），后续 `2210598` 记录 G3 关闭与待发布基线；原工作树 270 项未提交完整保留。候选未打标签、未发布、未部署；`v0.3.0` 仍指 `734891e`，`master` 仍 V0.2.2。DATA-08 保持开放。

## 2026-12-23 · 源码推送 Gogs、R1 交付包重建与 K8s D1 设计

- **源码推送 Gogs**：`DATA-08-release-candidate` 的 `release/v0.3.0-final` 快进推送至 `https://gogs.swut.cn/202401070931/accounting-training-platform.git`（`7bd2eff..2210598`，7 个提交、269 文件变更）；回读与独立克隆校验 HEAD `2210598`、树 `7ff8d7ce…`、1019 文件与本地一致。`master`（仍 `e4d12c8`）、feature 分支、`v0.3.0` 标签（仍 `734891e`）未动；未创建新标签／Release；`docs/swut` 3 项仍只在 `v030-delivery` 工作树、未纳入候选包。
- **Linux 交付包 R1 重建**：基于 `2210598` 以 `git archive` 生成 `Linux-delivery-v0.3.0-20261222-R1/accounting-v030-linux.tar.gz`（410 项 = 408 源文件 + `SHA256SUMS` + `SOURCE-MANIFEST.json`，无目录项，uid/gid 0，固定 mtime 2026-12-22 12:00 UTC，`deploy/linux/prod/*.sh` 0755），4,627,704 字节，sha256 `7f6fc2e0e928e9ef59ffce67f2d2a77982ad89978d260bcd0063928a061a0998`。相对旧包新增 11 项源码（`db_errors.py`、`db_busy.py`、`archive_legacy_classrooms.py`、`test_archive_legacy_command.py`、`test_db_contention.py`、`deploy/linux/prod/` 6 项）与 2 项 R2-NGINX-PROD 运维文档。核验：SHA256SUMS 409/409、SOURCE-MANIFEST 408/408、`sha256sum -c`、敏感扫描、`bash -n` 3 脚本、`compileall`、`teaching.test_hd_login` 4/4、定向 14/14、`manage.py check` 均通过；关键文件与已验收补丁／恢复后的登录页哈希一致。旧包 `Linux-delivery-v0.3.0-20261222/` 未改动（DATA-08 证据链保留）。
- **K8s 设计（未实施）**：`DEPLOY-K8S-design/DEPLOY-K8S-D1-design.md`。阶段一主机 Nginx 8444 → 双 Waitress 8001/8002（复用 `deploy/linux/prod/`，待 P5 批准）；阶段二 k3s 推荐（镜像 `python:3.12-slim`，Deployment web×2 + consumer×1(Recreate)、Service、Ingress、migrate Job、PDB、NetworkPolicy、探针 `/healthz` `/readyz`、preStop 5s + `terminationGracePeriodSeconds` 75s，数据层方案 A 外部 MySQL/Kafka vs B 集群内 StatefulSet）；需 3 处应用适配：`serve_linux` 增加 `--host/--trusted-proxy`、新增 `/healthz` `/readyz`、日志 stdout／ready 文件路径。6 个决策点待用户确认。
- **Wiki 同步**：基于远端 `a1c002a` 合并本地 2026-12-21／22 更新，补充 12-22／23 候选、R2、G3、交付包、K8s 与推送记录，提交并推送 Gogs Wiki，回读核验。
