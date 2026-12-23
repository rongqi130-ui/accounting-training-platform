# 大数据与会计综合实训教学平台

面向「大数据与会计」课程的综合实训教学平台：教师发布模拟案例、跟踪进度并评阅；学生完成 A01 基础会计实训、B01 财务分岗实训与动态账套实训。

| 快照信息 | 值 |
| --- | --- |
| 文档整理时间 | **2026-12-23** |
| 源码基线 | `release/v0.3.0-final` @ `2210598`（2026-12-22） |
| 正式稳定版本 | **V0.2.2**（`master` @ `e4d12c8`，2026-12-06） |
| 最新正式发布 | **V0.3.0 最终交付版**（标签 `v0.3.0` → `734891e`，2026-12-17） |
| 当前交付候选 | `2210598`（G3 已关闭，**未打标签、未发布、未部署**） |
| 仓库可见性 | 私有（Gogs 为开发主库，本仓库为整理后的发布镜像） |

## 目录

1. [项目简介](#项目简介)
2. [版本与交付状态](#版本与交付状态)
3. [功能架构](#功能架构)
4. [技术架构](#技术架构)
5. [仓库结构](#仓库结构)
6. [文档导航](#文档导航)
7. [本地运行](#本地运行)
8. [测试与质量](#测试与质量)
9. [部署与运维](#部署与运维)
10. [版本时间线](#版本时间线)

## 项目简介

平台以 Python / Django 模块化单体实现，包含四个业务模块：

| 模块 | 职责 |
| --- | --- |
| `teaching` | 共享教学：班级、分组、案例资源中心、案例编辑与冻结发布、任务布置、动态账套与凭证、动态账簿与报表、评分与回读 |
| `basic_accounting` | A01 基础会计实训：凭证录入校验、账簿、试算平衡、简式财务报表 |
| `finance_roles` | B01 财务分岗实训：制单／审核／出纳三人分岗、交接、退回重提、模拟付款与操作留痕 |
| `practice` | 学生自主实训：个人账套、自动保存与多标签页草稿隔离、历史成绩、错题记录 |

`platform_config` 集中管理分环境配置（本地、演示、MySQL、校园网、Linux、生产）与 Waitress 启动入口；`deploy/` 提供 Linux 部署脚本与 systemd 单元；`tools/` 提供本地 MySQL／Kafka 监管与验收辅助工具；`tests/` 存放跨模块回归测试。

## 版本与交付状态

| 日期 | 版本／阶段 | 状态 | 说明 |
| --- | --- | --- | --- |
| 2026-12-05 | V0.1.0 | 历史版本 | 共享教学、A01 基础会计、B01 财务分岗首版 |
| 2026-12-06 | V0.2.0 / V0.2.1 / V0.2.2 | **稳定版** | 自主实训中心、自动保存、多标签页草稿隔离；`master` 停留在 V0.2.2 |
| 2026-12-15 | V0.3.0 | 已验收 | 教学资源中心、动态案例编辑与评分、动态实训闭环、K0 财务报表与金额追溯、全站 UI 统一、教学演示资源 |
| 2026-12-17 | V0.3.0 最终交付版 | 已发布 | 标签 `v0.3.0` → `734891e`；Gogs Release 与四份教师／学生手册已发布并核验 |
| 2026-12-22 | DATA-07（S0—S4） | **CLOSED** | 并发、容量、备份恢复、正式环境恢复、真实校园网与 Linux 部署验收全部关闭 |
| 2026-12-22 | DATA-08-R2-NGINX | 12/12 通过 | 真实 MySQL + 双 Waitress + Nginx 隔离栈并发一致性验证，修复 3 项缺口 |
| 2026-12-22 | DATA-08-R2-NGINX-PROD | P0—P4 完成 | 双 Waitress／Nginx 部署脚本、预检、回滚清单与并发对照；**P5 正式部署未执行** |
| 2026-12-22 | G3 | **CLOSED** | 全量 1125 项、真实 MySQL 定向 89/89、R2 12/12、P1 5/5、双拓扑冒烟 240/240 操作通过 |
| 2026-12-22 | DATA-08-GIT 候选 | 待发布 | `2210598` 含 R2 并发修复与部署脚本；未打标签、未发布、未部署 |
| 2026-12-23 | 交付包 R1 / 源码推送 / 文档整理 | 已完成 | Linux 交付包 R1 重建并核验；源码推送 Gogs；Wiki、工单与 GitHub 仓库整理 |
| 2026-12-23 | 反代应用适配（A1／A2） | 本地验证通过 | `serve_linux` 支持 `--host`／`--trusted-proxy`（CIDR）；新增 `/healthz` `/readyz`；真实 Nginx + 双 Waitress 本地冒烟 10/10；**生产 P5 未执行（服务器网络不可达）** |
| 2026-12-23 | 网络入口解绑与可选 IP 访问限制 | 本地验证通过 | 去除部署模板与脚本中对校园网 IP 的硬编码监听，Nginx 改为全接口 `listen 8444`，公开入口由 `ACCOUNTING_PUBLIC_ORIGIN` 决定；新增 `platform_config/ip_access.py` 可配置客户端 IP 白名单／黑名单（默认不限制）；全量回归 1159 项、本地冒烟 12/12 通过 |

**验收边界**：生产仍为 Linux 单 Waitress 8444 拓扑；待发布候选中的 Nginx + 双 Waitress 与 R2 修复仅在隔离环境验证。`master` 保持 V0.2.2，`v0.3.0` 标签保持指向 `734891e`。

## 功能架构

| 层次 | 能力 | 状态 |
| --- | --- | --- |
| 教师教学 | 班级与分组、教学资源中心、案例草稿与分类、模拟企业与科目、业务与原始凭证、标准分录、完整性检查、案例冻结发布与班级任务 | 已随 V0.3.0 发布 |
| 学生实训 | A01 个人实训、B01 三人分岗、自主实训、动态账套与凭证、两种报表模式、综合评分及历史 | 已随 V0.3.0 发布 |
| 评分与核算 | 案例版本关联的可配置评分、教师试评分、Decimal 明细、动态明细账／总账／试算平衡、K0 资产负债表与利润表、勾稽检查与金额追溯 | 已随 V0.3.0 发布 |
| 版本与权限 | 班级／角色／学生／账套隔离，草稿并发保护，自有草稿、答案、评分与附件权限，历史成绩保护 | 已随 V0.3.0 发布 |
| 会计工作台 UI | UI-01 至 UI-06：A01 凭证工作台、动态教师会计工作台、账簿与报表展示、全站统一外壳与响应式布局 | UI-06 于 2026-12-13 关闭 |
| 运行与交付 | MySQL + Kafka + Waitress + Nginx，隔离验收、备份恢复、Linux 部署与运维交接 | DATA-07 CLOSED；DATA-08 开放 |

## 技术架构

| 层次 | 方案 |
| --- | --- |
| 应用 | Python 3.12 / Django 5.2.20 模块化单体，服务端模板；业务模块 `teaching`、`basic_accounting`、`finance_roles`、`practice` |
| 数据库 | MySQL 8.x（`django.db.backends.mysql` + PyMySQL，`utf8mb4`，`STRICT_TRANS_TABLES`，read committed）；连接失败不回退其他数据库。SQLite 仅用于离线测试、本地演示与旧 Ubuntu 部署 |
| 异步事件 | Kafka 4.x（KRaft）+ `confluent-kafka` 消费者；校园形态要求 Kafka 启用且命名空间与库名一致 |
| 应用服务 | Waitress 3.0.2，默认 4 线程、`connection_limit=200`、`DrainGate` 优雅排空；支持 1/2/4/8 个 Web 进程；`serve_linux` 支持 `--host`（默认 `127.0.0.1`）与 `--trusted-proxy`（默认 `127.0.0.1`，支持 IP／CIDR 列表） |
| 健康探针 | `/healthz`（存活，不访问数据库，始终 200）；`/readyz`（就绪，`SELECT 1`，数据库异常返回 503）；匿名、无副作用、`Cache-Control: no-store` |
| 客户端 IP 访问限制（可选） | `platform_config/ip_access.py`：`ACCOUNTING_ALLOWED_CLIENT_IPS`／`ACCOUNTING_DENIED_CLIENT_IPS` 支持 IP／CIDR 白名单与黑名单，默认不启用（不限网络）；仅信任 `ACCOUNTING_TRUSTED_CLIENT_PROXIES` 的 `X-Forwarded-For`；`/healthz` `/readyz` 豁免 |
| 并发一致性（待发布） | MySQL 1213 整事务有限重试、锁等待 1205 返回 503 + `Retry-After`、`DatabaseBusyMiddleware`、Kafka 回执幂等 |
| 反向代理（待发布） | Nginx 全接口 `*:8444` → 双 loopback Waitress 8001/8002（`deploy/linux/prod/` 预检、部署、回滚脚本）；公开主机由 `ACCOUNTING_PUBLIC_ORIGIN` 决定，不绑定校园网 IP；应用侧 CIDR 可信代理中间件已实现并本地冒烟通过；生产当前仍为单 Waitress 8444，P5 未执行 |
| 容器化（规划） | K8s（k3s）设计文档完成，未实施：Deployment web×2 + consumer×1、Service、Ingress、migrate Job、PDB、NetworkPolicy、`/healthz` `/readyz` 探针 |

配置档位于 `platform_config/`：`settings.py`（基础）、`settings_demo.py`（隔离演示）、`settings_mysql.py`（MySQL）、`settings_campus_mysql.py`（Windows 校园网栈）、`settings_linux_mysql.py`（Linux 生产，强校验密钥／公开地址／Kafka 命名空间）、`settings_production.py`（生产，拒绝演示数据初始化）。

## 仓库结构

```text
.
├── README.md                  # 本文件：项目总览与导航
├── HISTORY.md                 # 项目时间线（按日期）
├── CHANGELOG.md               # 版本变更记录（按版本与日期）
├── DEPLOY-LINUX.md            # Linux 服务器部署说明（含当前生产基线）
├── AGENTS.md                  # 协作与开发约定
├── manage.py                  # Django 管理入口
├── requirements*.txt          # 基础／生产／Linux／Kafka 依赖
├── start-demo.ps1             # 本地隔离演示一键启动（Windows PowerShell）
├── start-campus.ps1           # Windows 校园网栈启动（MySQL + Kafka + Waitress）
├── start-mysql.ps1 / start-kafka.ps1
├── basic_accounting/          # A01 基础会计实训模块
├── finance_roles/             # B01 财务分岗实训模块
├── practice/                  # 学生自主实训模块
├── teaching/                  # 共享教学、动态案例、账簿报表与评分模块
├── platform_config/           # 分环境配置与 Waitress 启动入口
├── deploy/                    # Linux 部署：systemd 单元、Nginx 模板、双 Waitress 脚本
├── tools/                     # 本地运行监管与验收辅助脚本
├── tests/                     # 跨模块测试
├── docs/                      # 交付、设计、验收与证据文档（索引见 docs/README.md）
├── wiki/                      # Gogs Wiki 快照（12 页，2026-12-23）
└── .evidence/                 # 结构化证据清单
```

## 文档导航

文档按「入口 → 使用 → 交付 → 设计 → 验收 → 证据」分层组织：

| 层次 | 入口 | 内容 |
| --- | --- | --- |
| 总览 | [README.md](README.md) · [HISTORY.md](HISTORY.md) · [CHANGELOG.md](CHANGELOG.md) | 项目概览、按日期时间线、版本变更 |
| 文档索引 | [docs/README.md](docs/README.md) | 全部文档的分层索引（带日期） |
| 交付与使用 | [V0.3.0 最终版本说明](docs/release-v0.3.0-final.md) · [最终验收报告](docs/release-final-acceptance.md) · [演示资源指南](docs/release-demo/README.md) · [A01 手册](docs/a01-guide.md) · [B01 手册](docs/b01-guide.md) | 版本范围、验收结论、演示与操作手册 |
| 部署与运维 | [Linux 部署说明](DEPLOY-LINUX.md) · [双 Waitress 部署准备](deploy/linux/prod/README.md) · [生产部署文档](docs/release-deployment.md) · [升级、备份与恢复](docs/release-upgrade-restore.md) · [首版已知限制](docs/release-known-limitations.md) | 生产拓扑、部署脚本、备份回滚与限制 |
| 开发管理 | [开发计划](docs/development-plan.md) · [开发日志](docs/development-log.md) · [需求](docs/requirements.md) · [业务流程](docs/workflows.md) | 路线图、逐日记录、需求与流程 |
| 验收与证据 | [DATA-07 关闭记录](docs/DATA-07-close.md) · [DATA-08 交付准备](docs/DATA-08-final-delivery-preparation.md) · [R2 并发验收](docs/DATA-08-R2-NGINX-acceptance-report.md) · [R2 部署准备](docs/DATA-08-R2-NGINX-PROD-deployment-prep-report.md) · [备份计划](docs/DATA-08-R1-backup-plan.md) · [回滚清单](docs/DATA-08-R2-NGINX-PROD-backup-rollback-checklist.md) | 数据、并发、备份恢复与部署准备证据 |
| Wiki 快照 | [wiki/README.md](wiki/README.md) | 首页、架构、开发计划、日志、版本记录、已知问题、测试规范等 12 页 |

## 本地运行

### 一键演示（推荐）

需要 Python 3.12（兼容 3.10+）与 Django 5.2。首次准备虚拟环境并安装依赖：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File .\start-demo.ps1
```

脚本行为：

- 数据库、附件与上传临时文件位于独立目录 `.demo-state`（可用 `-StateDir` 指定），不读取或覆盖仓库根目录的 `db.sqlite3`。
- 首次启动检测不到演示数据时，提示输入至少 12 位演示密码并执行 `seed_teaching_demo --confirm-isolated-demo`；之后复用已有数据，不重复初始化、不重置密码。
- 默认仅监听 `127.0.0.1:8000`，可用 `-Port` 修改；`-SkipSeed` 跳过首次初始化。

打开 <http://127.0.0.1:8000/> 登录（演示密码为初始化时设置的密码）：

- 教师 `demo_teacher`（会计实训一班，含五套动态演示案例与任务、成绩、退回重审、金额追溯）；二班教师为 `demo_other_teacher`。
- 学生 `demo_student01` 至 `demo_student12`，覆盖已提交、退回重交、已退回、已通过、草稿、进行中与未开始状态。

完整账号与场景见 [教学演示资源与体验指南](docs/release-demo/README.md)。

### 手动初始化（隔离演示库）

```powershell
$env:TEACHING_DEMO_STATE = "E:\path\to\isolated-demo-state"
.\.venv\Scripts\python.exe manage.py migrate --settings=platform_config.settings_demo
.\.venv\Scripts\python.exe manage.py seed_teaching_demo --confirm-isolated-demo --settings=platform_config.settings_demo
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000 --settings=platform_config.settings_demo
```

`seed_teaching_demo` 需要交互输入或通过 `TEACHING_DEMO_PASSWORD` 提供至少 12 位密码，仅对新建演示账号生效；生产配置下拒绝执行。

## 测试与质量

```powershell
.\.venv\Scripts\python.exe manage.py test
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
```

- 全量回归在文件型 SQLite + 离线守卫下运行；最近一次完整记录为 2026-12-22 G3 的 1125 项（1106 通过、19 项 MySQL 行锁专项跳过、0 失败／错误），真实 MySQL 定向 89/89；2026-12-23 加入反代适配与可选 IP 访问限制后全量回归 1159 项通过（26 跳过、0 失败），其中 IP 访问控制与反代定向 34 项通过；同日全站统一为深色侧栏蓝白现代风 UI 后全量回归仍为 1159 项通过（26 跳过、0 失败），隔离演示库真实渲染逐页截图核验通过。
- 反代本地冒烟（不触碰生产）：

```powershell
.\.venv\Scripts\python.exe tools\local_nginx_proxy_smoke.py --nginx <nginx.exe 路径>
```

  脚本使用隔离 SQLite 演示库启动两个 Waitress 后端与真实 Nginx（配置镜像 `deploy/linux/prod/nginx-campus.conf`），验证 `/healthz`、`/readyz`、`/login/`、轮询、单后端故障转移与恢复、真实 `serve_linux` CLI 在数据库不可达时 `/healthz` 200／`/readyz` 503，以及启用 IP 白名单时未列入客户端返回 403 而 `/healthz` 仍可访问。
- 设置 `K0_FINAL_FIXTURE_REPO` 指向包含黄金账例提交的仓库可执行全部 K0 用例。
- 验收规范见 [Test-Acceptance.md](wiki/Test-Acceptance.md)；历史验收数据见 [docs/README.md](docs/README.md)。

## 部署与运维

生产环境为 Linux 用户级 systemd 服务：MySQL 8.0.46（13326）、Kafka 4.1.2、消费者与 Waitress，入口 8444。待发布的 Nginx + 双 Waitress 拓扑已具备预检、部署与回滚脚本，但尚未部署。

部署不绑定特定校园网 IP：Nginx 监听全接口 `8444`，公开主机／入口完全由 `accounting.env` 中的 `ACCOUNTING_PUBLIC_ORIGIN` 决定。若需限制来源 IP，可通过 Nginx `allow`/`deny` 或 `ACCOUNTING_ALLOWED_CLIENT_IPS`／`ACCOUNTING_DENIED_CLIENT_IPS` 按需开启，详见 [双 Waitress 部署准备](deploy/linux/prod/README.md)。

部署前请阅读：

1. [Linux 部署说明](DEPLOY-LINUX.md)（含当前生产基线、8444 实际归属与禁止停止的遗留服务）
2. [双 Waitress 部署准备](deploy/linux/prod/README.md)（前置条件、部署与回滚顺序）
3. [新一致性备份计划](docs/DATA-08-R1-backup-plan.md) 与 [备份回滚清单](docs/DATA-08-R2-NGINX-PROD-backup-rollback-checklist.md)

## 版本时间线

| 日期 | 里程碑 |
| --- | --- |
| 2026-12-05 | 项目初始化；共享教学、A01、B01 首版交付（V0.1.0） |
| 2026-12-06 | 自主实训与 V0.2.2 稳定版；V0.3.0 资源中心、案例编辑、评分引擎；UI-01 至 UI-03 |
| 2026-12-07 — 12-12 | 3B-1B／1C 动态凭证，3B-2A／2B／2H 明细账、总账、试算平衡与 HTTP 接口，3B-2W 动态账套与凭证后端，UI-04／UI-05，第四、五次双线整合 |
| 2026-12-13 | UI-06 关闭；V0.3.0 集成阶段归档 |
| 2026-12-14 | V0.3.0 FINAL–RELEASE：958 项套件、Chrome 教学闭环、隔离库升级恢复通过 |
| 2026-12-15 | 教学演示资源与本地一键体验；V0.3.0 验收记录 |
| 2026-12-17 | Gogs 发布 V0.3.0 最终交付版（`v0.3.0` → `734891e`） |
| 2026-12-19 — 12-21 | DATA-05 全量回归、DATA-06 真实环境验收、DATA-07 A5／A6／A2 与 S0 关闭 |
| 2026-12-22 | S3／S4 关闭，DATA-07 整体 CLOSED；DATA-08 准备；R2-NGINX、R2-NGINX-PROD、G3 关闭；DATA-08-GIT 候选 `2210598` |
| 2026-12-23 | 源码推送 Gogs；Linux 交付包 R1 重建；K8s D1 设计；Wiki 与工单整理；GitHub 文档整理发布；反代应用适配；网络入口解绑与可选 IP 访问限制 |

完整时间线见 [HISTORY.md](HISTORY.md)。

---

本仓库为整理后的发布镜像：源码与提交历史来自 `release/v0.3.0-final` @ `2210598`；文档索引、时间线与 Wiki 快照为 2026-12-23 新增。开发主库、工单与 Wiki 仍位于 Gogs（`gogs.swut.cn/202401070931/accounting-training-platform`）。
