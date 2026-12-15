# 大数据与会计综合实训教学平台

面向「大数据与会计」课程。教师发布模拟案例、跟踪进度并评阅。学生完成账务练习和分岗协作。

| 模块 | 首版目标 |
| --- | --- |
| 共享教学 | 班级、小组、案例发布、任务进度与教师反馈 |
| 基础会计实训 | 原始单据识读、凭证录入校验、账簿与试算平衡 |
| 财务分岗实训 | 制单、审核、出纳交接、退回重提与操作留痕 |

v0.1.0 的两类案例可在本地完整演示，课堂试用待安排。A01 支持凭证录入、总账、试算平衡表及两张简式财务报表。B01 支持三人分岗、审核退回、模拟付款、账务结果和交接留痕。两个案例共用班级、发布任务和教师评阅。

## V0.3.0 最终发布候选

V0.3.0 整合教学业务、动态财务报表与金额追溯、全站新版 UI 及教学演示资源，形成可本地直接体验的最终候选。

- **全站新版 UI**：深色侧边导航、蓝白主题与统一工作台外壳覆盖教师工作台、班级管理、任务发布与审阅、教学资源中心、动态会计工作台、学生工作台、自主实训、错题记录、A01/B01 实训、登录页及 404/403/500 错误页。已验收页面保持原有设计。
- **信息层级与实训导航**：自主实训、历史成绩、错题记录统一为面包屑 / 标题 / 统计三层；A01 凭证与自主实训侧栏按「实训资料 / 凭证录入 / 检查与提交」组织，并根据滚动、输入聚焦与点击高亮当前操作。
- **动态教学闭环**：教师可在教学资源中心创建动态案例，录入科目、期初、经济业务、原始凭证与标准分录，检查 K0 标准报表后冻结发布和布置任务。学生使用独立账套制单、查看账簿和报表并提交评分；教师可审阅、退回并保留各次历史作答及成绩。
- **两种报表模式**：支持 K0 系统生成报表和学生独立编表。系统生成模式只计凭证分；独立编表默认凭证 60%、报表 40%，以任务实际冻结配置为准。报表金额可追溯到真实凭证。
- **教学演示资源**：`seed_teaching_demo` 初始化七套教学演示案例（内置 A01、B01 与五套由 K0 黄金账例转换的 DEMO-A02 至 DEMO-A06）、两个班级、2 名教师与 12 名学生演示账号、61 项任务及真实提交、成绩、错题与草稿；重复执行幂等，已有数据与密码不被覆盖，生产配置拒绝执行。
- **本地一键体验**：`start-demo.ps1` 使用独立隔离演示数据库启动，默认仅监听 `127.0.0.1`，首次启动可按需初始化演示资源，后续启动保留已有数据。

- [V0.3.0 最终版本说明](docs/release-v0.3.0-final.md)
- [RELEASE-FINAL-INT 最终验收报告](docs/release-final-acceptance.md)
- [教学演示资源与体验指南](docs/release-demo/README.md)
- [生产部署准备](docs/release-deployment.md)
- [数据库升级、备份与恢复](docs/release-upgrade-restore.md)
- [首版已知限制和后续扩展](docs/release-known-limitations.md)
- [开发计划与开发日志](docs/development-plan.md) · [日志](docs/development-log.md)

正式发布须经批准。本候选使用 Python 3.12、Django 5.2 和 SQLite 验证，生产入口使用支持 HTTPS 反向代理的 Waitress。演示资源仅用于隔离演示环境，正式生产环境不得执行演示数据初始化。

## V0.2.2 学生自主实训

学生从顶部「自主实训」进入，可按分类筛选或按案例编号、标题及说明搜索。当前开放 A01，每人每案例保留一份进行中的个人账套。

凭证输入停止约 1.5 秒后自动保存，未填完的有效草稿也可保存。页面显示保存状态，离开页面或退出登录前会等待保存。断网时可保留当前页面，恢复网络后自动重试，也可点击「重试保存」。「保存进度并返回」仍可手动使用。

