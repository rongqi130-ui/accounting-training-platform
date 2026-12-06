# 教学资源中心 UI 设计说明

适用页面为教师教学资源中心 `/resources/`（`resources:index`）。本次归档保留已经验收的 Django 页面和浏览器记录。评分修复独立记录在提交 `f64a78b`。

## 设计来源

原稿来自用户提供的 Google Stitch HTML 导出，标题为「教学资源中心 — 极简精密工作台」，原文件路径为 `E:/software/google  stitch/code.html`。原文件与验收时保存的副本逐字节一致，SHA-256 为 `c9d0d705e33118a411d939a2e5cb213c3bc5f703113fabfc8b0129b0de7a112d`。

原稿依赖 Tailwind CDN、Google Fonts 的 Noto Sans SC 和 Source Code Pro，以及 Material Symbols Outlined。归档的原稿截图在 Chrome 加载这些样式和字体后拍摄。Django 实现使用页面局部 CSS、系统可用字体及 CSS 图标，验收记录中改造后的资源页只发起本机请求。

## 页面结构与业务映射

| 区域 | Django 实现 |
| --- | --- |
| 深色主导航 | 教学平台品牌、工作台、教学资源中心及账号。按现有权限显示自主实训，退出沿用有 CSRF 令牌的 POST。 |
| 顶部工具栏 | 面包屑、页面标题及当前筛选结果数。搜索、分类和状态共用一个 GET 表单，入口指向现有新建案例和管理分类。 |
| 统计带与分类目录 | 统计带展示内置可用、草稿及已归档的实际数量。分类目录复用教师可见的分类选项。选择分类时保留搜索和状态参数，并回到第一页。 |
| 案例列表 | 显示编号、名称、实训类型、分类、适用课程、发布状态和更新时间。分页保留筛选，点击案例名进入既有详情。 |
| 详情预览 | 首行默认预览，点击预览按钮切换到对应案例。显示真实元数据、简介、目标及详情链接。关闭后焦点回到原按钮。 |

原稿中的上传、导出、勾选和批量下发是演示控件，实际页面采用新建案例、管理分类、单条预览与查看详情。列表和预览均由 Django 渲染当前账号可以访问的案例。禁用脚本时仍可使用搜索、筛选、分页及案例详情链接。

## 可复用视觉规范

配色以 `.resource-center` 中的 `--rc-*` 局部变量为准。后续同类教师工作台可复用以下组合，先保持页面作用域，再按同一系统调整组件。

| 用途 | 色值 |
| --- | --- |
| 工作区、卡片、表头和分隔线 | `#F6F7F9`、`#FFFFFF`、`#F1F2F6`、`#E2E5EB` |
| 正文和次要文字 | `#1A1B21`、`#444652` |
| 深色导航、选中导航、导航文字和次要文字 | `#13161C`、`#252B37`、`#E5E7EB`、`#9CA3AF` |
| 主按钮、主按钮悬停和选中行 | `#0D368B`、`#2E4FA3`、`#EEF0FF` |
| 内置可用、草稿、归档 | 绿底 `#DCFCE7` 配 `#14532D`，琥珀底 `#FEF3C7` 配 `#78350F`，灰底 `#EAECEF` 配 `#444652` |

- **字号和字体。** 正文 13/20 px，标题 14/20 px、600 字重，紧凑按钮和表格 12/18 px，状态标签 11 px。中文依次使用 Noto Sans SC、Microsoft YaHei UI、PingFang SC、系统字体。编号、时间及计数优先使用 Source Code Pro、Consolas 或系统等宽字体，并使用等宽数字。字体取决于终端安装情况。
- **间距与控件。** 桌面顶部工具栏最小高度 48 px，水平内边距 16 px。分类和列表内边距 12 px，预览 16 px。通用控件圆角 4 px、状态标签圆角 2 px。常规按钮最小高度 28 px，表格单元格内边距 7 × 8 px。
- **交互状态。** 导航、分类和行选中状态均有背景反馈。预览按钮提供可读名称和 `aria-pressed`，表格保留行列标题，可聚焦的滚动区以及可见焦点样式。每一条状态包含文字。
- **复用边界。** `base.html` 提供页面样式与导航覆盖块。资源中心通过局部样式、已有 Django 路由和账号权限组合页面组件。

## 响应式布局

| 视口宽度 | 布局 |
| --- | --- |
| 大于 1250 px | 主导航 224 px、分类目录 208 px、详情预览 320 px，列表占用剩余宽度。主导航与详情预览可在滚动时保持可见。 |
| 1081 至 1250 px | 主导航收窄为 192 px，分类目录 156 px，详情预览 254 px，三栏继续并列。 |
| 721 至 1080 px | 保留主导航和 156 px 分类目录，详情预览移到列表下方。切换预览时滚动到预览位置。 |
| 720 px 及以下 | 主导航置顶，搜索框占一整行，分类链接横向换行，列表与预览纵向排列。表格最小宽度 29 rem，横向滚动限制在表格内部。 |

## 归档验收

原始 UI 验收基于 `a59cd10` 与这五个页面文件，使用 Windows Chrome 158.0.8127.107 桌面无头模式。改造前后桌面截图使用同一隔离 SQLite 测试数据，Stitch 截图使用原稿演示数据。截图的手机尺寸来自 Chrome 视口模拟。

| 对照 | 画面 | 验证要点 |
| --- | --- | --- |
| Stitch 原稿 | [1440 × 1024](resource-center-evidence/stitch-design-desktop.png) | 深色侧栏、紧凑工具栏、分类、表格、右侧检视器。 |
| 改造前 | [1440 × 1024](resource-center-evidence/before-desktop.png) | 顶部导航、绿色标题区、卡片统计和单列列表。 |
| 改造后 | [1440 × 1024](resource-center-evidence/after-desktop.png) | 三个侧栏尺寸与设计对应。工具栏和表格紧凑，详情面板映射真实案例。 |
| 窄屏 | [列表 390 × 844](resource-center-evidence/after-mobile.png) · [预览 390 × 844](resource-center-evidence/after-mobile-preview.png) | 页面适配视口；只有表格区域可独立横向滚动。 |

- **历史自动化 86/86 通过。** 归档时逐条核对 86 个 `ok` 与最终 `OK`。在当前包含 A-R1 的功能分支上重新运行全套测试，98/98 通过。 [原始测试日志](resource-center-evidence/regression.log)
- **历史 Chrome 52/52 断言通过，未捕获 JavaScript 异常为 0。** 原始 JSON 与执行日志逐条一致。覆盖搜索、无结果、组合筛选、分页、预览切换和焦点恢复、新建案例、分类管理、跨账号限制、窄屏布局及自主实训自动保存与刷新恢复。本次保存并核对原浏览器记录。 [Chrome 原始结果](resource-center-evidence/browser-results.json)
- 现有证据覆盖 Chrome 及 390 px 模拟视口，未覆盖 Firefox、Safari 或实体移动设备。

## 页面文件

| 文件 | 职责 |
| --- | --- |
| [base.html](../../teaching/templates/teaching/base.html) | 提供页面样式块和导航覆盖块。 |
| [index.html](../../teaching/templates/teaching/resources/index.html) | 资源中心布局、服务端数据、搜索筛选及分页。 |
| [index.css](../../teaching/templates/teaching/resources/index.css) | 页面级视觉变量、组件样式与布局断点。 |
| [index_preview.html](../../teaching/templates/teaching/resources/index_preview.html) | 复用案例预览模板。 |
| [index.js](../../teaching/templates/teaching/resources/index.js) | 切换预览、关闭、恢复焦点和窄屏定位。 |
