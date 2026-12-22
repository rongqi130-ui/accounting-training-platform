# V0.3.0 最终版本说明

## 2026-12-22 · 后续发布候选说明

本文件后续章节保留 2026-12-17 v0.3.0 发布版的原始说明与验收链接。现行生产为 2026-12-22 Linux 单 Waitress 8444，实际源码 388 项已通过当前只读哈希核验。DATA-07 已 CLOSED，G3 正式 CLOSED。

G4 源码候选提交 f6bf66a75383e46507cb3e9a3c8bf6e1ecb9100e 在远端发布分支 7bd2eff 基础上包含全部生产补丁与隔离验证的 R2 修复。G3 全量 1125（1106 通过、19 MySQL 专项跳过且独立真实 MySQL 89/89 通过），R2/P1 17/17，双拓扑冒烟 240/240 操作。后续源码提交仅更新发布和部署说明。正式发布需独立授权，现有标签 v0.3.0 仍指向历史提交 734891e。新候选未部署，请参阅 [Linux 部署说明](../DEPLOY-LINUX.md) 和 [双 Waitress 部署准备](../deploy/linux/prod/README.md)。

本说明面向使用与部署 V0.3.0 最终发布候选的教师、学生和运维人员。最终集成仓库为 `v030-delivery`，分支 `release/v0.3.0-final`，来源与验收记录见 [RELEASE-FINAL-INT 最终验收报告](release-final-acceptance.md)。

## 1. 交付范围

V0.3.0 在保留既有教学业务的前提下，整合以下已验收能力：

- **教学业务闭环**：班级与小组管理、A01 个人实训、B01 财务分岗、自主实训、教学资源中心、动态案例编辑与评分配置、动态实训任务发布、学生独立账套、教师审阅退回与多次提交历史。
- **动态财务报表与金额追溯**：支持 K0 系统生成报表与学生独立编表；系统生成模式仅凭证计分，独立编表默认凭证 60% + 报表 40%；报表金额可追溯至真实凭证与规则。
- **全站新版 UI**：深色侧边导航、蓝白主题、统一工作台外壳覆盖教师与学生主要页面、登录页及 404/403/500 错误页；已验收页面保持原设计。
- **信息层级与实训导航修复**：自主实训、历史成绩、错题记录统一为面包屑 / 标题 / 统计三层；A01 凭证与自主实训导航按「实训资料 / 凭证录入 / 检查与提交」分组并高亮当前操作。
- **七套教学演示案例**：内置 A01、B01，以及由 K0 黄金账例转换的 DEMO-A02（商贸企业月度实训）、DEMO-A03（制造企业基础核算）、DEMO-A04（月末损益结转）、DEMO-A05（财务报表综合实训）、DEMO-A06（企业亏损专项实训）。
- **教学演示资源初始化**：`seed_teaching_demo` 创建 2 名教师、12 名学生、2 个班级、4 个三人小组、61 项班级布置任务，以及真实产生的提交、成绩、退回记录、凭证、报表草稿与自主实训错题；重复执行幂等，不覆盖已有数据与密码，生产配置拒绝执行。
- **本地体验启动**：`start-demo.ps1` 与 `platform_config.settings_demo` 使用独立隔离演示数据库，默认仅监听 `127.0.0.1`，首次启动可按需初始化，后续启动保留已有演示数据。

## 2. 本地体验

### 2.1 启动

在仓库根目录执行（Windows PowerShell）：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File .\start-demo.ps1
```

- 默认数据库：`.demo-state\usage.sqlite3`（可用 `-StateDir` 指定其他隔离目录）。
- 默认地址：`http://127.0.0.1:8000/`（可用 `-Port` 修改端口）。
- 首次启动且无演示数据时提示输入演示密码（至少 12 位，也可通过环境变量 `TEACHING_DEMO_PASSWORD` 提供）；仅对新建演示账号生效。
- 后续启动检测到已有演示数据时直接复用，不重复初始化、不重置密码。
- 脚本不会读取或覆盖仓库根目录 `db.sqlite3`，也不依赖其他开发仓库的运行数据库。
- `-SkipSeed` 可跳过首次初始化；`-Python` 可指定解释器路径。

手动方式（隔离演示配置）：

