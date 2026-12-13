# 3B-3-UI-01 动态账套报表（K0）页面验收记录

## 1. 交付范围

| 类型 | 文件 |
| --- | --- |
| 模拟契约 | `teaching/reports_ui/data/mock_reports_ui.json` |
| 模拟接口与页面 | `teaching/reports_ui/mock_registry.py`、`teaching/reports_ui/views.py` |
| 隔离路由 | `teaching/reports_ui_urls.py`、`platform_config/urls_reports_ui.py`、`platform_config/settings_reports_ui.py` |
| 页面 | `teaching/templates/teaching/reports_ui/base.html`、`report.html` |
| 专用样式 | `teaching/templates/teaching/reports_ui/reports.css` |
| 专用脚本 | `teaching/templates/teaching/reports_ui/reports.js`、`reports_page.js` |
| 前端测试 | `teaching/templates/teaching/reports_ui/reports.test.mjs` |

未改动旧 A01 报表、公共账务页面、公共底座、`platform_config/urls.py`、`platform_config/settings.py` 与任何迁移。

## 2. 运行方式

```powershell
$env:REPORTS_UI_DB="$env:TEMP\reports-ui-review\db.sqlite3"
python manage.py migrate --settings=platform_config.settings_reports_ui
python manage.py runserver 127.0.0.1:8010 --settings=platform_config.settings_reports_ui
```

页面：`/accounting/books/<uuid>/reports/balance_sheet/`、`/accounting/books/<uuid>/reports/income_statement/`。
数据接口：`/api/reports/template/`、`/api/reports/books/<uuid>/state/`、`.../balance-sheet/`、`.../income-statement/`、`.../trace/`。

`REPORTS_UI_DB` 指向仓库外的临时 SQLite，正式数据库与仓库内数据库都未被读写；验收账号 `rpt_teacher` 只存在于该临时库。

## 3. 模拟案例

| 案例 | 期间 | 用途 | 数据性质 |
| --- | --- | --- | --- |
| case_01 | 2026-12 | 完整 28 + 14 项，年度列降级 | 沿用 V1.2 冻结账例一 |
| case_02 | 2026-01 | 年初与累计均可用（累计 = 本期） | 展示模拟 |
| case_05 | 2026-01 | 合法亏损，负数与 C14c 提示 | 展示模拟 |
| case_07 | 2026-10 | 仅利润表阻断，资产负债表正常 | 沿用 V1.2 冻结账例七 |
| case_08 | 2026-07 | 中途启用，年度列降级 | 沿用 V1.2 冻结账例八 |
| case_09 | 2026-01 | 首次追溯返回 409，随后切换数据版本 | 展示模拟 |
| case_00 | 2026-11 | 全部金额 `null` 的空态 | 展示模拟 |

金额展示口径：`null` 渲染为 `—`，不转 0；负数保留负号；前端不做任何会计计算。

## 4. 验证结果

前端纯函数测试（`node reports.test.mjs`）：13/13 通过，覆盖 null 与 0 的区分、负数、千分位、降级原因、诊断分组、整表阻断判定、空态判定、查询代次隔离。

真实浏览器（本机 Chrome 无头 + CDP，精确视口）：

| 视口 | 页面横向溢出 | 表格横向滚动 | 表格纵向滚动 | 行数 |
| --- | --- | --- | --- | --- |
| 1920×1080 | 无 | 否 | 是 | 31（28 项 + 3 分区行） |
| 1366×768 | 无 | 否 | 是 | 31 |
| 390×844 | 无 | 是（表内滚动） | 否 | 31 |

交互验证：

1. 登录后页面自动取 `state`，再并行取两张表，共享同一 `state_digest`。
2. 点击金额单元格打开追溯抽屉，抽屉获得焦点，`Esc` 关闭并把焦点还给触发单元格。
3. `Tab` 在金额单元格之间移动；`Enter` 打开追溯抽屉。
4. 表头在表体滚动后保持吸顶（`headTop == wrapTop`）。
5. 账例七利润表整表阻断：表格隐藏、所有金额 `—`、诊断含 C03b 与 C19b。
6. 空账套（case_00）显示空态提示；年度列不可用时列头置灰并给出原因。
7. 其中项「利息费用」本期为 `null`，点击追溯返回 422 `report_column_unavailable`，抽屉只给原因不给金额。
8. case_09 首次追溯返回 409：抽屉关闭、整页重取、提示保留，再次追溯成功且版本变为新摘要。
9. 浏览器控制台无报错。

## 5. 截图清单（本目录）

| 文件 | 内容 |
| --- | --- |
| `bs-1920.png` | 1920×1080 资产负债表 |
| `bs-1366.png` | 1366×768 资产负债表 |
| `bs-390.png` | 390×844 资产负债表 |
| `bs-scrolled-1366.png` | 表体滚动后的吸顶表头 |
| `is-1366.png` | 利润表 14 项与累计列降级 |
| `trace-1366.png` | 金额追溯抽屉（真实凭证引用） |
| `blocked-1366.png` | 利润表整表阻断 |
| `empty-1366.png` | 空账套空态 |
| `annual-1366.png` | 年度列可用样例 |
| `loss-1366.png`、`loss-total-1366.png` | 合法亏损与负数合计 |

## 6. 未做事项

不实现评分与导出，不新增迁移，不操作正式数据库，不修改旧 A01 报表与公共账务页面，不把报表路由挂进 `platform_config/urls.py`，不推送、不合并 master。
