# UI-04 历史成绩与错题记录视觉改造验收记录

- 日期：2026-12-08
- 分支：`feature/v0.3.0-ui`
- 共同基线：`3bc59c30c6235ab89e7ae2df916d25c4151acd13`（接手时 HEAD，未产生任何 UI-04 提交）
- 自动化测试基线：137 项
- Gogs 工单：#38 之后的 UI-04 专项工单（本线无登录凭据，未能在线核对编号）
- 交付状态：待独立验收与人工视觉确认。

## 1. 接手检查

| 项目 | 结论 |
| --- | --- |
| Git 状态 | `feature/v0.3.0-ui` 干净，HEAD 即共同基线 `3bc59c3`，暂存区为空；仅有 `docs/ui-01`、`docs/ui-02`、`docs/ui-04` 三个未跟踪目录 |
| 提交记录 | 无 UI-04 相关提交，最后一次为第二次双线整合 `3bc59c3` |
| Trae 实际进度 | 仅有 `docs/ui-04` 下 6 张 PNG，均为登录页；`history` 与 `mistakes` 同名视口文件 MD5 完全相同，说明未进入登录态。**无模板改动、无代码提交**，UI-04 实际处于"零代码"起点 |
| 设计体系 | 已读 `docs/ui-design/design-system.md`、`docs/ui-03/acceptance.md`、`docs/development-log.md`、`AGENTS.md` |
| Python 环境 | 共享虚拟环境 Python 3.10.6，Django 5.2.20，Pillow 12.3.0，pypdf 7.3.0，与 `requirements.txt` 的 `Pillow>=12.3,<14`、`pypdf>=7.2,<8` 一致 |
| 数据库沙箱写限制 | **已不存在**。对 `v030-dev-env/ui` 的写入探测成功（探测文件已删除）。仍按指令改为在工作区内建立隔离库，未触碰任何既有业务库 |
| 隔离验证库 | 新建 `v030-ui/db.sqlite3`（被 `.gitignore` 的 `db.sqlite3*` 覆盖，不入库），使用 `platform_config.settings` 默认配置、固定 `ACCOUNTING_SECRET_KEY`、`ACCOUNTING_DEBUG=1`、端口 8003；合成数据由一次性脚本写入，脚本存放于系统临时目录，不进入仓库 |
| 共享库 | `v030-dev-env/ui/db.sqlite3` 全程未打开、未迁移、未写入 |

### Trae 失效基线处理

原 6 张 `before-practice-*.png` 是登录页，不能作为改造前证据。已原样移入 `trae-baseline-invalid/` 保留现场，并重新采集真实登录态基线，命名 `before-*.png`。

## 2. 改造范围

五个页面严格复用 UI-01 至 UI-03 的设计体系（224px 深色导航、48px 工具栏、面包屑、紧凑表格、2px 语义徽章、4px 圆角），未引入新的视觉语言，未修改任何 Python 视图、业务服务、模型、迁移、评分逻辑、权限、自动保存与数据结构。

| 页面 | 路由 | 模板 |
| --- | --- | --- |
| 历史成绩列表 | `/practice/history/` | `history.html` |
| 成绩详情 | `/practice/<pk>/result/` | `result.html` |
| 评分明细（公共片段） | 由 result 与错题详情复用 | `grading_details.html` |
| 错题记录 | `/practice/mistakes/` | `mistakes.html` |
| 错题详情 | `/practice/mistakes/<pk>/` | `mistake_detail.html` |

### 逐页要点

