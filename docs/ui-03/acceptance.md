# UI-03 自主实训中心视觉改造验收记录

- 日期：2026-12-06
- 分支：`feature/v0.3.0-ui`
- 共同基线：`ef78da468319b51dce8d00322126ccec51506f64`
- Gogs 工单：#25
- 交付状态：待独立验收与人工视觉确认。

## 改造范围

本次仅改造自主实训首页、案例目录及练习入口，不涉及凭证录入工作台。

- 复用学生工作台的 224px 深色导航、真实学习入口、账户区和退出表单，自主实训保持当前页高亮。
- 使用 48px 顶部工具栏、面包屑、20px 页面标题和真实数量徽章。
- 首页以来源真实的 `drafts` 展示进行中案例、实训类型、状态和最近更新时间，保留原 `practice:edit` 续练入口。
- 案例目录以紧凑表格展示案例名称、分类、实训类型、完整简介、练习状态、已有进度和操作。
- 保留原 GET 参数 `q`、`category`、分类选项、CSRF 和 POST `practice:start` 行为，没有新增展示层脚本。
- 区分暂无开放案例、筛选无结果和暂无进行中练习；窄屏表格在容器内横向滚动。
- 页面样式只作用于 `.practice-center`，复用现有 `dashboard.css`，未修改全局样式。

## 修改文件

| 文件 | 说明 |
| --- | --- |
| `practice/templates/practice/home.html` | 自主实训首页导航、工具栏和进行中练习表格 |
| `practice/templates/practice/catalog.html` | 搜索筛选、案例目录表格、状态操作和空状态 |
| `practice/templates/practice/student_navigation.html` | 自主实训学生导航公共模板 |
| `practice/templates/practice/practice.css` | 页面专用样式与 1250、1080、720、390px 断点 |
| `docs/development-log.md` | 本地 Wiki 阶段进度记录 |
| `docs/ui-03/` | 本报告及 20 个 Chrome 证据文件 |

未修改 Python 视图、业务服务、模型、迁移、评分、凭证编辑器、自动保存及多标签页保护代码。UI-01 的 14 个证据文件和 UI-02 的 18 个证据文件保持原样。

## 自动化与 Django 检查

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 全量回归 | `powershell.exe -NoProfile -File E:\software\kuaiji\v030-dev-env\Dev.ps1 -Lane UI -Action Test` | Found 110 test(s)，Ran 110 tests in 121.489s，OK |
| Django 配置 | 同一运行脚本 `-Action Check` | System check identified no issues (0 silenced) |
| 迁移一致性 | `manage.py makemigrations --check --dry-run`（UI 线独立设置） | No changes detected |
| 差异检查 | `git diff --check` | 通过 |
| 模板诊断 | IDE diagnostics | 0 error / 0 warning |

## 真实 Chrome 验收

浏览器：Windows Chrome `158.0.8127.107`，通过本机 Chrome 可执行文件驱动。页面异常检查无输出。

| 场景 | 实际结果 | 证据 |
| --- | --- | --- |
| 自主实训首页 | 学生草稿 #1 正常显示，继续练习进入 `/practice/1/edit/`，原凭证字段和期初数据加载 | [改造前](before-practice-home-1920x1080.png) · [改造后](after-practice-home-1920x1080.png) · [草稿恢复](verify-draft-restored-1366x768.png) |
| 案例目录与详情摘要 | A01 的名称、分类、个人提交类型、完整案例简介和状态正常加载；当前系统没有独立案例详情路由 | [改造前](before-practice-catalog-1920x1080.png) · [改造后](after-practice-catalog-1920x1080.png) |
| 搜索与分类筛选 | 表单提交后保留 `?q=A01&category=basic`，正确返回 A01；搜索“不存在”显示无结果并可清除 | [搜索无结果](empty-search-catalog-1366x768.png) |
| 开始与继续练习 | `demo_student02` 原状态为未开始；POST 开始练习创建草稿 #2，再次进入仍复用 `/practice/2/edit/`，状态变为继续练习 | 浏览器操作记录；既有 110 项测试同时覆盖重复开始 |
| 暂无练习记录 | `demo_student03` 首页显示暂无进行中练习和真实案例浏览入口 | [空首页](empty-practice-home-1366x768.png) |
| 自主实训权限 | 教师访问 `/practice/` 返回 403；跨学生隔离、POST 与 CSRF 由既有自动化测试回归 | [教师 403](permission-teacher-practice-1920x1080.png) |
| 历史与错题入口 | `/practice/history/`、`/practice/mistakes/` 均正常打开；原分页代码未改 | 浏览器标题与路由检查 |
| 学生首页回归 | 页面正常，1920px 视口无横向溢出 | [学生首页](regression-student-dashboard-1920x1080.png) |
| 教师首页回归 | 页面正常，原工作台结构和内容保持 | [教师首页](regression-teacher-dashboard-1920x1080.png) |
| 教学资源中心回归 | 页面正常，1920px 视口无横向溢出 | [资源中心](regression-teacher-resources-1920x1080.png) |
| 键盘与焦点 | Tab 首先到达“跳到主要内容”，计算样式为 2px solid 焦点轮廓；表格区域可聚焦 | [焦点证据](keyboard-focus-catalog-1920x1080.png) |

### 响应式证据

| 视口 | 自主实训首页 | 案例目录 | 页面横向溢出 |
| --- | --- | --- | --- |
| 1920×1080 | [截图](after-practice-home-1920x1080.png) | [截图](after-practice-catalog-1920x1080.png) | 无 |
| 1366×768 | [截图](after-practice-home-1366x768.png) | [截图](after-practice-catalog-1366x768.png) | 无 |
| 390×844 | [截图](after-practice-home-390x844.png) | [截图](after-practice-catalog-390x844.png) | 无；表格容器内滚动 |

另在 1080×800、720×900 检查案例目录，`scrollWidth` 均等于视口宽度。改造前的 1366×768 和 390×844 首页、目录截图也已归档在本目录。

当前合成库存在 A01，因此没有篡改业务数据制造“完全无开放案例”场景；该模板分支已实现，筛选无结果分支已在 Chrome 实测。

## 后端需求与边界记录

1. **逐案例成绩与更细进度**：当前 `catalog` 仅提供 `cases` 和进行中 `case_id` 集合，没有各案例最近成绩、完成时间或草稿更新时间。本次只展示“已有草稿，可继续”或“—”。如需逐案例成绩、最近更新时间和结果入口，请业务线在只读上下文中提供对应数据与权限约束。
2. **目录分页**：当前案例目录没有 `page` 参数或分页器。本次未添加虚假分页。案例增多后如需分页，由业务线确定页大小、查询参数和筛选参数保留方式。
3. **独立案例详情**：当前没有案例详情路由，目录中的 `case.instructions` 是现有详情内容。本次完整展示该简介，未新增虚假路由。若需要独立详情页，由业务线补充路由、视图和访问控制。

以上三项不影响当前已有功能。无其他新增后端需求。

## 项目管理遗留

- 访问 Gogs 工单 #25 时，站点返回“您的访问请求可能对网站造成安全威胁，请求已被阻断”。因此未能在线标记“开发中”，也无法在线补充提交号、证据和“待验收”状态；需人工在网络策略允许的环境中同步。
- 同一阻断影响 Gogs Wiki 在线更新。本地阶段进度已写入 `docs/development-log.md`，待人工同步至 Wiki。
- Chrome 验收在本线合成数据库进行；开始入口验证为 `demo_student02` 创建了进行中草稿 #2，未修改正式业务数据。
- 等待独立验收和人工视觉确认，不合并业务分支、不修改 `master`，不启动 UI-04。
