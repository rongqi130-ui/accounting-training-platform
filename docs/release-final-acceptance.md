# RELEASE-FINAL-INT 最终验收报告

- 最终集成仓库：`E:/software/kuaiji/v030-delivery`
- 分支：`release/v0.3.0-final`
- 验收日期：2026-12-15
- 结论：集成完成，全量 971 项 Django 测试零失败、零错误、零跳过；48 项前端专项测试全部通过；演示资源、权限隔离、本地启动脚本与新版 UI 体验验收通过。

## 1. 来源提交与集成关系

| 角色 | 仓库 | 分支 | 提交 | Tree |
| --- | --- | --- | --- | --- |
| 原发布候选 | `E:/software/kuaiji/v030-release` | `release/v0.3.0` | `2ea59bf4f2458a66319a7afff043a4af61934f55` | `1df423b94fcdcd421fc2d7b10e24e20069f58fed` |
| 最终 UI 候选 | `E:/software/kuaiji/v030-release-ui` | `feature/v0.3.0-release-ui` | `c7be5e0262b433e8a38d5d39e85df334ce92561b` | `b30edf6f92565dd88bee96ae9b83b6fa0f294cc3` |
| 教学演示资源候选 | `E:/software/kuaiji/v030-release-demo` | `feature/v0.3.0-release-demo` | `55e7aaaf134b0692742ad7f43c191f56dd76a72f` | `14121c219edca751dc642c718aa91b36caea6414` |

- 祖先关系：`2ea59bf` 同时是 UI 候选 `c7be5e0`（经 `3fdf6c5`、`c7be5e0`）与演示候选 `55e7aaa`（经 `1037f07`、`55e7aaa`）的祖先；两个候选各自从 `2ea59bf` 分叉。
- 实际差异：UI 候选改动 35 个文件，全部为模板与 CSS；演示候选新增 8 个文件（`docs/release-demo/*`、`teaching/demo/*`、`seed_teaching_demo` 命令、13 项专项测试）。两者文件交集为 **0**。
- 集成方式：以 UI 候选为起点建立独立仓库（`git clone --no-hardlinks`，移除 `origin`，无 alternates 共享对象），按序 `git cherry-pick -x` 导入演示候选两个提交：
  - `1037f07` → `ce889629ebacdf021fe5069122db76e0b53ac9af`
  - `55e7aaa` → `98bd4b93c07e8e77f075eefc555c851918020c04`
- 导入完整性：8 个导入文件与演示候选 `55e7aaa` 逐文件 SHA-256 一致；相对 UI 候选仅新增这 8 个文件，未改动 35 个 UI 模板/CSS 文件。
- 原三个开发仓库保持原提交与干净工作树，未被覆盖、重置或修改。

## 2. 交付提交

| 提交 | 内容 | Tree |
| --- | --- | --- |
| `59e88028190315f4dcc98fc82e3d52e98636eacf` | 集成修复与本地演示启动脚本：演示资源幂等修复、回归断言、`settings_demo`、`start-demo.ps1`、README/CHANGELOG/版本说明/演示指南/部署说明 | `eaeb3439dc3ff37a306d1ebfcdea0fec56925a35` |
| 最终文档提交（HEAD） | 新增本验收报告；代码与脚本与 `59e8802` 完全一致。完整 SHA 与 Tree 以 `git rev-parse HEAD` / `git rev-parse HEAD^{tree}` 为准。 | 见 HEAD |

## 3. 全量测试与检查

测试环境：Python 3.10.6 / Django 5.2.20，`K0_FINAL_FIXTURE_REPO=E:/software/kuaiji/v030-release`。

| 项目 | 结果 | 说明 |
| --- | --- | --- |
| 全量 Django 测试 | **Ran 971 tests, OK**（零失败、零错误、零跳过） | 使用隔离文件型测试库 `platform_config.settings_reports_local` + `--keepdb`，121.680 s；含 958 项原有测试 + 13 项演示资源专项测试 |
| 演示资源专项 | **13/13 OK**（7.373 s） | 覆盖账号/班级、案例金额与黄金账例、状态矩阵、两种报表模式、A01/B01、自主成绩与错题、金额追溯、答案不泄露、幂等、已有数据保护、隔离确认与生产拒绝 |
| 前端专项测试 | **48/48 通过** | `capacity.test.mjs` 11/11、`reports.test.mjs` 17/17、`amounts.test.js` 20/20（针对交付仓库 `voucher_workspace.js` 运行） |
| `manage.py check` | 无问题 | `System check identified no issues (0 silenced).` |
| `makemigrations --check --dry-run` | 无变更 | `No changes detected` |
| 生产配置检查 | 通过 | `check --deploy --fail-level ERROR` 仅保留既有可选提示 `security.W005`、`security.W021`（HSTS 子域/preload） |

说明：使用默认内存测试库运行时，`ReportStateConcurrentReadTests.test_reader_does_not_mix_chart_and_vouchers_across_wal_commit` 会因需要文件型 SQLite 双连接而跳过 1 项（971 项中 1 skipped）；使用隔离文件型测试库后该用例实际执行并通过，最终结果零跳过。该差异属于测试环境条件，不涉及测试代码或跳过条件修改。

