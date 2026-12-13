# 3B-3-FINAL 财务报表前后端联调与最终验收

2026-12-14 · 集成完成 · 等待人工验收

## 一、固定开发来源

| 内容 | 仓库 | 提交 |
| --- | --- | --- |
| 正式后端候选 | `E:/software/kuaiji/v030-reports-integration` | `0a87e24723630f4114c51ee130d082276a96bc08` |
| 正式前端候选 | `E:/software/kuaiji/v030-reports-ui-final` | `de3b3c9fd1714d0f0595f24fb90e7554e4245e15` |
| 公共底座（两者共同祖先） | — | `b66fa9538c50adc0003adedd12cecea4f057e86d` |

| 依据 | 文件 |
| --- | --- |
| 后端联调契约 | `docs/reports/3B-3-INT-acceptance.md` |
| 前端验收依据 | `docs/ui-01-r1/acceptance.md` |

集成采用 `--no-hardlinks` 独立克隆，以**后端候选为基线**，前端候选的 45 个文件按内容导入，**不导入前端历史**，因此前端提交 `de3b3c9` 与第二套实现的 `c7ddc35`/`d625885` 均**不在集成历史中**。

## 二、正式前后端接入

### 2.1 页面接入点

新增 `teaching/report_pages.py`，把已验收的前端模板接到真实数据：

| 项 | 实现 |
| --- | --- |
| 账套来源 | 数据库 `AccountingBook`，仅限 `created_by=当前教师` 且 `status=ready` |
| 账套名称/期间 | `CaseContent` 内容快照（`company.period`），取不到时按创建月份兜底 |
| 页面 API 地址 | 全部 `reverse("reports:...")` → `/api/reports/` |
| 模拟数据 | 不引用 `teaching.reports_ui`，页面无“隔离模拟”横幅 |

路由注册在既有 `accounting_ui` 命名空间：

```
/accounting/books/<uuid>/reports/balance-sheet/
/accounting/books/<uuid>/reports/income-statement/
```

账套导航新增「财务报表」入口，与「账套概览 / 凭证列表 / 动态明细账」并列。

### 2.2 路由唯一性

**发现并修复了真实的路由冲突**：导入的模拟实现原先把 `api/reports/books/<id>/<str:kind>/` 等路由直接挂在根级，与正式 `/api/reports/` **同形重复**，且 `app_name` 也是 `reports_ui`。实测结果：

- 修复前：隔离环境下正式路由先注册生效，模拟路由成为**死路由**；
- 若顺序相反，模拟的 `<str:kind>` 通配会**吞掉**正式的 `balance-sheet`/`income-statement` 字面路由——这是静默错误，不会报冲突。

处理方式：模拟路由整体移入 `mock/reports_ui/` 前缀。修复后实测：

| 环境 | 报表路由 | 是否含 mock |
| --- | --- | --- |
| 正式（`platform_config.settings`） | 5 条 API + 2 条页面，命名空间 `reports` | **否** |
| 隔离（`platform_config.settings_reports_ui`） | 上述 7 条 + 5 条 `mock/reports_ui/` 路由 | 是（前缀隔离） |

规范化比对确认**无任何重复路径**，`reports_ui` 命名空间不进正式环境。

## 三、落实正式联调遗留事项

| # | 事项 | 落实 |
| --- | --- | --- |
| 1 | 路由统一 `balance-sheet` / `income-statement` | 正式页面与 API 均为该命名，无第三种形式 |
| 2 | 追溯使用实际科目、凭证 ID、凭证号、分录贡献 | 凭证表扩为 7 列：凭证号 / **凭证ID** / 日期 / 行 / 借方 / 贷方 / **分录贡献**；ID 悬停显示完整 UUID |
| 3 | 期初、重分类、备抵与合计按后端贡献结构展示 | 规则卡同时显示「取数金额」与「有符号贡献」，重分类排除分录贡献留空并注明 |
| 4 | 超 200 张显示截断数量与总数，贡献金额不受影响 | 抽屉注明「共 N 张，展示 M 张；上方金额按全部凭证计算，不受截断影响」 |
| 5 | 真实零与缺失严格区分 | `"0.00"` 正常显示；`null` 显示「—」且置灰；空态仅在全为 null 时出现 |
| 6 | 年度列独立降级 | 逐列判定与置灰，表头写明原因，同表其他列不受影响 |
| 7 | 整表阻断不展示不可靠金额 | 阻断时隐藏表格，仅显示原因与责任方 |
| 8 | 诊断以实际后端返回为准 | **修复**：合并 `state.diagnostics` 与报表 `checks` 去重后展示，不再只读后者 |
| 9 | 不把教师/系统错误归责学生 | 直接使用后端 `owner` 字段映射责任方，阻断/降级文案不出现学业评价用语 |

