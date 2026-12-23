# 版本变更

## 2026-12-23 · 全站统一为深色侧栏蓝白现代风 UI（仅本仓库）

- 按「现代风同步到 GitHub，Gogs 保持原样」的要求，仅在本仓库应用深色侧栏蓝白现代风（设计令牌：深色侧栏 `#13161c`、主蓝 `#0d368b`、画布 `#f6f7f9`、纸面 `#fff`、4px 圆角、13px 正文、224px 侧栏、48px 工具栏、高密度表格），不触碰 Gogs 开发主库 `release/v0.3.0-final` @ `2210598`。
- 采用「样式层手术」策略，保留 5110c52 以来的全部业务功能、DOM、JS 与模板增量，仅替换蓝天覆盖层：
  - `teaching/base.html` 移除 `classic.css`／`.campus` 蓝天顶栏注入，补齐 `page_styles`／`extra_styles`／`workspace_theme` 模板块占位；`dashboard.html` 改为继承根模板的 `.wb-rail` + `.wb-toolbar` 现代风工作台外壳，保留管理员、教师、学生全部功能入口与 `desk_content` 分支；`registration/login.html` 改为 `.login-shell`／`.login-intro`／`.login-form` 现代风登录页，保留 `form.role` 身份单选、`login_calculator` 计算器入口与院校名称。
  - `teaching/dashboard.css` 追加教学管理子视图（班级详情、教学班管理、任务表）的现代风兼容样式；`teaching/resources/index.css` 改写为现代风；`hd-training.css`／`hd-training.html`／`hd-roles.css`／`hd-practice.css` 全部去蓝天化，`hd-training.html` 清空蓝天横幅与卡通图标注入脚本；403／404／500 移除 `classic.css`／`campus.css` 与蓝天顶栏。
  - 为消除块名冲突，`accounting_ui` 系列把内层样式块改名为 `accounting_extra_css`，其子页面 CSS 正常在 `<style>` 内加载。
- 同步更新 UI 相关断言：`teaching/test_hd_training.py`、`finance_roles/tests.py`、`practice/tests.py` 的蓝天横幅断言改为现代风 `.wb-rail`；管理员首页导航不再出现学生专属「我的实训任务」；登录页保留院校名称。
- 验证：全量 Django 1159 项通过（26 跳过、0 失败）；使用隔离演示库真实渲染并 Chrome 截图逐页核验教师／学生首页、教学资源中心、教学班管理、班级详情、动态会计工作台、财务分岗、自主实训、任务详情、登录与 403 页面，统一呈现代风且无错位。

## 2026-12-23 · 网络入口解绑与可选 IP 访问限制（候选增量）

- 去除部署配置对校园网 IP 的硬编码绑定：`deploy/linux/prod/nginx-campus.conf` 改为全接口 `listen 8444;`／`server_name _;`，公开入口仅由 `ACCOUNTING_PUBLIC_ORIGIN` 决定；`preflight.sh`、`deploy-nginx-dual-waitress.sh`、`rollback-to-single-waitress.sh` 移除 `PUBLIC_IP` 默认值，改为从 `ACCOUNTING_PUBLIC_ORIGIN` 读取并仅用 `PROBE_HOST`（默认 `127.0.0.1`）做本地探针；`deploy/ubuntu/campus-http.sh` 的监听地址与 `ALLOWED_HOSTS` 改由 `ACCOUNTING_PUBLIC_HOST` 提供。项目不再绑定校园网 IP。
- 保留按 IP 限制访问的能力并改为可配置：`platform_config/ip_access.py` 新增 Django 中间件，读取 `ACCOUNTING_ALLOWED_CLIENT_IPS`（白名单）、`ACCOUNTING_DENIED_CLIENT_IPS`（黑名单）、`ACCOUNTING_TRUSTED_CLIENT_PROXIES`（可信代理，默认 `127.0.0.1,::1`），支持 IP／CIDR；默认三者皆空时不作任何限制。仅信任可信代理的 `X-Forwarded-For`，`/healthz` `/readyz` 始终豁免。
- `platform_config/serve_linux.py` 的可信代理中间件同时信任 `X-Forwarded-For`，`nginx-campus.conf` 转发 `$proxy_add_x_forwarded_for`，使反代后应用层可按真实客户端 IP 限制；Nginx 层同时提供注释式 `allow`/`deny` 模板。
- 新增 `teaching/test_ip_access.py` 18 项单测；全量回归 1159 项通过（26 跳过）；`tools/local_nginx_proxy_smoke.py` 扩至 12/12（含启用 IP 白名单时未列入客户端 403、探针仍可访问）；相关部署脚本 `bash -n` 通过。
- 说明：生产服务器当前网络不可达，P5 正式切换仍未执行；本次仅应用与部署模板改动及本地验证。

