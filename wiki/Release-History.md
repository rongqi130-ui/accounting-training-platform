# 版本更新记录

## 2026-12-17 · V0.3.0 最终交付

`v0.3.0` 指向 `734891ee8831723bb64a5efb074e7d417018fde5`，发布分支为 `release/v0.3.0-final`。本版整合教师与学生教学闭环、K0 财务报表及金额追溯、新版工作台和七套教学演示案例。默认分支 `master` 为 V0.2.2。

[V0.3.0 Release（教师和学生手册 PDF、DOCX）](https://gogs.swut.cn/202401070931/accounting-training-platform/releases) · [最终版本说明](https://gogs.swut.cn/202401070931/accounting-training-platform/src/734891ee8831723bb64a5efb074e7d417018fde5/docs/release-v0.3.0-final.md) · [最终验收报告](https://gogs.swut.cn/202401070931/accounting-training-platform/src/734891ee8831723bb64a5efb074e7d417018fde5/docs/release-final-acceptance.md) · [生产部署文档](https://gogs.swut.cn/202401070931/accounting-training-platform/src/734891ee8831723bb64a5efb074e7d417018fde5/docs/release-deployment.md) · [数据库升级、备份与恢复](https://gogs.swut.cn/202401070931/accounting-training-platform/src/734891ee8831723bb64a5efb074e7d417018fde5/docs/release-upgrade-restore.md)

| 版本 | 状态 | 变更 |
| --- | --- | --- |
| v0.1.0 | 历史版本 | 共享教学、A01 基础会计、B01 财务分岗 |
| V0.2.0 | 历史版本 | A01 自主实训及独立账套 |
| V0.2.1 | 历史版本 | 自动保存、评分明细和错题、案例筛选 |
| V0.2.2 | 当前正式稳定 | 多标签页草稿隔离和冲突恢复，`master` 提交 `e4d12c8` |
| V0.3.0 | 功能分支技术验收 | 教学资源中心、动态案例编辑、3A 评分及试评分、Stitch 和双端工作台。验收基线 `a90f2cf` 已备份至两个 Gogs 功能分支 |
| V0.3.0 · 3B-1A / R1 | 独立验收通过并发布至功能分支 | 内部动态账套、版本及修订快照、权限与并发保护，以及科目层级和附件完整性修复。提交 `18b7afc520b716b6ffaca5db7ce87953d826ef56` 已推送 `feature/v0.3.0-resource-center` 并回读一致；[#18](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/18) 已关闭 |
| V0.3.0 · 第二次双线整合 | 功能分支联合验收 | UI-03 [#25](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/25) 与动态账套 3B-1A/R1 合并至 `3bc59c30c6235ab89e7ae2df916d25c4151acd13`，两条功能分支已备份至 Gogs。137 项自动化、49 项 Chrome 通过。[第二次整合报告](https://gogs.swut.cn/202401070931/accounting-training-platform/src/3bc59c30c6235ab89e7ae2df916d25c4151acd13/docs/v0.3.0-ui-round2-integration.md) |
| V0.3.0 · 3B-1B / R1 | 独立验收通过并发布至功能分支 | 教师内部动态凭证录入，及独立验收发现的读取一致性 P1 修复。技术验收提交 `9ddc12573dc2fbeebc86caeb93309472a25dbc0f`，发布提交 `95f44a4f8b19b82fdb03770b37ca3dded4ad3b68` 以快进方式推送 `feature/v0.3.0-resource-center`（`3bc59c3..95f44a4`）并回读一致。162 项自动化、10 个并发场景、26 项边界安全、37 条错误语义通过；[#19](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/19) 已关闭 |
| V0.3.0 · UI-04 | 独立审计有条件通过 | 历史成绩、成绩详情、错题记录与错题详情视觉改造，共用 `student_navigation.html` 与 `practice.css`。审计提交 `08655215573aca5e094d05e961dd0337da9112ce`，137 项自动化、56 项 Chrome 通过；发现 D1 解析丢失、D2 分组误导、D3 教师试评分页样式退化，须修复后复验 |
| V0.3.0 · UI-04-R1 | 独立复验通过并发布至功能分支 | 评分明细改为逐项渲染解析、保序单表 + `ifchanged` 分段、抽出作用域限定的 `grading_details.css` 供三个调用点共用、取消无业务依据的 90/60 分档与零满分判定。修复提交 `3d04e22c2bcb17c1a59e7c9013d3815af3ee798e`，复验固定提交 `00341439c0f77a49324104e7bc5b8c82eed39545` 已快进推送 `feature/v0.3.0-ui`（`3bc59c3..0034143`）并回读一致。137 项自动化、18 项开发断言、163 项审计断言（162 通过）、90 项 Chrome 通过；保留 1 处 D2 低级别残留。[#26](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/26) 标记 UI-04 阶段完成并保持开放 |
| V0.3.0 · 第三次双线整合 | 两条功能分支联合发布 | 业务 3B-1B（`95f44a4`）与 UI-04 + UI-04-R1（`0034143`）自共同基线 `3bc59c3` 合并，整合合并提交 `ed79e4b`，发布提交 `e123c4e` 已快进推送 `feature/v0.3.0-resource-center` 与 `feature/v0.3.0-ui` 并回读一致。162 项自动化、并发专项 10 项、UI-04-R1 展示断言 18 项、审计关键断言 73 项（72 通过）、B01 分岗 7 项、真实 Chrome 61 张截图 304 项断言全部通过；共享页面与业务分支逐像素差异 0。[#43](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/43) 已关闭 |
| V0.3.0 · 3B-1C | 独立验收通过并发布至功能分支 | 草稿自动保存、冲突载荷、编辑会话归属与数据保护。功能提交 `3c76abb5b4263d0981450ea622ec1501fb1aa9a4`，验收快照 `4d05b7c`，发布提交 `cccdebf3113114799a156c0155402823d14ea2c6` 已快进推送 `feature/v0.3.0-resource-center`（`e123c4e..cccdebf`）并回读远端 SHA 与源码 Blob 一致。183 项自动化（原 162 + 新增 21）、审计方 191 项独立检查、真实 Chrome 27 项断言通过；迁移 `0007` 在基线 `e123c4e` 的 0006 库上完成 0006→0007→0006→0007 三向验证。阻塞性缺陷 0 项；记录 2 项非阻塞缺口。[#20](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/20) 已关闭 |
| V0.3.0 · 3B-1C-R1 | 独立验收通过并发布至功能分支 | 已放弃草稿复活与有效凭证静默降级专项修复。修复提交 `77ce036b210001521ef594d0046569874584a1dd`（树 `5b21e09`），相对 `cccdebf` 共 7 个文件 +596/−40，仅服务层、模型、迁移与测试。新增 `DiscardedVoucherRequest` 墓碑表（唯一约束按账套，不存会计数据）与迁移 `0008`；`update_voucher` 的 `allow_downgrade` 默认改 `False`。发布提交 `0b90ba8592b519250635ccc4f4c22ecbec119d4d`（树 `5d98c40`）已快进推送 `feature/v0.3.0-resource-center`（`e123c4e..0b90ba8`）并回读远端 SHA、树与关键 Blob 一致；`77ce036..0b90ba8` 仅两个文档文件。201 项自动化（原 183 + 新增 18）、审计方 104 项独立检查、缺陷侧 10 项对照复现、58 个作废请求键拦截全部通过；迁移在真实 0007 库上完成 `0007→0008→0007→0008` 逐字段验证。回退会不可逆丢弃墓碑历史，已登记为遗留风险。[#44](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/44) 已关闭 |
| V0.3.0 · UI-05 | 独立验收通过 | A01 凭证录入工作台视觉改造，两入口共用分录片段改为七段工作台，新增 `voucher_workspace.css` 与 `voucher_workspace.js` 全部限定 `.a01-workbench` 作用域，未改视图、表单、模型、迁移、评分与权限。改造提交 `a7c91a02ebe6d34bcce116a19b6b2c2855c57961`（6 个展示层文件 +486/−53），验收基线 `ebf0cb941d4fe3b4883de68cad570f586d8c537e`（树 `7139fab`）；最终提交 215 项断言 + 基线 23 项断言、86 张截图、162 项自动化通过，无阻塞缺陷。验收记录发现 1 项需业务确认的按钮顺序变化，已由 R1 修复。[#45](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/45) 已关闭 |
| V0.3.0 · UI-05-R1 | 独立复验通过并发布至功能分支 | Enter 隐式提交、金额精确展示与证据修正专项修复。修复提交 `b4d4debdc4f1db126777ecbc857a5a530a8a9c2e`（树 `f4b756b`），4 个文件 +276/−55，未改 Python、迁移、评分、权限与 `autosave.js`。发布提交 `6f4c341b1e61a0c81f62923f653bd3422e84534e`（树 `d2390c3`）已快进推送 `feature/v0.3.0-ui`（`e123c4e..6f4c341`）并回读远端 SHA、树与四个核心 Blob 一致。独立复验：修复树 550 项、基线树 48 项全通过，缺陷树 91 项中 35 项按预期复现 D1–D4，89 张截图；162 项自动化通过。用户已确认 R1 截图通过。[#45](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/45) 已关闭 |
| V0.3.0 · 第四次双线整合 | 开发分支共同基线发布 | 业务 3B-1C/R1（`0b90ba8`）与 UI-05/R1（`6f4c341`）自共同基线 `e123c4e` 合并。已验收整合提交 `222c13e1a6ac1020311c351f6afabed771aab973`（树 `b3e6aeef1c0707499f318848aba87ed2ff2905ec`），发布提交 `f5354ed228bdfef038ba521b91f09b0072c7ca2a`（树 `e8a636e600e0add19316a0e83cd62a40fa293762`，2026-12-09）已普通快进推送 `feature/v0.3.0-resource-center` 与 `feature/v0.3.0-ui` 并回读一致。发布范围：动态凭证草稿保护、废弃墓碑、凭证工作台视觉与金额展示。验收摘要：201 项自动化、浏览器累计 192 项断言、视觉对照 28 组、迁移断言 31 项、330 行试评分 100.00/100.00，阻塞性缺陷 0 项。[#46](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/46) 已关闭。归档：版本库 `docs/integration/round4/`、外部证据 `v030-round4-evidence/stage-04` 至 `stage-07`。**本发布为 V0.3.0 开发分支共同基线，master 仍为 V0.2.2（`e4d12c8`），非稳定版本上线** |
| V0.3.0 · 3B-2A-P0 | 独立验收通过并发布至功能分支 | 凭证生命周期安全收尾：移除 `update_voucher` 的 `allow_downgrade` 兼容参数，普通保存始终拒绝把有效凭证退回草稿，`reopen_voucher` 成为唯一合法退回入口。P0 提交 `84404b7b281ebf7fde0c6a366f6d0e730be566c8`（树 `81c96d1`）；发布提交 `12968fa2561b06fd5f8cf5b9d4a0e5487b0a7093`（树 `79224096cf7590fca13a422d4d477f7feab65098`，父 `d523eb7`，仅 4 个文档文件）已普通快进推送 `feature/v0.3.0-resource-center`（`f5354ed..12968fa`）并回读一致，产品源码、迁移与测试 Blob 与 P0 一致。独立验收：旧版 201/201、新版 204/204、专项 21/21，30 份证据哈希一致，7 项覆盖缺口补充探针通过，无新增迁移。[#21](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/21) 保持开放，标记「业务、开发中」；`master` 仍 `e4d12c8`，UI 分支仍 `f5354ed` |
| V0.3.0 · 3B-2A | 独立验收通过并发布至功能分支 | 动态明细账服务层：I1（一致性读取与权限入口）、I2（余额计算）、I3（响应大小检查与容量守卫）三阶段完整实现。仅授权教师读取自有账套，实时派生不持久化过账，整数分精确计算。已验收代码提交 `fae5f52ea8948671763941051ca12b8cdfaff29a`（树 `56fb61bb9ed4f7dbf364606a432009aaec95bb12`），发布提交 `513f17034f7b66bbc98f3085a98d8011ebc4d073`（树 `78411bd23d6f1d080a696ddd0f13ae0f4161319b`，父 `3d3658f`，仅 4 个文档文件）已普通快进推送 `feature/v0.3.0-resource-center`（`12968fa..513f170`）并回读一致，产品源码 Blob 与 `fae5f52` 保持一致（`dynamic_ledgers.py` `1962e82`、`test_dynamic_ledgers.py` `7c1243d`）。338 项全量自动化、134 项专项测试、247 项独立探针断言通过；63 条证据清单记录全部校验通过。容量常量：2000 凭证/20000 分录行/5000 明细行/8 MiB 响应/22000 联合查询行。未接入 HTTP 或页面。[#21](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/21) 追加阶段完成评论（工单当前关闭，需人工重新打开）；`master` 仍 `e4d12c8`，UI 分支仍 `f5354ed` |
| V0.3.0 后续 | 见下方按日期记录 | 本行为第五次整合时期的过期占位，已由 2026-12-13 起的按日期章节取代。当前状态见 [首页](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/Home) 与 [开发计划](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/Development-Plan) |

[V0.3.0 第一次整合报告](https://gogs.swut.cn/202401070931/accounting-training-platform/src/a90f2cf966fadddc4fcb374025504a0d53aa3c9e/docs/v0.3.0-ui-round1-integration.md) · [仓库 CHANGELOG](https://gogs.swut.cn/202401070931/accounting-training-platform/src/a90f2cf966fadddc4fcb374025504a0d53aa3c9e/CHANGELOG.md)
| V0.3.0 · 3B-2B | 独立验收通过并发布至功能分支 | 动态总账及试算平衡服务层。I1 `58f425ca`（共用账套读取层）、I2 `373b6cb2`（父子科目拓扑汇总与动态总分类账）、I3 `dbedab40`（动态试算平衡与综合契约保护）。全科目整数分直接核算，试算平衡期初采用查询范围起始余额（R02），账套原始期初只保留在总账 `direct.opening`；省略六个展示金额全为零的科目并满足 `listed + omitted = total`；父级直接期初不分摊；源身份按集合比对原始 JOIN 行与已校验凭证（`voucher_source_identity`、`line_source_identity`），不降级为抽样；成功路径保持 4 条业务 SELECT。已验收代码提交 `dbedab4084bf0e7c26c97b5cc3b3e67fc2cea2f0`（树 `9d4ba47c`，父 `5583e1f8`），发布提交 `5dcf29a8ec7e703826c72cdac3a786c9beb41561`（树 `af3f4ae4`，父 `ab23d856`，仅文档）已普通快进推送 `feature/v0.3.0-resource-center`（`513f170..5dcf29a`）并回读一致；三份产品/测试 Blob 与 `dbedab4` 完全一致（`dynamic_ledgers.py` `0f52ea04`、`test_dynamic_general.py` `153af328`、`test_dynamic_ledgers.py` `7c1243d4`）。验收摘要：436 项全量自动化、134 项原明细账专项、98 项总账及试算平衡专项、2981 项独立核算断言、16 项错误注入、11 项并发用例、27 组明细账兼容对照。首版容量固化：2000 科目/深度 64/2000 凭证/20000 分录行/8 MiB 响应/22000 联合查询行，5000 明细行仅作用于明细账。[#21](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/21) 保持开放（无登录会话，未改状态）。[发布记录](https://gogs.swut.cn/202401070931/accounting-training-platform/src/5dcf29a8ec7e703826c72cdac3a786c9beb41561/docs/3B-2B-release.md) · [独立验收](https://gogs.swut.cn/202401070931/accounting-training-platform/src/5dcf29a8ec7e703826c72cdac3a786c9beb41561/docs/3B-2B-independent-acceptance.md) · [勘误](https://gogs.swut.cn/202401070931/accounting-training-platform/src/5dcf29a8ec7e703826c72cdac3a786c9beb41561/docs/3B-2B-acceptance-errata.md)。**动态账簿三项核心服务层（明细账、总账、试算平衡）全部完成**；master 仍为 V0.2.2（`e4d12c8`），UI 分支仍为 `f5354ed`，未接入 HTTP 与页面 |
| V0.3.0 · 3B-2H | 独立验收通过并发布至功能分支 | 动态账簿 HTTP 模块。在 3B-2A/2B 三项服务层之上新增**公共安全读取层**与**三个正式只读接口**：`GET /ledgers/books/<uuid>/account/`、`.../general/`、`.../trial-balance/`。URLConf 为新增 `teaching/ledger_urls.py`（`app_name="ledgers"`），未改动 `teaching/urls.py` 的无 namespace 结构。处理顺序固定「方法 → 身份 → 资源无关参数 → 授权 → 安全快照 → 资源相关语义 → 核算 → 响应」。受保护快照读取为安全双查询：探测只读 `length(CAST(... AS BLOB))`、判定容量（科目数组优先于总量）、条件读取同时绑定 `snapshot_id` + `book_id` + 双容量谓词，零行即 `ledger_snapshot_damaged`（`replaced_between_reads`），不补读。资源无关防护：查询串 ≤ 4096 字节（解析前测量）、已知参数 ≤ 256 字符、已知参数不得重复。状态码 400/401/404/405/422/500，413 仅用于真实请求体；8 个容量 scope 全部 422。容量：2000 科目/深度 64/名称 120 字符与 480 字节/科目数组 4 MiB/快照 8 MiB/凭证 2000/分录 20000/明细 5000/响应 8 MiB/错误体 16 KiB。已独立验收源码 `101da9637647e2855ae5474e41978c8f2bb3a96a`（树 `a0d40926b8e49bb1a99cfcf9f6db2a0038845336`，父 `786b7c3a`），经 H-A-R1-A 针对性独立复验通过（P1-C1 匿名参数先于身份 旧 14/18 → 新 18/18；P2-D1 守卫码状态穿透 旧 47/48 → 新 0/48）；发布提交 `666c8177a5e0e6c268804cdd4b9313c1d26e779f`（树 `5a24b6f6f5d21e8fa7d4524f6510b8163059c606`，父 `e98f7f67`，仅文档）普通快进 `5dcf29a..666c817` 并回读一致，9 个产品 Blob 与 `101da96` 完全一致。全量 **568 项**通过、0 失败 0 跳过；三项接口 200、字节与公开服务完全一致、5 条业务 SELECT、0 写。性能参考（H-A 实测，非生产保证）：恰好 2000 科目 66.87 ms / 1 410 406 字节；最大合法组合 2 000 科目 + 2 000 凭证 + 20 000 行 425.84 ms / 1 410 498 字节。[#21](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/21) 保持开放（无登录会话，未改状态）。[发布说明](https://gogs.swut.cn/202401070931/accounting-training-platform/src/666c8177a5e0e6c268804cdd4b9313c1d26e779f/docs/3B-2H-release-notes.md)。**动态账簿读取链路（服务层 + HTTP）全部完成**；教师账套及凭证写接口、UI-06、动态财务报表、3B-3C 案例版本发布、学生动态实训均未开发。`master` 仍为 V0.2.2（`e4d12c8`），UI 分支仍为 `f5354ed` |

## 2026-12-12 · 3B-2W-W-R

动态账套初始化、凭证读写及正式生命周期、动态明细账/总账/试算平衡联动。业务发布 `fe7ebd4d49f98e6342d2c4e1658f0c8874812c20` 已快进回读一致。W-A 全量 788/788，W-A-S1 188 项中 187 通过、G-10 部分验证。[模块发布说明](https://gogs.swut.cn/202401070931/accounting-training-platform/src/fe7ebd4d49f98e6342d2c4e1658f0c8874812c20/docs/3B-2W-W-R-release-notes.md)

本轮为后端模块在 Gogs 业务开发分支的发布。整版发布及生产部署仍为后续活动。[#21](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/21) 核算范围已交付并关闭；[#22](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/22) 已登记后端依赖进度并保持开放；[#26](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/26) 已登记后端依赖进度并保持开放。

## 2026-12-12 · V0.3.0 第五次双线整合

本地和 Gogs 的业务、UI 分支均已快进至 `925d04051ef20c947c46307d177af0d64372aac7`（树 `6f6c08d5f2564e5e5acf647a336406ad29ae2b3d`）。Django 全量 788/788（67.551 秒）、真实 Chrome 89/89、动态会计 HTTP 58/58。空库应用 26 项迁移，两个第四轮历史库副本兼容，SQLite 完整性及外键检查通过，阻塞项 0。

本次发布范围为第五次双线整合开发分支。V0.3.0 整版发布及生产部署另行安排。 [第五次整合发布说明](https://gogs.swut.cn/202401070931/accounting-training-platform/src/925d04051ef20c947c46307d177af0d64372aac7/docs/integration/round5/release.md)

## 2026-12-13 · UI-06 正式关闭

人工确认 `feature/v0.3.0-ui` 的 `e6018973897c3fa2d10a13528f716d5861a258fb` 通过 UI-06-FINAL，批准关闭 UI-06。I1–I7 已全部关闭，F01–F08 通过，已知阻塞性缺陷全部关闭。8 组独立会计核对一致，凭证、明细账、总账和试算平衡数据一致。容量 JavaScript 11/11、金额 JavaScript 20/20、证据 SHA-256 73/73。全量 820/820 用例通过、0 项失败，1 次测试库清理异常经人工接受为非阻塞遗留，沿用原始日志和退出码。

## 2026-12-13 · V0.3.0 集成阶段正式归档

人工确认 INT-01、INT-02-A 及 R1／R2、INT-02-B 及 R1、INT-02-C、INT-02-D 全部通过，批准集成阶段正式归档。归档对象为分支 `integration/v0.3.0-ui06` 的 `a3486e908c15f4debd689c7b8196e810567d10c3`（树 `66a835b52f929e1db1dc849b57a5c63481284b90`）。旧库升级及恢复 10 项要求通过，22 张业务表 137 行保留，新增 6 项迁移成功，恢复后 22/22 张表内容一致。本轮只提交文档。

## 2026-12-14 · V0.3.0 FINAL–RELEASE

交付仓库从 `d56bdad25540da350f4327671cdc9d713246db22` 建立 `release/v0.3.0`。Python 3.12.14 文件型隔离 SQLite 执行完整 Django 套件 958 项通过；Node 前端金额、容量与报表三份专项套件通过；Chrome 复走新建案例至退回重提的教学流程。全新数据库迁移成功，V0.2.2 历史验收库副本及追加教学样本升级至 0010，原有字段、账套与附件保留，回读恢复库及附件 SHA-256 一致。生产 Waitress 回环演练通过，正式环境等待批准。

## 2026-12-17 · V0.3.0 最终交付版发布

按批准范围发布 **V0.3.0 最终交付版**。源码分支 `release/v0.3.0-final` 与注释标签 `v0.3.0` 均指向 `734891ee8831723bb64a5efb074e7d417018fde5`；Gogs Release 记录 ID 2，已发布、非草稿、非预发布。Release 页面上的最终版本说明、最终验收、生产部署、升级备份恢复和已知限制五个链接均返回 HTTP 200。Wiki 从 `5714e42` 快进到 `a1c002a0d29e2eca0bf0c6160bcba4331208783e`，远程引用、独立 fetch 和网页三项核验通过。四份附件（教师／学生操作手册 DOCX 与 PDF）下载后 SHA-256 与本地原件一致。未执行生产部署、迁移或数据库操作。

发布范围含教学资源中心、动态案例编辑与评分配置、动态实训闭环、动态财务报表与金额追溯、全站 UI 统一、信息层级与实训导航、教学演示资源（`seed_teaching_demo` 七套案例、两个班级、2 名教师、12 名学生、61 项任务）及本地体验入口 `start-demo.ps1`。

**本地分叉提示**：交付仓库本地 HEAD 为 `7bd2efff6d8ab7cab7cadd5feaf9f5e8db5f7297`，领先发布提交 `734891e` **2 个提交**（`88cb447`、`7bd2eff`，18 个文件、+384/−71，主要为教学 UI 模板）。交付仓库未配置任何 git remote，该分叉无法通过远端回读核对。

## 2026-12-19 · DATA-05 全量回归验收关闭

人工评审通过 DATA-05-R1 接续验收报告，批准归档并关闭 DATA-05。357 个源码及资源文件与验收快照逐文件哈希一致，1,025 个唯一用例全部具有有效验证结果。默认顺序 1025/1025、随机顺序 1025/1025（seed `20261219`）、跨模块组合 65/65，退出码均为 0；P0—P3 业务缺陷 0，环境类问题 2 项已解决。全量为文件型 SQLite 离线环境，阶段验收不等同于生产环境部署验收。

## 2026-12-20 · DATA-06 真实运行环境综合验收关闭

按用户批准关闭 DATA-06 并进入 DATA-07。A0–A7 全部完成，未发现 P0/P1 业务缺陷。范围为本机真实运行环境验收与交付准备，无业务代码修改。MySQL 兼容性与事务并发以隔离实例（MySQL 15388 + 独立 Kafka 命名空间）验证，真实历史库 13326 仅只读查询；SQLite 全量未重跑，沿用 DATA-05 结论。255 项证据 SHA-256 重新核验一致。校园网现场多设备验收、混合业务压力测试、正式服务管理与备份恢复演练转入 DATA-07。关闭凭据仅见于 `docs/DATA-06-close.md`，无独立 CLOSE 证据目录。

## 2026-12-21 · DATA-07-A5 并发正确性与容量验收关闭

人工评审通过 DATA-07-A5 接续验收报告，批准关闭 A5。A5-01～A5-07 七项全部通过。真实故障恢复 5 模式（consumer／web1／nginx／mysql／kafka）全部通过，最终 lag=0。九轮 20/50/100×3 全部 9/9：26,119 请求、2,324 尝试、0 超时、0 非预期错误。100 人 600 s 持续压测：48,264 请求、P95 2365.977 ms、0 超时、0 死锁。全量回归运行 1113／通过 1094／跳过 19／失败 0／错误 0／退出码 0；A5 定向运行 119／通过 100／跳过 19／失败 0／错误 0／退出码 0。关闭前独立重算证据 SHA-256 545/545 一致、0 缺失。

**DATA-07 阶段不连带关闭**：A6 备份与恢复演练、A2 正式环境恢复验证、真实校园网链路与生产部署验收仍未执行。100 人并发属已验证规模，不代表系统最大容量。

## 2026-12-21 · DATA-07-A6 备份与恢复演练关闭

2026-12-21 人工批准 DATA-07-A6-A 独立验收结果，正式关闭 A6。开发自验 8/8、独立验收 8/8。MySQL 8.0.23 在独立第三实例恢复 38 张表、467 行，结构及内容一致；Kafka 4.1.2 冷备份 278 个文件哈希一致，四条原始消息及两分区位点一致，历史指令幂等重放及新 A01 100 分提交、冷启动回读通过。A01/B01/动态实训、管理员登录、8 项 HTTP 及 Excel 核验通过。A6 原始证据 737/737、A6-A 独立验收证据 58/58 一致；五条已登记 MySQL 兼容性警告保留，新增阻塞缺陷 0。

**DATA-07 保持开放**。本次合成环境恢复点观察到无已确认数据丢失，备份 3.609 秒、恢复至应用就绪 19.0 秒为本机小数据集实测；正式环境恢复、校园网链路、生产部署和生产规模 RPO/RTO 仍待后续验收。S0、S1 已正式关闭，总收尾进度 40%（2/5），下一停点 A2 正式任务书。

## 2026-12-21 · DATA-07-A2 正式关闭

用户批准 DATA-07-R1 接续独立验收并关闭 A2。开发自验 8/8，原始证据 195/195，R1 证据 241/241，最终完整性 16/16，关闭核验 12/12。完成本机正式默认校园入口启停、应用恢复、隔离冷备副本消费积压及 Kafka/MySQL 后端故障恢复，正式业务库及历史教学库一致性通过。关闭记录 docs/DATA-07-A2-close.md；完整归档 DATA-evidence/DATA-07/A2-CLOSE/。

## 2026-12-21 · V0.3.0-FINAL 提前交付准备

本地环境预检 18/18 通过；最新全量离线回归运行 1113、通过 1094、跳过 19、失败 0、错误 0，冷备份、配置快照及现场验收清单完成。F1—F4 执行和阶段关闭完成度 1/4（25%，仅 F1 完成，其余阶段部分完成）。

**项目收尾进度 60%（3/5）**，S0、S1、S2 已关闭，S3 真实校园网及生产部署验收延期至 2026-12-22，等待现场验收；S4 和最终发布批准待执行。DATA-07 整体保持开放，DATA-08 仅无依赖工作提前准备。详见 DATA-evidence/DATA-08/FINAL-DELIVERY/report.md。

## 2026-12-22 · V0.3.0 Linux 现场验收关闭

Linux 现场 17/17、Windows 现场 40/40；用户批准 S3 关闭。目标库 0014～0017 迁移成功、6055 账号（管理员 1）、168 班；三角色及校园网通过，四服务正常停启恢复、enabled/active，Linger=yes；正式消费组零积压、应用 DML 权限。Linux Nginx、HTTPS、整机重启未实测。

S3 正式关闭，S4 整体审查完成，执行 100%（5/5），正式关闭 80%（4/5）。DATA-07 整体待关闭审批，最终发布待批准。

## 2026-12-22 · DATA-07 正式关闭及 DATA-08 最终交付准备

用户批准 S4 整体审查，S0～S4 全部正式关闭，执行及关闭 100%（5/5）。已部署 Linux 包 396 项内部复核，384 源文件一致；两包外层 SHA-256 一致。DATA-08 交付准备 4/4 完成，最终交付评审及发布批准待后续。

## 2026-12-22 · DATA-08-R2-NGINX 并发数据一致性补充验收

N0～N7 完成。审查现有锁／幂等／Kafka／Nginx 实现发现 3 项缺口并最小范围修复：MySQL 1213 死锁整事务有限重试（`platform_config/db_errors.py`）、锁等待 1205 返回 503 + `Retry-After`（`platform_config/db_busy.py`、`DatabaseBusyMiddleware`）、Kafka 回执幂等。在真实 MySQL 8.0.23 + 双 Waitress + Nginx 1.26.2 隔离栈验证 12/12 场景通过（同凭证并发 200/409、同任务重复提交仅 1 次、跨账套并行、锁等待 503 `voucher_busy`、死锁重试成功、杀进程释放锁、重复投递 1 条回执、Nginx 崩溃不重放非幂等请求）；定向 49 项、teaching+practice 1112 项通过。仅本机隔离环境，未触碰正式库与正式服务。

## 2026-12-22 · DATA-08-R2-NGINX-PROD 正式部署准备（P0～P4）

P0 复核 R2 正式证据 18 文件校验和及 12/12 场景；P1 剩余一致性风险 5/5（应用死锁重试、503 中间件真实链路、Kafka 故障补偿）；P2 新增 `deploy/linux/prod/` 预检／部署／回滚脚本与 `accounting-web@.service`、Nginx 配置，`bash -n` 与 dry-run 通过；P3 隔离环境单 Waitress 与 Nginx 双 Waitress 10/30/60/100/200 并发同口径对照；P4 沿用 R1 备份方案并补充新拓扑对象与回滚清单。**P5 正式部署未执行**（服务器当时 SSH 不可达），生产仍为原单 Waitress 8444 拓扑。

## 2026-12-22 · DATA-08-GIT 最终发布候选与 G3 关闭

G0～G2 已批准；G3 经 132/132 证据、610 候选文件、398 项逐文件记录、5 项生产补丁复核正式 CLOSED。G3 全量 Django 1125 项（1106 通过、19 MySQL 专项跳过、0 失败/错误），真实 MySQL 定向 89/89、隔离 R2 12/12、P1 5/5、工具 57/57、P3 双拓扑冒烟 240/240 操作通过。现场只读复核（2026-12-22 13:04 UTC）：生产 388 项运行源码与原服务器归档全部一致；8444 由 `accounting-web.service` 持有，8443 属遗留 `accounting-campus.service`，8000 为遗留 loopback 进程。本地候选在 `7bd2eff` 基础上固化：G4 源码提交 `f6bf66a`（含 WorkBuddy 生产补丁、R2 修复、双 Waitress/Nginx 配置与部署保护修正），随后 `2210598` 记录 G3 关闭与待发布基线。候选**未打标签、未发布、未部署**；`v0.3.0` 标签仍指 `734891e`，`master` 仍为 V0.2.2。

## 2026-12-23 · 源码推送 Gogs 与 Linux 交付包 R1

- `DATA-08-release-candidate` 的 `release/v0.3.0-final` 快进推送 Gogs（`7bd2eff..2210598`，7 个提交、269 文件变更），回读与独立克隆校验 HEAD `2210598`、树 `7ff8d7ce…`、1019 文件一致；`master`、feature 分支与 `v0.3.0` 标签未动。
- 基于 `2210598` 重建 Linux 交付包 `Linux-delivery-v0.3.0-20261222-R1/accounting-v030-linux.tar.gz`：410 项（408 源文件 + `SHA256SUMS` + `SOURCE-MANIFEST.json`），4,627,704 字节，sha256 `7f6fc2e0e928e9ef59ffce67f2d2a77982ad89978d260bcd0063928a061a0998`，`deploy/linux/prod/*.sh` 为 0755。相对旧包新增 11 项源码（`db_errors.py`、`db_busy.py`、`archive_legacy_classrooms.py`、相关测试、`deploy/linux/prod/` 6 项）与 2 项 R2-NGINX-PROD 运维文档。核验：SHA256SUMS 409/409、SOURCE-MANIFEST 408/408、`sha256sum -c`、敏感扫描、`bash -n`、`compileall`、登录测试 4/4、定向 14/14、`manage.py check` 均通过。旧包原样保留。
- 设计（未实施）：K8s 迁移 D1 设计文档完成，阶段一主机 Nginx 8444 → 双 Waitress 8001/8002，阶段二 k3s（Deployment web×2 + consumer×1、Service、Ingress、migrate Job、PDB、NetworkPolicy、`/healthz` `/readyz`、preStop 5s + grace 75s，数据层方案 A 外部 MySQL/Kafka 或 B 集群内 StatefulSet），6 个决策点待确认。
- 本 Wiki 基于远端 `a1c002a` 合并并推送本轮更新。