- **历史成绩**：深色导航（"历史成绩"高亮）+ 工具栏（面包屑 / 20px 标题 / 已完成次数徽章 / 错题记录与返回入口）。表格改为"案例（编号+标题）/ 账套 / 提交时间 / 得分 / 操作"，得分按 ≥90、≥60、<60 三档语义徽章，数值与时间列用等宽数字并贴合内容，案例列吸收剩余宽度。分页改为 `.wb-button` 上一页/下一页 + 页码说明。空状态提供真实案例入口。标题由"历史记录"对齐为导航项"历史成绩"。
- **成绩详情**：工具栏承载分数徽章与主操作（查看错题 / 历史成绩 / 继续实训或再练一次），下方 4 格汇总条（得分、评分项、参考分录、提交时间）。评分明细表新增"达成率"进度条（`widthratio` 计算百分比）；参考分录表按每张凭证给出得分徽章，并把"各科目发生额与余额得分"由无序列表改为科目/得分/满分小表；逐项答案使用分组卡片；账簿与报表整段纳入 `.sp-report` 作用域，把公共报表片段从绿色大圆角卡片改写为工作台紧凑卡片（未改动被其他页面复用的 `report_content.html`）。
- **评分明细**：按后端 `grading.details[].business` 用 `{% regroup %}` 分组，每组一张卡片（业务标题 + 检查项数徽章），组内表格列"检查项 / 你的答案 / 参考答案 / 得分"，扣分原因以红色小字直接挂在检查项下，知识点解析收进组内 `details`。表格容器可聚焦、窄屏可横向滚动。
- **错题记录**：卡片列表改为紧凑表格（案例 / 账套 / 提交时间 / 得分 / 扣分项 / 操作），扣分项沿用视图提供的 `mistake_count`，保留分页与空状态。标题对齐为导航项"错题记录"。
- **错题详情**：工具栏 + 3 格汇总条（本次得分、扣分项数、提交时间）+ 分组扣分卡片，复用同一 `grading_details.html`，只渲染未得满分项。

### 顺带修正的缺陷

原成绩详情页的"继续实训"链接被 `.jump-nav a` 的浅底覆盖了 `.button` 的绿底，导致白字浅底几乎不可见。改造后该入口为 `.wb-button--primary`，对比度恢复正常。

## 3. 修改文件

| 文件 | 说明 |
| --- | --- |
| `practice/templates/practice/history.html` | 导航、工具栏、成绩表格、分页与空状态 |
| `practice/templates/practice/result.html` | 工具栏、汇总条、评分明细、参考分录、逐项答案、账簿报表容器 |
| `practice/templates/practice/grading_details.html` | 按业务分组的检查项表格、扣分原因与知识点解析 |
| `practice/templates/practice/mistakes.html` | 导航、工具栏、扣分记录表格、分页与空状态 |
| `practice/templates/practice/mistake_detail.html` | 工具栏、汇总条与扣分卡片容器 |
| `practice/templates/practice/student_navigation.html` | 增加 `nav_active` 与历史/结果/错题页锚点；`home`、`catalog` 输出保持逐像素不变 |
| `practice/templates/practice/practice.css` | 汇总条、得分徽章、达成率、分组卡片、报表作用域、分页与断点，全部限定在 `.practice-center` |
| `docs/development-log.md` | 本阶段开发日志 |
| `docs/ui-04/` | 本报告与 55 张截图证据（49 张改造前后/状态/回归证据，6 张 Trae 失效基线） |

未修改：任何 `.py`、迁移、`styles.css`、`dashboard.css`、`report_content.html`、`autosave.js` 及 UI-01、UI-02、UI-03 证据文件。

## 4. 自动化与静态检查

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 全量回归 | `manage.py test --noinput`（工作区隔离库） | Found 137 test(s)，Ran 137 tests，OK |
| 应用级回归 | `manage.py test practice` | Found 17 test(s)，OK |
| Django 配置 | `manage.py check` | System check identified no issues (0 silenced) |
| 迁移一致性 | `manage.py makemigrations --check --dry-run` | No changes detected |
| 差异检查 | `git diff --check` | 通过 |
| 脚本语法 | `node --check practice/templates/practice/autosave.js` | 通过（文件未改动） |

## 5. 真实 Chrome 验收

浏览器：Windows Chrome `158.0.8127.107`，经 DevTools 协议驱动真实无头 Chrome，使用真实登录会话与 CSRF 流程，非静态 HTML 渲染。

### 功能场景