同时打开同一账套时，每个标签页保留各自的待保存内容。刷新当前标签页可恢复同版本草稿。遇到版本冲突，点击「加载服务器草稿」比较差异，再选择保留服务器草稿或用本机草稿继续。打开新标签页后，可通过「查看本机其他草稿」手动读取旧草稿。

提交后可查看得分、逐项答案解析、账簿及报表。个人错题本汇总已完成练习中的扣分项。结果页有同案例的进行中账套时提供「继续实训」，否则提供「再练一次」。历史分数保持原记录。

自主成绩和教师发布任务分别保存。B01 由教师通过班级任务发布，继续按三人分岗执行。升级已有本地数据库时执行下面的迁移命令，已初始化的演示账号可直接登录。

## V0.3.0 第一阶段 · 教学资源中心

在 `feature/v0.3.0-resource-center` 分支应用数据库迁移后，教师可从顶部「教学资源中心」查看内置案例和自己的草稿，按分类和发布状态筛选，也可按编号、名称和内容搜索。可以新建、编辑、复制及归档草稿，管理自己的分类。

A01、B01 继续从班级发布。A01 自主实训沿用原入口。V0.2.2 为本候选的上一稳定版本。

## V0.3.0 第二阶段 · 动态会计案例编辑

在功能分支运行数据库迁移后，从自己的案例详情进入「编辑会计内容」。按步骤填写模拟企业、会计期间、科目与期初余额、经济业务、原始凭证和标准分录。各步骤可单独保存草稿，最后通过「完整性检查」定位缺项和不平衡的金额。

每张教学单据可关联一个 PDF、PNG 或 JPEG 附件，上限 2 MiB。草稿、附件、标准分录及知识点解析仅由案例所属教师访问。

## V0.3.0 第三阶段 A · 评分配置

从本人案例详情或编辑步骤进入「评分配置」，可为业务设置满分、科目权重、借贷方向权重、金额权重及部分给分规则。点击「测试评分」可输入模拟分录，查看按已保存配置计算的得分和扣分原因。结果仅供本次教师测试。

## V0.3.0 UI-06 · 教师动态凭证试运行

出现「保存结果待确认」时，建议在原录入标签页核对并处理。待确认期间避免复制列表标签页继续录入。若原页未显示待确认请求，先检查其他相关标签页及同一账套的凭证列表，避免重复录入。[操作说明](docs/ui-06/UI-06-I2-known-limitations.md)

试运行限于已验证的 Windows Chrome 环境。部署前按清单核对并处理旧版待确认请求。[部署与升级清单](docs/ui-06/UI-06-I2-upgrade-checklist.md)

## 本地运行

本地演示在 Windows PowerShell 中运行，使用 Python 3.12（兼容 3.10+）和 Django 5.2。

### 一键演示（推荐）

首次准备虚拟环境并安装依赖后，直接运行启动脚本：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File .\start-demo.ps1
```

脚本行为：

- 数据库、附件与上传临时文件位于独立目录 `.demo-state`（可用 `-StateDir` 指定其他隔离目录），不会读取或覆盖仓库根目录的 `db.sqlite3`，也不依赖其他开发仓库的运行数据库。
- 首次启动检测不到演示数据时，会提示输入演示密码（至少 12 位）并执行 `seed_teaching_demo --confirm-isolated-demo`；之后启动检测到已有演示数据即直接复用，不重复初始化、不重置密码。
- 默认仅监听 `127.0.0.1:8000`，可用 `-Port` 修改端口；`-SkipSeed` 可跳过首次初始化。
- 也可指定已有解释器：`.\start-demo.ps1 -Python "C:\Path\To\python.exe"`。

打开 [本地教学平台](http://127.0.0.1:8000/) 登录，演示密码为初始化时设置的密码。

- **教师 `demo_teacher`**：会计实训一班，含五套动态演示案例（独立编表与系统生成报表）、任务进度、学生成绩、退回重审与金额追溯。二班教师为 `demo_other_teacher`。
- **学生 `demo_student01` 至 `demo_student12`**：覆盖已提交、退回重交、已退回、已通过、草稿、进行中与未开始状态；`demo_student01` 含制造企业独立编表 100 分、自主实训历史成绩 83/100 与错题记录。
- 完整账号场景见 [教学演示资源与体验指南](docs/release-demo/README.md)。

### 手动初始化（隔离演示库）

如需手动控制数据库位置，可使用隔离演示配置：

```powershell
$env:TEACHING_DEMO_STATE = "E:\path\to\isolated-demo-state"
.\.venv\Scripts\python.exe manage.py migrate --settings=platform_config.settings_demo
.\.venv\Scripts\python.exe manage.py seed_teaching_demo --confirm-isolated-demo --settings=platform_config.settings_demo
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000 --settings=platform_config.settings_demo
```

`seed_teaching_demo` 需要交互输入或通过 `TEACHING_DEMO_PASSWORD` 提供至少 12 位的演示密码，仅对新建演示账号生效；生产配置（`platform_config.settings_production`）下拒绝执行。

### 基础演示（旧流程）

`seed_demo` 仍保留，用于创建最小账号、班级与小组集合，写入默认 `db.sqlite3`：

```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

