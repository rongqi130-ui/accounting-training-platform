# 3B-3-INT 财务报表后端集成验收与联调契约

日期 2026-12-14。集成仓库为 `E:/software/kuaiji/v030-reports-integration`，分支为 `integration/v0.3.0-reports`。

## 来源与继承

| 内容 | 固定提交 | 关系 |
| --- | --- | --- |
| 公共底座 | `b66fa9538c50adc0003adedd12cecea4f057e86d` | 两条业务线共享的祖先 |
| 利润表 B3/B5 与追溯 | `b71d7ec375b03d8ac774fe81e7d50ebc9e7c3a3c` | 集成合并提交的第一个父提交 |
| 黄金与合成账例 | `893f3bd38651888a65b46e25242f324be138e6b5` | 资产负债表提交的父提交，原账例树保持字节一致 |
| 资产负债表 B4 与追溯 | `82d83d0e615b35fd0c8735a581a79f39ac01d2b3` | 集成合并提交的第二个父提交 |
| 前端冻结候选 | `de3b3c9fd1714d0f0595f24fb90e7554e4245e15` | 读取固定 Git 对象核对契约，无提交或文件导入 |

来源合并提交为 `64c817c7f1271522529ae71640ef74be82a52e5a`，Tree 为 `0ec93f92c96c9d0a349618e8ae07c5d230385b23`。本报告所在交付提交的父提交即该合并提交。克隆及导入采用独立 Git bundle，对象文件的硬链接计数均为 1，无 alternates。黄金账例目录对冻结提交执行 `git diff --exit-code` 通过，23 项 SHA-256 清单复算一致。原开发分支仍指向各自固定提交。

## 计算与裁决

- `teaching.reports.report_service.read_reports` 负责认证后的单次读取，`calculate_reports` 在一份 `ReportState` 上调用已有 B4/B5。状态接口在一次读取内计算两表可用性。报表和 B9 只计算所取的表。B9 复用两边已记录的规则及贡献，余额、利润计算及追溯阶段均为 0 SQL。
- 完整性分三类。合法稀疏期初继续沿用账簿净额，可信的期末、当期仍出数。年初缺少明确证据只降级年初列，累计独立按期内已校验凭证实际业务 ID、待办草稿及截止日覆盖判断。已声明业务仍停留在草稿、无可验证凭证且期初缺行时，两表以 C20 阻断。账簿层拒绝真正损坏或不平衡的期初，API 给出安全错误。空业务清单不能证明全年业务已完整，可靠的零本期仍可显示 `0.00`。
- `aggregate_closure_mismatch` 统一归 C20、system。校验覆盖普通和重分类的父级汇总范围，阻断金额没有出现在公开诊断中。共同诊断还覆盖资产与权益平衡、负余额、备抵、成本余额、C19d 和已有关联的 B3/B5 诊断。
- G07 的 6117 其他收益只阻断利润表。资产负债表仍核对到 80,000.00 元，未分配利润为 30,000.00 元。G05 合法亏损保持 −80,000.00 元。
- G03 与 S10 的 V12 算术差额都是零，但非零 4103 期初来源在模型中不可证明。服务继续返回 `not_applicable` 及 `current_profit_opening_origin_unverified`，无可验证差额。S10 已知 T 为 30,000.00 元，可以单独返回。S04 年初不可用、累计为 0.00 元，按获准口径执行。
- B9 明细金额按全部贡献计算，凭证展示最多 200 张不同凭证，同一凭证多行保留原分录位置。资产负债表年初和利润表累计分别读取自己的列规则。合计仅返回公式子项，无递归重复凭证。期末资产贡献同时提供期初、借贷发生、取数方向和重分类排除金额。

## WorkBuddy 联调接口

认证采用现有 Django 教师会话 Cookie，账套必须属于请求教师且为 ready。无权、不存在、未就绪的账套使用相同的 404。所有正式端点只接受 GET，响应为 UTF-8 JSON，含 `Cache-Control: private, no-store`，版本比较使用报表摘要。

| GET 路径 | 查询参数与主要响应 |
| --- | --- |
| `/api/reports/template/` | 无。返回 `template{id,version,effective_from,digest}`、`reports`、`state`、`meta`。此处摘要是模板摘要。 |
| `/api/reports/books/<uuid>/state/` | 无。返回 `book`、`state`、`availability.year_opening` 和 `availability.ytd`、`diagnostics`、`meta`。 |
| `/api/reports/books/<uuid>/balance-sheet/` | 可选 `state_digest`。返回 `book,report,state,columns,items,checks,meta`。固定 28 行，列为 `closing/year_opening`，使用原模板分组。 |
| `/api/reports/books/<uuid>/income-statement/` | 可选 `state_digest`。封装同上，固定 14 行，列为 `period/ytd`。利润表使用冻结候选支持的平铺渲染，`section=null`、`level=1`。V12 位于 `meta.v12`。 |
| `/api/reports/books/<uuid>/trace/` | 必须传 `report,item,column,state_digest`。`report` 为 `balance_sheet` 或 `income_statement`，列须与表匹配。核心字段为 `book,report,state,item,column,amount,rules,truncated,total_vouchers,checks,notes,meta`。 |