### 3.1 本轮修复的两个实际缺陷

**缺陷 1：诊断丢失。** 原实现只渲染报表响应的 `checks`，而 `state/` 的 `diagnostics` 覆盖全账套。G01 账套 state 返回 1 条 C17（利息明细证据不足，责任方教师），页面却显示“无异常”。修复后正确显示「共 1 条 · C17 · 由教师或管理员核对映射与案例配置」。

**缺陷 2：`degrade_item` 未被识别。** 后端用 `degrade_item` 表示单项目降级，前端 `SEVERITY` 表未定义，被降级为「提示」并归入错误分组。已补 `degrade_item → degrade`，并补 `income_statement_blocked` 列原因文案。

### 3.2 并发与版本控制保留

- 同一轮查询共享 `generation`，`state` 与两张表在**同一代次**内并行发出；
- 409 触发**整页重取**（`retryBudget=1`），不局部替换、不混用摘要；
- 迟到响应通过 `gate.isCurrent(ticket)` 丢弃，不覆盖当前账套/报表/抽屉；
- 前端不进行任何金额计算（仅千分位格式化与符号判断）。

## 四、真实教学场景验收

隔离 sqlite + 真实教师会话 + 真实凭证写入 + 正式 HTTP 接口 + 真实 Chrome。数据来自冻结黄金账例 `tests/fixtures/reports/golden/`，经 `tools/final_seed_books.py` 的真实凭证服务落库。

| # | 场景 | 结果 |
| --- | --- | --- |
| 1 | 正常账套两张报表 | G01 资产负债表 28 项、利润表 14 项，货币资金 696,000.00 |
| 2 | 完整年度列可用 | G01 年初与累计均可用，展示真实金额非「—」 |
| 3 | 年度列降级 | G08 年初列置灰+原因，期末列不受影响 |
| 4 | 合法亏损 | G05 净利润 −80,000.00，负号与标红保留 |
| 5 | 仅利润表阻断 | G07 利润表阻断不出数，同账套资产负债表 80,000.00 正常 |
| 6 | 空账套与真实零 | 空账套显示 `0.00` 而非进入空态；同时出现 `0.00` 与「—」 |
| 7 | 科目与分录追溯 | 1002 银行存款 → 696,000.00，5 张凭证含真实 UUID 与分录贡献 |
| 8 | 合计项目追溯 | 资产总计可追溯，列子项贡献，无重复凭证表 |
| 9 | 旧摘要失效 | 过期 digest 返回 409，无金额，附最新摘要；刷新后 28 项完整 |
| 10 | 快速切换 | 连续导航后停在目标报表且渲染完整 |
| 11 | 账套权限隔离 | 选择器仅含本人 5 个账套 |
| 12 | 匿名/无权访问 | 页面 302 跳登录，API 401 `not_authenticated`；未知账套 404 |
| 13 | 无模拟数据来源 | 页面无“隔离模拟”字样，API 全指向 `/api/reports/`，脚本无 mock |

**浏览器验收 53/53 通过。**

### 4.1 金额与黄金账例比对

`tools/final_check_amounts.py` 通过正式 API 取数与 expected 逐项比对：

| 账例 | 资产负债表 | 利润表 |
| --- | --- | --- |
| G01 | 28 项，不符 0 | 14 项，不符 0 |
| G05 | 28 项，不符 0 | 14 项，不符 0 |
| G07 | 28 项，不符 0 | 阻断（按阻断处理） |
| G08 | 28 项，不符 0 | 14 项，不符 0 |

### 4.2 截图

`.evidence/` 下 11 张，覆盖：

- `01/02` 1920×1080 正常资产负债表 / 利润表
- `03` 1366×768 年度列降级
- `04` 1366×768 合法亏损
- `05` 1366×768 仅利润表阻断
- `06` 1920×1080 **真实金额追溯（科目）**
- `07` 1920×1080 **真实金额追溯（合计项）**
- `08` 1920×1080 利润表
- `09` 1366×768 资产负债表
- `10` 390×844 资产负债表
- `11` 390×844 追溯抽屉

## 五、自动化测试结果

| 测试 | 范围 | 结果 |
| --- | --- | --- |
| 报表后端专项回归 | 10 个报表测试模块 | **109/109 通过** |
| 前端专项测试 | `reports.test.mjs` | **17/17 通过**（原 13 + 新增 4） |
| Django 全量回归 | 全项目 | **929/929 通过**，无跳过 |
| Django 系统检查 | `manage.py check` | **no issues** |
| 迁移一致性 | `makemigrations --check --dry-run` | **No changes detected** |
| 浏览器联调 | `final-acceptance.mjs` | **53/53 通过** |

全量回归集中执行一次，未反复重跑。