- 用 `demo_teacher` 登录，进入会计实训一班，发布 A01 个人任务和 B01 小组任务。
- 用 `demo_student01` 登录，在 A01 填制凭证并查看报表。
- 用教师账号打开第一组 B01 任务的分岗工作台，分配 `demo_student01` 制单、`demo_student02` 审核和 `demo_student03` 出纳。分别登录完成申请、审核和模拟付款。
- 切回教师账号查看两个案例的结果，在任务详情中退回或通过。退回需要填写理由，历史提交与反馈可回看。

演示命令同时创建会计实训二班及其独立教师账号 `demo_other_teacher`。发布按当时的名单生成任务，小组案例要求每位学生已分组且每组恰好三人。首个小组任务发布后锁定分组，避免事后变更分组带来历史作答访问变化。

使用 `.\.venv\Scripts\python.exe manage.py test` 运行回归测试。设置 `K0_FINAL_FIXTURE_REPO` 指向包含黄金账例提交的仓库可执行全部 K0 用例。升级前可运行 `manage.py check` 和 `manage.py makemigrations --check --dry-run` 检查配置和迁移一致性。

## 开发文档

- [软件需求](docs/requirements.md)
- [教学业务流程](docs/workflows.md)
- [开发计划与版本迭代](docs/development-plan.md)
- [开发日志](docs/development-log.md)
- [V0.3.0 第一阶段验收](docs/v0.3.0-phase1-acceptance.md)
- [V0.3.0 第二阶段验收](docs/v0.3.0-phase2-acceptance.md)
- [V0.3.0 第三阶段 A 验收](docs/v0.3.0-phase3a-acceptance.md)
- [V0.3.0 A-R1 专项修复](docs/v0.3.0-phase3a-r1-repair.md)
- [V0.3.0 A-R2 专项修复](docs/v0.3.0-phase3a-r2-repair.md)
- [V0.3.0 第一次双线整合](docs/v0.3.0-ui-round1-integration.md)
- [V0.3.0 3B-1A-R1 科目层级与附件修复](docs/v0.3.0-phase3b-1a-r1-repair.md)
- [V0.3.0 UI-03 自主实训中心验收](docs/ui-03/acceptance.md)
- [V0.3.0 第二次双线整合](docs/v0.3.0-ui-round2-integration.md)
- [全局 UI 设计规范](docs/ui-design/design-system.md)
- [版本变更](CHANGELOG.md)
- [A01 操作与验收手册](docs/a01-guide.md)
- [B01 操作与验收手册](docs/b01-guide.md)
- [首版联调与课堂试用清单](docs/v0.1-acceptance.md)
- [Gogs 工单](https://gogs.swut.cn/202401070931/accounting-training-platform/issues)
- [Gogs 里程碑](https://gogs.swut.cn/202401070931/accounting-training-platform/milestones)
- [Gogs Wiki 和当前开发进度](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/Home)