```powershell
$env:TEACHING_DEMO_STATE = "E:\path\to\isolated-demo-state"
.\.venv\Scripts\python.exe manage.py migrate --settings=platform_config.settings_demo
.\.venv\Scripts\python.exe manage.py seed_teaching_demo --confirm-isolated-demo --settings=platform_config.settings_demo
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000 --settings=platform_config.settings_demo
```

### 2.2 演示账号与体验场景

演示密码为初始化时设置的密码。完整状态矩阵与逐步体验路径见 [教学演示资源与体验指南](release-demo/README.md)。

| 账号 | 角色 | 推荐体验 |
| --- | --- | --- |
| `demo_teacher` | 会计实训一班教师 | 新版工作台与班级详情、教学资源中心七套案例、任务进度与成绩、独立编表/系统生成报表两种模式、退回与重审、学生账套金额追溯 |
| `demo_other_teacher` | 会计实训二班教师 | 内置 A01 提交与草稿审阅、B01 分岗待审核流程、跨班隔离 |
| `demo_student01` | 一班学生 | 制造企业独立编表已提交 100 分、A01 班级任务已提交、自主实训历史成绩 83/100 与错题记录 |
| `demo_student02` | 一班学生 | 制造企业任务「首次扣分 → 教师退回 → 修正后重新提交」两次历史 |
| `demo_student03` | 一班学生 | 制造企业任务与 A01 任务已退回，可修正后重新提交；自主实训进行中草稿 |
| `demo_student04` | 一班学生 | 制造企业实训中（已有部分凭证）；财务报表综合任务已提交 |
| `demo_student05` | 一班学生 | 制造企业草稿凭证 + 报表草稿；商贸企业系统生成报表任务已提交（可体验自动报表与金额追溯） |
| `demo_student06` | 一班学生 | A01 与动态任务从零开始，体验新版 A01 凭证录入导航 |
| `demo_student07`–`09` | 一班学生 | 月末损益结转、企业亏损专项实训（09 已退回待重做）、B01 第 3 组分岗 |
| `demo_student10`–`12` | 二班学生 | A01 班级任务（10 已提交、11 草稿、12 未开始）；B01 分岗；10 自主实训成绩与错题 |

## 3. 生产部署

生产部署沿用 [V0.3.0 部署准备](release-deployment.md)、[数据库升级、备份与恢复](release-upgrade-restore.md) 与 [首版已知限制](release-known-limitations.md)：

- 生产入口：`platform_config.settings_production` + Waitress 启动器 `python -m platform_config.serve_production --port 8000`，前置 HTTPS 反向代理，默认上游绑定 `127.0.0.1`。
- 生产检查：`python manage.py check --deploy --fail-level ERROR`、`makemigrations --check --dry-run`、`collectstatic --noinput`。
- 演示隔离：`start-demo.ps1`、`platform_config.settings_demo` 与 `seed_teaching_demo` 仅用于隔离演示环境；`seed_teaching_demo` 在 `settings_production` 下会直接拒绝执行，正式环境不得初始化演示账号、班级、任务或成绩。
- 生产数据目录、演示状态目录与本地 `db.sqlite3` 必须相互独立；密码、数据库与运行产物不纳入版本控制。

## 4. 本地与回归命令

```powershell
# Django 系统与迁移一致性
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run

# 全量测试（K0 黄金账例用例需指向包含固定黄金账例提交的仓库）
$env:K0_FINAL_FIXTURE_REPO = "E:\software\kuaiji\v030-release"
.\.venv\Scripts\python.exe manage.py test

# 演示资源专项
.\.venv\Scripts\python.exe manage.py test teaching.test_seed_teaching_demo

# 前端专项（Node.js）
node teaching\templates\teaching\accounting_ui\capacity.test.mjs
node teaching\templates\teaching\reports_ui\reports.test.mjs
node docs\ui-05-r1\scripts\amounts.test.js
```

## 5. 已知边界

- 生产部署检查仍保留 Django 对 HSTS 子域（`security.W005`）与 HSTS preload（`security.W021`）的可选提示，需部署方按正式域名策略确认。
- 界面验收以 Windows Chrome 桌面及已验收移动视口为准，其他浏览器与课堂并发容量需目标环境核验。
- 演示资源仅覆盖隔离演示；正式环境不得执行 `seed_teaching_demo`。
- 未推送远程、未合并 `master`、未操作正式数据库、未部署服务器。