## 4. 演示资源统计与口径

初始化结果：`teachers=2, students=12, classrooms=2, teams=4, cases=7, tasks=61, dynamic_submissions=9`（用户总数 14）。

### 4.1 案例

| 编号 | 实际资源名称 | 来源 | 业务笔数 | 发布状态 |
| --- | --- | --- | --- | --- |
| A01 | 基础会计：从单据到试算平衡 | 内置案例 | 3 笔日常业务 | 内置可用 |
| B01 | 财务分岗：模拟支付应付账款 | 内置案例 | 分岗流程 | 内置可用 |
| DEMO-A02 | 商贸企业月度实训 | K0-G06 | 8 | 已冻结发布 |
| DEMO-A03 | 制造企业基础核算 | K0-G03 | 16 | 已冻结发布 |
| DEMO-A04 | 月末损益结转 | K0-G08 | 4 | 已冻结发布 |
| DEMO-A05 | 财务报表综合实训 | K0-G04 | 1 | 已冻结发布 |
| DEMO-A06 | 企业亏损专项实训 | K0-G05 | 7 | 已冻结发布 |

五套转换案例均通过发布前检查与冻结报表核对，标准报表与黄金账例预期逐项一致；每张教学单据编号以 `DEMO-` 开头。内置 A01/B01 的平台资源名称已按实际名称同步到演示指南（原指南中的「企业日常经济业务」「财务分岗实训」并非平台资源标题）。

### 4.2 61 项任务口径

- **全部 61 项均为班级布置任务**（由教师通过班级发布或动态布置按学生生成任务行）：会计实训一班 57 项、会计实训二班 4 项；不存在独立于班级发布之外的学生自建个人任务。
- 按形态：个人任务 57 项（A01 个人 12 项 + 动态任务 45 项）、小组任务 4 项（B01，4 个三人小组）。
- 按案例：A01 12、B01 4、DEMO-A02 至 DEMO-A06 各 9（5 个动态布置 × 一班 9 名学生 = 45）。
- 动态任务模式：独立编表 18 项（DEMO-A03、DEMO-A06 各 9）、系统生成报表 27 项（DEMO-A02、DEMO-A04、DEMO-A05 各 9）；内置任务 16 项（A01 12 + B01 4）。
- 按状态：待完成 46、已提交 10、已退回 3、已通过 2。
- **学生自主实训不属于 Task**：共 5 次 `PracticeAttempt`（4 次已完成：`demo_student01` 83/100、`demo_student02` 83、`demo_student10` 83；1 次进行中：`demo_student03`），不计入 61 项任务。

### 4.3 场景数据

- 动态提交 9 条（8 条第 1 次 + 1 条第 2 次）：A03 学生01 100、学生02 97.56→100（含退回）、学生03 已退回 97.56；A02 学生05 100（系统生成报表，`report_score` 为空，权重 100/0）；A04 学生07 100；A06 学生07 100（净利润 -80,000.00）、学生09 已退回 83.97；A05 学生04 100。
- B01 分岗 4 个小组：一班第 1 组已通过（paid/approved，含 Posting）、第 2 组已提交待审阅（含审核退回留痕）、第 3 组待制单（ready/pending）；二班待审核（review）。共 2 条 Posting、13 条 Handoff。
- 场景断言脚本 31/31 通过（`runtime/verify_demo.log`）。

## 5. 演示资源核查与发现的问题

### 5.1 发现并修复的真实问题

**重复初始化会改动已有演示状态**（原 `teaching/demo/provision.py`）：

- `demo_student03` 的 A01 任务首次初始化为「已退回」（2 条事件、1 次提交）；第二次初始化时 `a01_submit()` 允许 `RETURNED` 再次提交，将其变为「已提交」（3 条事件、2 次提交），随后 `a01_return()` 因已有退回事件不再退回，导致状态与指南「03 已退回待重做」不一致。
- `demo_student05`、`demo_student11` 的 A01 草稿在第二次初始化时被再次保存，草稿版本由 1 变为 2。
- 修复：新增 `a01_first_submit()`（仅无事件时首次提交）与 `a01_resubmit()`（仅在已退回且仅 1 次提交时补交），并在 `a01_draft()` 中跳过已存在草稿版本；未改动任何业务/评分算法。
- 回归：强化 `test_rerun_is_idempotent_and_preserves_passwords`，断言重复初始化前后任务状态、事件数、草稿版本、动态提交、B01 阶段与修订、自主实训记录以及密码哈希完全一致；13 项专项测试通过。
- 修复后重建隔离演示库连续初始化两次，状态快照逐项一致（含用户密码哈希、61 项任务、事件、草稿版本、提交、B01、Posting/Handoff、自主实训），`demo_student03` 保持已退回、草稿版本保持 1。

### 5.2 幂等、数据保护与生产拒绝