新增的 4 项前端测试针对本轮真实契约：`degrade_item` 分组、阻断列原因文案、真实零不算空报表。

## 六、变更文件清单

### 6.1 新增（相对后端候选 `0a87e24`）

| 文件 | 说明 |
| --- | --- |
| `teaching/report_pages.py` | 正式报表页面视图（真实账套 + `reports:` API） |
| `tools/final_seed_books.py` | 隔离库构造真实账套（验收用） |
| `tools/final_check_amounts.py` | 金额与黄金账例比对 |
| `tools/final-acceptance.mjs` | 真实浏览器联调验收 |
| `docs/reports/3B-3-FINAL-usage.md` | 正式报表使用说明 |
| `docs/reports/3B-3-FINAL-acceptance.md` | 本报告 |
| `docs/ui-01/`、`docs/ui-01-r1/` | 前端候选证据（45 个文件中的证据部分） |
| `platform_config/settings_reports_ui.py`、`urls_reports_ui.py` | 隔离模拟环境（测试工具） |
| `teaching/reports_ui/`、`teaching/reports_ui_urls.py` | 模拟注册表与视图 |
| `teaching/templates/teaching/reports_ui/*` | 前端模板、CSS、JS、测试（6 个） |
| `.evidence/` | 验收截图与结果 JSON |

### 6.2 修改

| 文件 | 改动 | 原因 |
| --- | --- | --- |
| `teaching/accounting_ui_urls.py` | +2 条报表页面路由 | 接入教师工作台 |
| `teaching/templates/teaching/accounting_ui/base.html` | +1 条账套导航入口 | 从工作台进入报表 |
| `teaching/reports_ui_urls.py` | 路由加 `mock/reports_ui/` 前缀 | 消除与正式 `/api/reports/` 的重名冲突 |
| `teaching/reports_ui/views.py` | 传 `is_mock=True` | 模板横幅按开关显示 |
| `teaching/templates/teaching/reports_ui/report.html` | 横幅改为 `{% if is_mock %}` | 正式页不显示模拟提示 |
| `teaching/templates/teaching/reports_ui/reports_page.js` | 合并诊断、7 列凭证、截断说明 | 落实遗留 2/4/8 |
| `teaching/templates/teaching/reports_ui/reports.js` | 补 `degrade_item`、`income_statement_blocked` | 对齐真实契约 |
| `teaching/templates/teaching/reports_ui/reports.css` | 凭证 7 列宽度、贡献对照行 | 版面适配 |
| `teaching/templates/teaching/reports_ui/reports.test.mjs` | +4 项测试 | 覆盖真实契约差异 |
| `.gitignore` | +`.local-state/` | 排除本地联调库 |

**未改动**：报表计算算法、A01 报表、`platform_config/urls.py`（正式 URLConf 保持后端候选原样）、数据库结构、评分与导出。

## 七、尚存问题及影响

| # | 问题 | 影响 | 建议 |
| --- | --- | --- | --- |
| 1 | `state/` 与报表 `checks` 的诊断集合不同，前端需自行合并 | 已在前端合并去重；若后端将来调整 `diagnostics` 语义，需同步前端 | 正式契约建议明确「诊断以 `state/` 为全集」 |
| 2 | 利润表 `section=null`，界面为平铺无分组 | 与冻结契约一致，非缺陷；但长表阅读性略弱于资产负债表 | 若需分组，应先在模板层补 `section`，不宜前端硬编码 |
| 3 | 账套期间取自 `company.period`，缺失时用创建月兜底 | 兜底值可能与真实期间不符，仅作显示 | 正式数据应保证 `period` 字段完整 |
| 4 | 空账套显示 `0.00` 而非空态 | 符合「真实零与缺失区分」要求，已验收 | 若教师期望「未建账」提示，需后端新增状态字段（INT 报告已登记） |
| 5 | 隔离模拟环境仍在仓库内（`mock/reports_ui/`） | 已不挂正式路由，但增加仓库体积 | 可后续移出为独立测试工具包 |
| 6 | 本地验收依赖 `tools/final_seed_books.py` 构造账套 | 脚本依赖黄金夹具路径 | 已在报告中记录，重跑验收需要该目录 |

## 八、执行限制合规

| 限制 | 执行 |
| --- | --- |
| 不开发教师案例发布、学生动态实训、评分 | 是，未涉及 |
| 不新增无关功能、不重做报表算法 | 是，算法完全沿用后端候选 |
| 不操作正式数据库 | 是，仅隔离 sqlite（`.local-state/`，已 gitignore） |
| 不修改原开发仓库 | 是，`v030-reports-integration` 与 `v030-reports-ui-final` 均未改动 |
| 不推送、不合并 master | 是，本仓库无推送、无 master |
| 保留 R1 视觉设计 | 是，未重新设计界面，仅补必要列与文案 |