## 2026-12-23 · 反代应用适配（候选增量）

- `platform_config.serve_linux` 新增 `--host`（默认 `127.0.0.1`）与 `--trusted-proxy`（默认 `127.0.0.1`，支持逗号分隔 IP／CIDR 列表）；`platform_config/proxy_trust.py` 按 CIDR 匹配可信代理并保留原有 `X-Forwarded-Proto` 语义，默认行为与主机 P5 脚本完全兼容。
- 新增 `/healthz`（存活探针，不访问数据库）与 `/readyz`（就绪探针，执行 `SELECT 1`，数据库异常返回 503），匿名访问、无副作用、`Cache-Control: no-store`。
- 新增 `tools/local_nginx_proxy_smoke.py`：真实 Nginx 1.26.2 + 双 Waitress 轮询、单后端故障转移与恢复、`serve_linux` 数据库不可达时 `/healthz` 200／`/readyz` 503 本地冒烟通过。
- 修复 `teaching.test_voucher_discard_guard` 中时间戳微秒数字偶然包含 `"8.5"` 导致的假阳性失败。
- 新增 `docs/DEPLOY-K8S-D1-design.md`（Nginx 反代双 Waitress 与 Kubernetes 化设计 D1）。
- 说明：生产服务器当前网络不可达，阶段一 P5 正式切换（维护窗口）未执行；本次仅应用侧适配与本地验证。

## V0.3.0 后续交付候选 · 2026-12-22（待发布）

- 整合校园 MySQL/Kafka 运行、批量分页、统计及已通过现场验收的角色与历史教学班归档补丁。
- 保留 R2 并发一致性修复（1213 整事务有限重试、锁争用 503、回执幂等）及双 Waitress/Nginx 配置。
- G3 验证部署脚本正确加载 Linux MySQL 配置、确认 8444 实际归属且保护遗留端口、故障时恢复已有 Nginx 配置。
- G3 全量 1125 项、真实 MySQL 定向 89 项、真实 R2/P1 场景 17 项完成验证。该候选等待发布与部署授权；原 v0.3.0 标签保留。

## V0.3.0 · 2026-12-15

- 教学资源中心：教师创建、编辑、复制、归档与发布动态案例，管理案例分类；冻结版本后布置班级任务。
- 动态案例编辑与评分配置：按步骤维护企业信息、会计期间、科目期初、经济业务、原始凭证与标准分录，支持完整性检查、附件及评分规则测试。
- 动态实训闭环：学生使用独立账套制单、查看账簿与试算平衡、编制报表并提交；教师审阅、退回并保留多次提交历史与成绩。
- 动态财务报表与金额追溯：支持 K0 系统生成报表和学生独立编表；报表金额可追溯到真实凭证与规则。
- 全站 UI 统一：以已验收工作台为基准统一深色侧栏、蓝白主题、工具栏、卡片、表格、表单、状态标签、空状态与 404/403/500 错误页，补齐移动端响应式布局。
- 信息层级与实训导航：自主实训、历史成绩、错题记录改为面包屑 / 标题 / 统计分层；A01 凭证与自主实训按「实训资料 / 凭证录入 / 检查与提交」分组并高亮当前操作。
- 教学演示资源：新增 `seed_teaching_demo`，初始化七套教学演示案例（内置 A01、B01 与 DEMO-A02 至 DEMO-A06）、两个班级、2 名教师、12 名学生、61 项任务及真实成绩、错题、凭证与草稿；幂等、保护已有数据与密码、生产配置拒绝执行。
- 本地体验：新增 `start-demo.ps1` 与隔离演示配置 `platform_config.settings_demo`，默认监听 `127.0.0.1`，不覆盖已有本地试用数据库。

## V0.2.2 · 2026-12-06

- 按学生、个人账套和编辑会话隔离本机草稿。刷新保留当前标签页的待保存内容，复制标签页时分配独立会话。
- 保存成功只清理对应会话的本机草稿。版本冲突时保留双方内容，展示差异并提供继续方式。
- 允许在新标签页手动读取本机旧草稿。正式提交后，其他标签页的待保存内容继续保留在本机。

## V0.2.1 · 2026-12-06

- A01 个人凭证支持防抖自动保存、手动保存、保存状态、本机草稿恢复及网络恢复后的重试。
- 新增个人错题本、错题详情和逐项答案解析，兼容 V0.2.0 成绩记录。
- 自主案例目录支持分类和搜索，保留 A01 的开放范围和 B01 的班级分岗流程。
- 结果页按实际账套状态提供续做或重练。重复正式提交返回同一结果，保存请求按版本校验。

## V0.2.0 · 2026-12-06

- 新增 A01 自主实训中心，支持个人账套、手动草稿、自动评分、历史成绩和重练。