| 场景 | 实际结果 | 证据 |
| --- | --- | --- |
| 历史成绩列表 | `demo_student01` 3 条已完成记录按提交时间倒序；得分 47/78/100 分档徽章正确；"查看结果"进入对应详情 | [1920](after-history-1920x1080.png) · [改造前](before-history-1920x1080.png) |
| 成绩详情（部分得分） | 78/100；汇总条 4 项；评分明细 4 行达成率 67%/89%/60%/100%；参考分录 3 行，A01-03 为 10/15 | [1920](after-result-1920x1080.png) · [改造前](before-result-1920x1080.png) |
| 成绩详情（满分） | 100/100，工具栏不显示"查看错题"，逐项答案全部为满分徽章 | [满分结果](after-result-full-score-1920x1080.png) |
| 继续实训 / 再练一次 | 存在进行中账套时显示"继续实训"并指向 `/practice/7/edit/`；`demo_student02` 无进行中账套时显示"再练一次"且不含"继续实训" | [再练一次](after-result-retry-1920x1080.png) · [再练一次 390](after-result-retry-390x844.png) |
| 评分明细分组 | 18 个检查项按业务归并为 8 组（3 张凭证 + 科目汇总 + 有效提交），扣分原因以红字内联，知识点解析可展开 | [展开证据](details-expanded-mistake-detail-1366x768.png) |
| 错题记录 | 只列 47、78 分两条（100 分不入列表），扣分项 10 项 / 4 项与详情一致 | [1920](after-mistakes-1920x1080.png) · [改造前](before-mistakes-1920x1080.png) |
| 错题详情 | 47 分账套 10 个扣分项分 5 组展示；78 分账套 4 项分 3 组 | [1920](after-mistake-detail-1920x1080.png) · [78 分](after-mistake-detail-partial-1920x1080.png) · [改造前](before-mistake-detail-1920x1080.png) |
| 分页 | `demo_student04` 22 条记录：第 1 页 20 条，第 2 页 2 条，分页条给出"上一页"和"第 2 页，共 2 页" | [第 1 页](pagination-history-page1-1920x1080.png) · [第 2 页](pagination-history-page2-1920x1080.png) · [错题分页](pagination-mistakes-page1-1920x1080.png) |
| 空状态 | `demo_student03` 无已完成练习：历史与错题分别显示对应空状态与真实入口 | [历史](empty-history-1920x1080.png) · [错题](empty-mistakes-1920x1080.png) · [390](empty-history-390x844.png) |
| 权限 | 教师访问 4 条路由均 403；`demo_student02` 访问 `demo_student01` 的结果与错题详情均 404；未登录访问跳转登录页 | [教师 403](permission-teacher-history-1920x1080.png)；状态码见下表 |
| 键盘与焦点 | 首个 Tab 落在"跳到主要内容"，计算样式 `2px rgb(46,79,163)`；分组表格容器 `tabindex="0"` 可聚焦滚动 | [焦点证据](keyboard-focus-history-1920x1080.png) |

HTTP 状态码核对（真实服务，非测试客户端）：

| 路由 | 教师 | student01 | student02 |
| --- | --- | --- | --- |
| `/practice/history/` | 403 | 200 | 200 |
| `/practice/5/result/` | 403 | 200 | 404 |
| `/practice/mistakes/` | 403 | 200 | 200 |
| `/practice/mistakes/4/` | 403 | 200 | 404 |

补充边界：未登录跟随重定向后落在登录页；`/practice/7/result/`（进行中账套）404；`/practice/mistakes/6/`（满分账套）404；`?page=2` 200，`?page=abc` 200（回落到第 1 页，行为与改造前一致）。

### 响应式证据

| 视口 | 历史成绩 | 成绩详情 | 错题记录 | 错题详情 | 页面横向溢出 |
| --- | --- | --- | --- | --- | --- |
| 1920×1080 | [截图](after-history-1920x1080.png) | [截图](after-result-1920x1080.png) | [截图](after-mistakes-1920x1080.png) | [截图](after-mistake-detail-1920x1080.png) | 无 |
| 1366×768 | [截图](after-history-1366x768.png) | [截图](after-result-1366x768.png) | [截图](after-mistakes-1366x768.png) | [截图](after-mistake-detail-1366x768.png) | 无 |
| 390×844 | [截图](after-history-390x844.png) | [截图](after-result-390x844.png) | [截图](after-mistakes-390x844.png) | [截图](after-mistake-detail-390x844.png) | 无；表格容器内滚动 |

