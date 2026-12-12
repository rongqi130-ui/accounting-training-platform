# V0.3.0 第五次业务与 UI 双线整合 · Stage-02 独立验收

2026-12-12（北京时间）

**通过。阻塞项 0，满足 Stage-03 开工条件，提交人工审核。** 已在 Stage-02 完成后停止，Stage-03 尚未启动。

## F01 基线与隔离环境

| 对象 | 核对结果 |
| --- | --- |
| 整合分支 | `integration/v0.3.0-round5` |
| 固定候选 | `fe7ebd4d49f98e6342d2c4e1658f0c8874812c20` |
| 候选 Git 树 | `889a846a71f44dbb38d79bf712ff28e59f164ab2` |
| 已验收产品提交及树 | `5400cb2a1d849fa6b32eb4dcfcc1278fcfc10e40` · `4134c2645f73455c93a68e63e57cced251ecf360` |
| Stage-01 实际工作树 | `E:/software/codex/.codex/worktrees/v030-integration-05/v030-resource-center`，开工与收尾均干净 |
| 业务线 → 候选 | `fe7ebd4`，同一提交，独有提交 0 / 0 |
| UI 线 → 候选 | `f5354ed228bdfef038ba521b91f09b0072c7ca2a`，为候选祖先，独有提交 0 / 53 |
| 已验收产品 → 候选 | 直接父子提交。变化为新增四个 W-R 归档文件和修改开发日志，共五个发布文档路径 |
| 运行环境 | Windows，Python 3.10，Django 5.2.20，SQLite；Chrome 158.0.8127.108，独立配置，回环 HTTP |
| 数据库与附件 | 外部设置覆盖并校验实际工作树与 SQLite 路径。运行根目录为 `E:/software/kuaiji/v030-dev-env/integration-05-stage02/`，各独立运行使用其下的 SQLite 库、`attachments/` 及 `uploads/`。候选树默认位置没有 SQLite 文件 |

正式数据库未连接。开工复读了 Stage-01、W-R、W-A、W-A-S1 报告，逐份复算原清单，匹配 **13、18、690、9** 项。原 W-A-S1 结论为 188 项中 187 通过、1 部分验证，WA-D01 判定撤销，G-10 界面提示按原裁决延期至 UI-06。 [Git 基线](results/baseline.json) · [候选收尾](logs/candidate-final.log) · [前置证据复算](results/inherited-evidence.json) · [外部设置](scripts/round5_settings.py)

## F02 全量自动化

| 检查 | 结果 |
| --- | --- |
| Django 全量发现和实际执行 | **788 / 788 通过**；失败、错误、跳过均为 0；退出码 0 |
| 执行时间 | 18:24:34 至 18:25:44；Django 计时 **67.551 秒**，进程总耗时 **69.452 秒** |
| Django 系统检查 | 0 个问题，退出码 0 |
| 模型迁移一致性 | `makemigrations --check --dry-run` 无变化，退出码 0 |
| Git 空白错误检查 | 候选与产品提交的差异、当前工作树差异均通过 |

全量命令为 `manage.py test --noinput --verbosity 2`。子进程继承外部设置目录和实际候选工作树组成的绝对 `PYTHONPATH`，日志包含跨进程草稿、墓碑和快照一致性等用例的执行记录。Django 默认测试库实际为隔离内存库 `file:memorydb_default?mode=memory&cache=shared`。测试源码及断言按固定候选原样运行。 [完整回归日志](logs/full-regression.log) · [计时与统计](results/full-regression.json) · [Django 检查](logs/django-check.log) · [迁移一致性](logs/migration-consistency.log)

## F03 SQLite 迁移与历史数据

| 数据集 | 实测结果 |
| --- | --- |
| 隔离新空库 `fresh.sqlite3` | 从零应用 26 项迁移。完整性为 `ok`，外键违规 0 |
| 第四轮合成教学库副本 `round4-teaching.sqlite3` | 33 张表，232 行（含 Django 元数据）。保留 5 名合成用户、1 班、3 条选课、2 次发布、4 项任务、2 条自主实训及案例和评估关系 |
| 第四轮含墓碑副本 `round4-tombstones.sqlite3` | 33 张表，247 行（含 Django 元数据）。保留账套 1、动态凭证 2、分录 5、墓碑 1，并保留附件索引、A01 提交及 B01 过账等关联行 |

两个历史来源分别为第四轮 `integration-04-browser/state/browser.sqlite3` 和 `integration-04/state/tomb-restored2.sqlite3`，均通过 SQLite 只读连接备份到独立库。第四轮发布至本候选没有迁移文件差异，两个副本执行候选 `migrate` 均返回 **No migrations to apply**，迁移集合与空库的 26 项相同。逐表完整行哈希、行数、SQLite 表和索引等结构、动态账套/凭证/分录/墓碑外键定义、完整性及外键结果均相同。两个副本执行前后数据库文件哈希完全一致，历史源文件哈希也一致。 [结构与逐表数据](results/database-compatibility.json) · [空库日志](logs/db-fresh-migrate.log) · [教学库日志](logs/db-round4-teaching-migrate.log) · [墓碑库日志](logs/db-round4-tombstones-migrate.log)

## F04 真实 Chrome 教学回归