联调时先读 `state/`，使用其中的 `state.digest` 同时请求两表，追溯沿用该摘要。状态对象含 `engine_version,template_version,checks_version,generated_at`。账套接口的 `meta` 含 `template_digest,voucher_digest,duration_ms`。明细行 `items[].amounts` 的键对应列。`null` 是不可用，`"0.00"` 是真实零。一张表被阻断时，该表各列显式不可用，项目仍保持原顺序。

诊断含 `code,owner,severity,message,target`，可带 `reason`。`target` 使用 `report,columns,item,account,voucher,position` 的相关子集。追溯规则的 `amount` 为应用 `sign` 前的取数金额，`contribution` 为已应用方向及重分类的有符号贡献，用后者汇总核对。未计入重分类项目的原始分录可作为出处展示，该分录贡献为空。凭证引用含 ID、号、日期、原分录 ID、位置及借贷金额。年初证据为空凭证列表。

错误体有固定文案与字段。400 表示非法参数，401 表示未登录，404 表示账套不可访问，405 返回 `Allow: GET`，409 仅返回 `error` 和最新 `state.digest`。422 分别使用 `report_capacity_exceeded`、`report_source_invalid`、`report_column_unavailable`，不返回账务金额。500 使用 `report_data_missing` 或 `report_internal_inconsistency`，公开体仅含固定错误字段。容量沿用 2,000 张凭证、20,000 分录、2,000 科目、64 层及 8 MiB 响应限制。

### 本地启动

在集成仓库根目录执行。已有隔离联调库时复用该状态目录；新建时使用以下命令。虚拟环境也可换成本机已安装仓库依赖的 Python。

```powershell
$runDir = Join-Path ([IO.Path]::GetTempPath()) ('kuaiji-reports-dev-' + [guid]::NewGuid())
New-Item -ItemType Directory -Force "$runDir/uploads","$runDir/attachments" | Out-Null
$env:REPORTS_LOCAL_STATE = $runDir
$py = '../accounting-training-platform/.venv/Scripts/python.exe'
& $py manage.py migrate --settings=platform_config.settings_reports_local --noinput
& $py manage.py seed_demo --settings=platform_config.settings_reports_local
& $py manage.py runserver 127.0.0.1:8148 --settings=platform_config.settings_reports_local --noreload
```

`seed_demo` 仅在首次初始化联调库时使用，会交互设置演示账号密码。通过 `/login/` 登录教师，再使用该教师在同一隔离库中初始化的动态账套 UUID。先请求 `/api/reports/template/` 确认会话，再请求 `/api/reports/books/<uuid>/state/`。本地模块固定使用该目录内的 `report-integration.sqlite3`，测试另用 `report-integration-test.sqlite3`。

## 专项验收及遗留

**109 项专项测试通过，无跳过。** 覆盖公共底座、B3、B4、B5、两表追溯及正式 API。API 对七套黄金与十二套合成账例的两表各列逐项比对，采用本工单年度裁决核验 S04 和 S12。G01、G08 经现有已校验凭证写入服务、真实账套模型、B1、计算服务与正式 API。G08 另以真实回环 HTTP 登录并访问全部五条正式路由，核对资产 60,000 元、净利润 20,000 元和营业收入追溯 50,000 元；临时服务已退出。系统检查及 `makemigrations --check --dry-run` 通过。

专项实测 2,000 张有效凭证可读取，两表追溯各展示 200 张并保留 2,000 张的总额。第 2,001 张经原凭证服务写入后，状态和两表均返回 422。还覆盖教师隔离、未就绪、401/404/405/409/422、安全 500、坏期初、聚合不一致、合法稀疏期初、真实零、重分类及备抵。820 项全量回归留到正式前后端联调完成后。

固定账例沿用 `记-xxx` 号且没有显式凭证业务 ID。模型回放保留原号，生产写入验证通过隔离适配的 ASCII 编号。测试适配层以已验证唯一摘要连接声明业务后，服务实际按 UUID 校验。对照用例证明同日期但业务 ID 不匹配仍降级。两个未声明关联的 S02 结转凭证保持未匹配，未加入伪造声明。后续应在跨团队账例格式中补上配对 ID，并提供可验证的 4103 期初来源来启用 G03、S10 的服务 V12 核对。空业务清单尚无“正式声明零业务”的独立证据字段，保守限制累计，可靠的零本期仍正常显示。

本轮仅挂载正式后端数据接口，原 A01、旧账务服务的公开路由及前端代码保留原有语义。未操作正式数据库，未新增迁移，未推送或合并 master。