- 重复初始化（使用不同密码）：任务/案例/小组/提交/自主实训/用户计数不变；状态快照完全一致；原密码仍可登录、新密码被拒绝。
- 缺少 `--confirm-isolated-demo`：`CommandError` 拒绝；密码少于 12 位：拒绝。
- `platform_config.settings_production` 下执行：`CommandError: 生产配置下禁止初始化演示数据。`，且未创建生产库文件。
- 仓库未跟踪任何数据库、密码、会话或运行产物；`.demo-state/`、`db.sqlite3*` 均在 `.gitignore` 中。

## 6. 最终体验验收

在独立隔离演示库（`.demo-state` 对应目录）中初始化完整演示资源，使用真实教师 `demo_teacher`、`demo_other_teacher` 与学生 `demo_student01/03/05/06` 会话验收：

### 6.1 浏览器体验（26/26 通过）

- 教师：新版工作台（深色侧栏 `rgb(19, 22, 28)`、教学工作台）、会计实训一班班级详情（9 名学生、小组）、教学资源中心七套案例（共 7 个案例：A01、B01、DEMO-A02 至 DEMO-A06）、DEMO-A02 详情、任务 18 两次提交成绩（97.56/100）、审阅页凭证/报表分项 100。
- 学生：学习工作台、任务 17 独立编表已提交 100、本人提交分项成绩、历史成绩（83/100）、错题记录（「次练习有扣分」真实统计）、错题详情、自主实训评分结果 100。
- 实训导航：`demo_student06` A01 凭证页与 `demo_student03` 自主实训编辑页均显示「实训资料 / 凭证录入 / 检查与提交」分组、业务条目与 `aria-current` 高亮。
- 自动生成报表与金额追溯：`demo_student05` 商贸企业任务已提交 100；自动资产负债表加载 31 行、28 个追溯按钮；点击「货币资金·期末余额」打开追溯抽屉，显示金额 55,000.00、规则 1 条、凭证引用 2 条（YW-005-1、YW-006-1），金额与真实凭证一致。
- 独立编表：`demo_student05` 制造企业任务独立编表草稿页可继续编辑。
- 截图证据：`E:/software/kuaiji/RELEASE-FINAL-INT-evidence/shots/`（teacher-01 至 06、student-01 至 12）。

### 6.2 角色与数据权限隔离（31/31 通过）

- 匿名访问工作台/资源中心跳转登录。
- 学生01：可访问本人工作台、任务 17、本人提交；访问他人任务 18、他人提交、他人任务案例接口、学生05 账套报表与接口均 404；学生案例接口不下发 `reference_answers`/`standard_reports`/`scoring_rules`/`explanation`/知识点；学生访问教师资源中心与案例详情 403、班级管理 404；独立编表账套不开放系统生成报表页（404）。
- 学生05：可访问本人自动报表页与账套接口；访问学生01 任务 17 返回 404。
- 教师 `demo_teacher`：可访问本人班级 1、案例 DEMO-A02、任务 18；访问其他教师班级 2、其他班级任务 10 返回 404；不能直接访问学生账套页面（404）。
- 教师 `demo_other_teacher`：可访问班级 2；访问班级 1 返回 404；访问他人案例 DEMO-A02 返回 404。

## 7. 本地体验启动脚本验证

- `start-demo.ps1` + `platform_config.settings_demo`：
  - 首次启动（全新隔离目录，环境变量提供演示密码）：自动迁移并执行 `seed_teaching_demo --confirm-isolated-demo`，输出 61 项任务等统计，服务 `127.0.0.1` 可访问，`demo_teacher` 登录成功；仓库根目录未生成 `db.sqlite3`。
  - 后续启动（已有演示数据目录）：输出「检测到已有演示数据：保留现有账号、任务与成绩，不重复初始化，不重置密码」，直接启动服务。
  - 默认监听 `127.0.0.1`；数据库、附件与上传临时文件均位于独立状态目录，不读取其他开发仓库运行数据库。
- 说明：测试中 PowerShell `*>` 重定向日志为 UTF-16 编码，属于测试记录方式，不影响脚本行为。

## 8. 交付物清单

- 本地启动脚本：`start-demo.ps1`
- 隔离演示配置：`platform_config/settings_demo.py`
- 演示资源命令与模块：`teaching/management/commands/seed_teaching_demo.py`、`teaching/demo/`
- 演示体验指南：`docs/release-demo/README.md`
- V0.3.0 最终版本说明：`docs/release-v0.3.0-final.md`
- 生产部署说明：`docs/release-deployment.md`（含演示资源与生产隔离）
- 本验收报告：`docs/release-final-acceptance.md`
- 外部证据：`E:/software/kuaiji/RELEASE-FINAL-INT-evidence/`（截图、测试日志、验收脚本与 JSON 结果）

## 9. 未执行事项与边界

- 未推送远程、未合并 `master`、未操作正式数据库、未部署服务器。
- 未重复采集此前已验收的 177 张全站截图；本轮仅采集真实演示数据下的体验验收截图。
- 未修改会计计算、评分算法、数据库结构、权限逻辑或已确认接口语义。
