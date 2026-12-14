# RELEASE-DEMO 简明验收报告

- 基线：`2ea59bf4f2458a66319a7afff043a4af61934f55`（v030-release）。
- 独立仓库：`E:/software/kuaiji/v030-release-demo`，分支 `feature/v0.3.0-release-demo`，独立 Git 元数据及对象存储（`git clone --no-hardlinks`）。
- 范围：仅新增演示初始化命令、演示资源模块、专项测试与本文档；未修改 UI、模板、CSS、会计或评分算法，未改动 WorkBuddy 的 v030-ui 仓库。
- 验收日期：2026-12-15。本地提交 SHA 见文末。

## 验收项核对

| # | 验收要求 | 结果 | 证据 |
| --- | --- | --- | --- |
| 1 | 全新隔离数据库成功初始化 | 通过 | 删除 db.sqlite3 后 `migrate` + `seed_teaching_demo` 一次成功：2 教师、12 学生、2 班、4 组、7 案例、61 任务、9 次动态提交 |
| 2 | 重复初始化不产生重复数据 | 通过 | 第二次执行（不同密码）后 Task/CaseResource/Team/DynamicSubmission/PracticeAttempt/用户计数不变；专项测试 `test_rerun_is_idempotent_and_preserves_passwords` |
| 3 | 所有案例通过必要业务检查 | 通过 | 五套转换案例经 `publish_case` 发布前检查（完整性、试算平衡、标准报表复算）；冻结标准报表与黄金账例预期逐项一致（`compare_release`，含净利润、资产合计、年度列可用性）；G07 因利润表阻断按规则不转换 |
| 4 | 教师和学生均可登录体验 | 通过 | 浏览器实测：demo_teacher 登录见一班 7 项任务与状态矩阵；demo_student01 登录见已提交任务、100.00 分（凭证/报表/综合）与自主实训历史成绩 83/100 |
| 5 | 两种报表教学模式正常运行 | 通过 | 独立编表（DEMO-A03、DEMO-A06）：report_score 有值、凭证 60% + 报表 40%；系统生成报表（DEMO-A02/A04/A05）：report_score 为空、仅凭证计分、报表由真实凭证计算 |
| 6 | 历史成绩及错题记录可正常查看 | 通过 | demo_student01 自主实训 83→100 两次记录，83 分含 3 项带解析的错题；浏览器「历史成绩」页实测可见 |
| 7 | 教师与学生权限隔离保持正确 | 通过 | 学生案例接口不下发 reference_answers/standard_reports/scoring_rules；跨班学生访问返回 404；他人提交详情返回 404（专项测试） |
| 8 | 不影响已有数据 | 通过 | 预置 existing_user/existing_teacher/已有班级在初始化后保留且密码可登录；已有账号密码不被重置（专项测试） |

## 附加验证

- 金额追溯：`trace_payload` 对 demo_student01 制造企业账套返回凭证贡献规则，凭证号均为该账套真实凭证，金额与冻结标准一致。
- 教师退回/学生重交：demo_student02 两次提交（首次扣分 → 修正后 100），退回事件与首次快照完整保留。
- B01 分岗：第 1 组已通过（含 Posting），第 2 组含审核退回留痕待审阅，第 3 组待制单，二班待审核。
- `manage.py check` 无问题；`makemigrations --check --dry-run` 无变更（未新增模型）。
- 隔离保护：无 `--confirm-isolated-demo` 拒绝执行；生产配置拒绝执行；密码不足 12 位拒绝执行。

## 专项测试

`manage.py test teaching.test_seed_teaching_demo`：13 项全部通过（约 10 秒）。
覆盖：账号与班级、案例金额核对、任务状态矩阵、两种报表模式、A01/B01 状态、自主成绩与错题、报表追溯、答案不泄露与班级隔离、学生即时成绩、重复执行幂等、已有数据保护、隔离确认。

按任务要求未重复执行 958 项全量测试，留待最终集成统一运行。

## 浏览器实测记录（8003 端口）

- 教师：`/login/` → 工作台「1 个班级」→ 会计实训一班「任务进度」57 行，状态含未提交/已提交/已通过/已退回/实训中/待制单。
- 学生：`/tasks/17/` 提交历史显示「计入成绩 100.00 分 · 第 1 次提交」，凭证分/报表分/综合分均 100.00；`/practice/history/` 显示 A01 两次已完成（#2 100/100、#1 83/100）。

## 交付物

- 初始化命令：`teaching/management/commands/seed_teaching_demo.py`
- 演示资源模块：`teaching/demo/`（cases.py、golden.py、provision.py）
- 专项测试：`teaching/test_seed_teaching_demo.py`
- 账号说明与体验指南：`docs/release-demo/README.md`
- 本报告：`docs/release-demo/acceptance.md`
- 原始黄金账例：`tests/fixtures/reports/golden/`（未改动）

## 本地提交

- 分支：`feature/v0.3.0-release-demo`
- 功能与文档完整提交 SHA：`1037f07810f4f299cb3a7eb72e4ef91e430dece0`
- 本报告 SHA 回填为后续文档提交，最终 HEAD 以 `git rev-parse HEAD` 为准。
- 未推送、未合并 master；未操作正式数据库。