几何审计（`document.documentElement.scrollWidth` 与元素越界扫描，4 个页面 × 3 个视口共 12 组）：页面宽度始终等于视口宽度，无越界且不可滚动的元素。390px 下分组明细表 `clientWidth 364 / scrollWidth 672`、`overflow-x: auto`，容器内横向滚动生效。720px 及以下侧栏折叠为顶栏、汇总条改为标签在上数值在下；390px 汇总条改为单列并用分隔线区分。

### 回归证据（逐像素）

改造只改 `student_navigation.html` 时会波及 UI-03 页面，因此改造前后在同一数据库、同一视口各截一次并逐像素比对：

| 页面 | 视口 | 差异像素 |
| --- | --- | --- |
| 学生学习工作台 | 1920×1080 | 0 |
| 自主实训首页 | 1920×1080 | 0 |
| 实训案例目录 | 1920×1080 | 0 |
| 自主实训首页 | 390×844 | 0 |
| 实训案例目录 | 390×844 | 0 |

教师端未改动，另存当前状态：[教师工作台](regression-teacher-dashboard-1920x1080.png)、[教学资源中心](regression-teacher-resources-1920x1080.png)。

## 6. 后端需求与边界记录

本次未改动后端，以下数据缺口如实记录，未在模板中伪造：

1. **成绩详情的扣分项计数**：`result` 视图只传 `attempt`、`pending`、`vouchers`、`reports`、`details`，没有扣分项数量。汇总条因此展示"评分项 / 参考分录"两项真实计数；扣分项数量只在 `mistakes`（`mistake_count`）与 `mistake_detail`（`details|length`）出现。
2. **历史页聚合指标**：最高分、平均分、通过率需要聚合查询或只读接口，当前视图仅提供分页对象。本次只展示 `page.paginator.count` 与页码，未添加统计卡。
3. **评分明细的分组键**：分组依赖 `grading.details[].business` 文本。科目汇总行的业务文本由受影响凭证拼成，当某科目只受一张凭证影响时（如"库存现金"只受 A01-03 影响），其业务文本与凭证组完全相同，会被并入同一组显示。若需严格分组，请业务线在评分载荷中提供稳定的业务标识，模板即可按标识分组。
4. **逐项解析的知识点文本**：同一业务下各检查项共用同一条解析，因此每组只渲染一条，避免同句重复四次。若后续改为逐项差异化解析，需要模板按项渲染。

## 7. 遗留与项目管理

- **Gogs 工单与 Wiki**：站点可访问，但 `https://gogs.swut.cn/.../issues` 在无浏览器标识时返回 406，带浏览器标识后返回登录页，本线没有账号凭据。因此未能在线核对 UI-04 工单编号、补充提交号与证据链接，也未能同步 Wiki。需人工在已登录环境完成。
- **未推送**：本轮只做本地提交，`origin` 为本地路径 `E:\software\kuaiji\accounting-training-platform`，未推送、未合并 `master`、未改动业务工作树。
- **`docs/ui-01`、`docs/ui-02` 仍未跟踪**：这是接手时既有状态，本轮未移动、未修改、未纳入提交，保持原样。
- **合成数据**：`demo_student01` 3 条已完成 + 1 条进行中，`demo_student02` 1 条，`demo_student04` 22 条（分页用）。全部写入工作区隔离库 `v030-ui/db.sqlite3`，不涉及正式数据。
- **开发注意**：Django 5.2 的模板引擎无条件使用 cached loader（`django/template/engine.py`），`--noreload` 启动后修改模板不会生效，需重启进程或使用默认的自动重载。
- 等待独立验收和人工视觉确认，不合并业务分支、不修改 `master`。