真实 `chrome.exe` 使用 CDP 连接本地候选服务。浏览器通过真实登录、页面控件、表单提交及前端自动保存执行流程。业务流程 **54/54** 断言通过，导航及错题补核 **35/35** 通过，共 **39 张原始截图**。抽看 12 张关键页面截图，桌面覆盖中未见严重布局异常。浏览器捕获的未处理 JavaScript 异常及业务 HTTP 错误均为 0。浏览器和回环服务已结束。 [流程及网络记录](results/a04-chrome.json) · [导航及错题记录](results/ui-navigation.json) · [截图总览](chrome/review-contact-sheet.png)

| 覆盖 | 实测 |
| --- | --- |
| UI-01、UI-02 与资源编辑 | 教师教学工作台、学生学习工作台、教学资源中心均可打开。教师新建案例并保存模拟企业资料，刷新回填，案例完整性检查页可打开。学生侧栏可进入自主实训、历史成绩及错题记录 |
| A01 班级实训、UI-05 | 教师通过班级发布表单创建任务。学生录入三笔 600.00、2,000.00、500.00 元，借贷各 3,100.00 元；保存草稿至版本 1，重开回填，提交后库状态为 `submitted` 且生成唯一提交记录。教师打开已提交凭证及账簿报表 |
| 自主实训、UI-03 至 UI-05 | 从案例目录开始 A01，编辑后自动保存至服务端版本 1，实训中心出现继续入口，重开回填，正式提交得 **100/100**。历史列表链接回到本次成绩页，评分明细可见。另提交借贷平衡但金额错 1 元的样本，得 **83/100**，错题列表与详情显示实填 601.00 和参考 600.00 |
| B01 财务分岗 | 教师分配制单、审核、出纳。任务经过 `ready → review → payment → paid`，教师回看已登记结果。库内付款 1,200.00 元，回执 `B01-02`，过账 1 条 |

[教师工作台](chrome/z02-01-teacher-dashboard.png) · [学生工作台](chrome/student-dashboard.png) · [案例编辑器](chrome/resource-editor.png) · [A01 凭证](chrome/z02-06-filled.png) · [自主实训成绩](chrome/nav-result.png) · [错题详情](chrome/nav-mistake-detail.png) · [B01 教师复查](chrome/z04-10-teacher-view.png) · [教学业务数据库对账](results/chrome-db-reconciliation.json)

## F05 动态会计集成回归

经真实回环 HTTP、Session 与 CSRF 完成新建案例、校验完整性、初始化同一账套及完整凭证生命周期，**58/58** 断言通过。案例为办公用品采购。期初银行存款借方和实收资本贷方各 10,000.01 元。独立预期为借管理费用 100.01 元、贷银行存款 100.01 元，发生后银行存款贷方发生额为 100.01 元，期末借方余额为 9,900.00 元。

| 检查点 | 数据库状态 | 银行明细账 / 总账 / 试算平衡实测 |
| --- | --- | --- |
| 创建与保存草稿 | `draft`，修订 0 → 1，独立库查询核对两条分录；详情 GET 回读更新摘要 | 明细 0 条；银行期末 10,000.01；本期借贷各 0.00 |
| 正式提交 | `ready`，修订 2 | 银行明细 1 条、贷 100.01；银行期末 9,900.00；试算本期借贷各 100.01 |
| 退回草稿 | `draft`，修订 3，原分录仍在 | 明细 0 条；银行期末 10,000.01；本期借贷各 0.00 |
| 重新提交 | `ready`，修订 4 | 明细恢复 1 条；银行期末 9,900.00；试算本期借贷各 100.01 |

沿用 W-A 与 W-A-S1 已验收的契约、并发、读写容量和异常范围。当前动态会计路径由已发布 HTTP 接口验证。首次验收探针误把 GET 凭证详情按变更响应的外层字段解析，导致脚本退出。保留原始日志，在新隔离库用正确的顶层详情结构重跑并通过。 [最终 HTTP 与会计原始记录](results/dynamic-http.json) · [重跑日志](logs/dynamic-probe.log) · [首次探针异常](logs/dynamic-probe-attempt1.log)

## F06 保护资产与裁决

Stage-02 开收工两次核对 **42,463 个保护文件**及四个仓库的 HEAD、分支、状态、索引、引用、stash、工作树登记。两次快照与 Stage-01 收尾一致，业务线、UI 线、稳定线、Wiki、已登记正式库、附件和历史资产均通过指纹核查。整合候选仍为固定提交且工作树干净。无 Gogs 推送、Wiki 或工单写入。 [开工核查](logs/protection-before.log) · [收尾核查](logs/protection-after.log)

| 裁决类别 | 事项 |
| --- | --- |
| 阻塞 | **0**。全量、数据库兼容、既有教学流程、动态会计账务与保护资产全部通过 |
| 非阻塞观察 S02-N01 | Chrome 请求站点图标 `/favicon.ico` 返回 404。业务页面、表单、数据与导航均正常，登记本报告供人工裁决 |
| 原批准延期 | UI-06 及 G-10 容量界面提示；动态账务本轮通过现有接口验证 |
| 验证范围 | 代表性桌面 Chrome 和本地 SQLite，生产部署、其他浏览器及全量视觉复审未列入本轮验收 |

满足 Stage-03 开工条件。候选源码、分支及发布状态保持在本阶段基线，等待人工审核。 [证据 SHA-256 清单](evidence-manifest.sha256)
