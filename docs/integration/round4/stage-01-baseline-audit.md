# V0.3.0 第四次双线整合 · 阶段一：开发环境与 Git 基线核查

- 核查日期：2026-12-09 13:15–13:30（GMT+8）
- 核查性质：**只读**。未修改源码、未提交、未推送、未合并、未切换分支、未清理文件、未触碰数据库。
- 报告落盘位置：`E:/software/kuaiji/audit-round4-stage01/stage-01-baseline-audit.md`
- 落盘位置说明：任务书要求生成 `docs/v0.3.0-round4/stage-01-baseline-audit.md`，但本阶段总则为「只允许读取和检查」，且明确「不得为了生成报告修改被检查的工作树」。业务工作树当前未跟踪项为 2 个，若在其中新建 `docs/v0.3.0-round4/`，`git status` 将变为 3 项，等于改变被核查现场。故按任务书第十一节允许的替代方案，改存独立审计目录。阶段二如获授权，可原样复制入库。

---

## A. 本地 Git 状态

### A.1 业务工作树

| 项目 | 值 |
| --- | --- |
| 路径 | `E:/software/kuaiji/v030-resource-center` |
| 分支 | `feature/v0.3.0-resource-center` |
| HEAD | `0b90ba8592b519250635ccc4f4c22ecbec119d4d` |
| 提交树 | `5d98c40839330eb48805b9b4b67cec5c8988c975` |
| 作者 / 时间 | 容祁 · Tue Dec 8 22:42:52 2026 +0800 |
| 提交说明 | `docs: scope 3B-1C-R1 display-layer regression evidence` |
| 已跟踪改动 | 无（`git diff --stat`、`git diff --cached --stat` 均为空） |
| 未跟踪项 | `.handoff-backup-3B-1A-R1/`（12 个文件，149 KB）、`.workbuddy-ai/`（3 个文件，12 KB） |
| 远端 | `origin` → `E:\software\kuaiji\accounting-training-platform`（本地主仓库） |

### A.2 UI 工作树

| 项目 | 值 |
| --- | --- |
| 路径 | `E:/software/kuaiji/v030-ui` |
| 分支 | `feature/v0.3.0-ui` |
| HEAD | `07e4d3bf25aaacd93b485c14a414054b15005fe6` |
| 提交树 | `e272e844a94620bcedbfae775012eec363d869df` |
| 作者 / 时间 | 容祁 · Wed Dec 9 01:37:57 2026 +0800 |
| 提交说明 | `chore(ui-05-r1): drop scratch screenshots from evidence set` |
| 已跟踪改动 | 无（`git diff --stat`、`git diff --cached --stat` 均为空） |
| 未跟踪项 | `.workbuddy-ai/`（2 个文件，36 KB）、`docs/ui-01/`（14 个文件，1.2 MB）、`docs/ui-02/`（18 个文件，860 KB） |
| 远端 | `origin` → 同一本地主仓库 |

### A.3 分支与跟踪关系

业务仓库 `git branch -vv`（两树共用同一对象库，故列出全部）：

| 分支 | 提交 | 工作树 | 上游 |
| --- | --- | --- | --- |
| `feature/v0.3.0-resource-center` | `0b90ba8` | `v030-resource-center` | `origin/feature/v0.3.0-resource-center`（一致） |
| `feature/v0.3.0-ui` | `07e4d3b` | `v030-ui` | `origin/feature/v0.3.0-ui`（落后 5） |
| `integration/v0.3.0-round3` | `e123c4e` | `v030-integration-03` | — |
| `integration/v0.3.0-ui-round1` | `a90f2cf` | `v030-integration-01` | — |
| `integration/v0.3.0-ui-round2` | `3bc59c3` | `v030-integration-02` | — |
| `master` | `e4d12c8` | — | `origin/master`（一致） |

### A.4 工作树注册（`git worktree list`）

```
E:/software/kuaiji/v030-resource-center               0b90ba8 [feature/v0.3.0-resource-center]
C:/Users/lenovo/AppData/Local/Temp/v030-baseline-3b1c e123c4e (detached HEAD)
E:/software/kuaiji/v030-integration-01                a90f2cf [integration/v0.3.0-ui-round1]
E:/software/kuaiji/v030-integration-02                3bc59c3 [integration/v0.3.0-ui-round2]
E:/software/kuaiji/v030-integration-03                e123c4e [integration/v0.3.0-round3]
E:/software/kuaiji/v030-ui                            07e4d3b [feature/v0.3.0-ui]
```

- 三个集成工作树均干净（`git status` 无改动）。
- 存在一条 **残留注册**：`C:/Users/lenovo/AppData/Local/Temp/v030-baseline-3b1c`，detached 于 `e123c4e`，目录仍存在（361 个文件，24 MB），工作区干净。属此前基线比对遗留，本阶段未处理。

### A.5 暂存栈

| 仓库 | stash |
| --- | --- |
| 本地主仓库 | `stash@{0}: On master: Preserve original daily UI before V0.2.1 fast-forward`（1 条，V0.2.1 时期遗留） |
| 业务工作树 | 无 |
| UI 工作树 | 无 |

---

## B. 远端 Git 状态（Gogs）

只读命令：`git ls-remote origin`（在本地主仓库执行，仅读引用，不改工作树）。

| 引用 | 完整 SHA |
| --- | --- |
| `refs/heads/feature/v0.3.0-resource-center` | `0b90ba8592b519250635ccc4f4c22ecbec119d4d` |
| `refs/heads/feature/v0.3.0-ui` | `e123c4e587235af094158d6b6fee50471ed0ff10` |
| `refs/heads/master` | `e4d12c8bce968db5e9a40a20929aae2654ae84b6` |

### B.1 本地与远端关系

| 分支 | 本地 | 远端 | ahead / behind | 非快进风险 |
| --- | --- | --- | --- | --- |
| 业务 | `0b90ba8` | `0b90ba8` | 0 / 0 | 无 |
| UI | `07e4d3b` | `e123c4e` | **+5 / −0** | 无（可快进） |
| master | `e4d12c8` | `e4d12c8` | 0 / 0 | 无 |

- 远端无新增提交（两条分支均未出现本地缺失的远端提交）。
- 本地未推送提交仅 UI 线 5 个：`a7c91a0`、`ebf0cb9`、`b4d4deb`、`76009e4`、`07e4d3b`。
- `git merge-base --is-ancestor origin/<branch> <branch>` 对两条分支均成立，推送路径为纯快进。

---

## C. 提交关系

### C.1 共同祖先

```
git merge-base feature/v0.3.0-resource-center feature/v0.3.0-ui
→ e123c4e587235af094158d6b6fee50471ed0ff10   (树 b7145b9812878dcb95664333c87a914ba0044539)
```

两条功能分支**仍从第三次整合基线 `e123c4e` 分叉**，分叉后各自线性推进，均无合并提交。

### C.2 分叉后的独有提交

业务线 8 个（`3c76abb` → `0b90ba8`）：

```
0b90ba8 docs: scope 3B-1C-R1 display-layer regression evidence
3d46549 docs: record 3B-1C-R1 discard guard and downgrade repair
77ce036 fix(accounting): keep discarded requests dead and forbid silent downgrade
cccdebf docs: fix 3B-1C contract wording
a9e722c docs: document 3B-1C autosave service contract and protections
2bc4cc1 docs: record 3B-1C browser regression on existing pages
4d05b7c docs: record 3B-1C draft autosave and data protection
3c76abb feat(accounting): autosave dynamic voucher drafts with conflict payloads
```

UI 线 5 个（`a7c91a0` → `07e4d3b`）：

```
07e4d3b chore(ui-05-r1): drop scratch screenshots from evidence set
76009e4 docs(ui-05-r1): record Enter, amount and evidence repairs
b4d4deb fix(accounting): restore Enter submit and exact amount display
ebf0cb9 docs(ui-05): record narrow-viewport action bar measurement
a7c91a0 style(accounting): redesign A01 voucher workspace
```

计数校验：`git rev-list --left-right --count 业务...UI` = `8  5`。

### C.3 与稳定版的关系

- `git merge-base master feature/v0.3.0-resource-center` = `e4d12c8`，且 `master` 是业务分支的祖先（V0.2.2 已并入 V0.3.0 开发线）。
- `master` 未包含任何 V0.3.0 提交，稳定版边界未被突破。

### C.4 改动范围与冲突面

| 线 | 改动文件数 | 展示层 | Python / 迁移 / 测试 | 文档 |
| --- | --- | --- | --- | --- |
| 业务 | 13 | **0** | 10（`dynamic_vouchers.py`、`models.py`、迁移 `0007` 与 `0008`、6 个测试文件） | 3 |
| UI | 167 | 6 | **0**（另有 `docs/ui-05-r1/scripts/amounts.test.js` 属证据脚本，非业务代码） | 161（`docs/ui-05*` 证据为主） |

- 两线改动文件**交集仅 1 个**：`docs/development-log.md`（双方均在文末追加条目）。这是第四次整合唯一预期冲突点，属追加式冲突，可按日期顺序保留双方内容。
- 业务线 `e123c4e..HEAD` 内 `*.html/*.css/*.js` 改动为 0，UI 线无任何 Python 改动，源码层面无重叠。

---

## D. UI-05-R1 专项核查

### D.1 提交链与参考 SHA 先后关系

任务书给出的两个参考 SHA 均存在于 UI 分支，先后关系为 `b4d4deb` → `76009e4` → `07e4d3b`：

| 提交 | 类型 | 内容 | 文件 |
| --- | --- | --- | --- |
| `a7c91a0` | UI-05 原始开发 | A01 两入口改七段工作台 | 6 个展示层文件，+486/−53 |
| `ebf0cb9` | 文档 | 窄屏贴底操作条实测记录 | `docs/ui-05/sticky-bar-390.json` 等 |
| `b4d4deb` | **UI-05-R1 修复** | Enter 提交语义、金额精确展示 | 4 个文件，+276/−55 |
| `76009e4` | 文档 + 证据 | R1 验收记录与 97 份证据 | 112 个文件，+6821 |
| `07e4d3b` | 清理 | 删除 2 张草稿截图（`tmp-1366.png`、`tmp-1920.png`） | 2 个文件，−2 |

`b4d4deb..HEAD` 对 `basic_accounting/`、`practice/` 的差异为空，即 R1 修复后源码未再变动。

### D.2 四项必查内容逐条确认

| 要求 | 结论 | 依据 |
| --- | --- | --- |
| UI-05 原始开发 | 已包含 | `a7c91a0`；`voucher_workspace.css`、`voucher_workspace.js`、`voucher_fields.html` 均在树内 |
| UI-05-R1 修复 | 已包含 | `b4d4deb`，4 个文件 +276/−55 |
| R1 独立复验通过记录 | 已包含（仓外） | `E:/software/kuaiji/audit-ui-05-r1-b4d4deb/UI-05-R1-independent-acceptance.md`；工单 #45 评论 `#issuecomment-78` |
| 用户人工视觉确认通过记录 | **未入库、未入工单** | 用户已口头确认截图通过；`#45`、`#27`、Wiki 均无对应记录 → 见 G.2 |
| 金额展示层修复 | 已包含 | `parseAmount` 改为 BigInt 整数分值；`formatCents` 不做舍入 |
| Enter 默认提交行为恢复 | 已包含 | 两入口 `type=submit` 按钮 DOM 首位为 `value="submit"` |
| 自动保存状态展示修复 | 已包含 | `MutationObserver` 监听 `#draft-status` 的 `data-state` 重算 |

### D.3 四个文件的最终状态（HEAD `07e4d3b`）

| 文件 | Blob |
| --- | --- |
| `basic_accounting/templates/basic_accounting/edit.html` | `a2d2e343a67a6cc247b0c8126aa72c0865ab3792` |
| `basic_accounting/templates/basic_accounting/voucher_workspace.css` | `711c2178b4c13a98e431af6b6e45c032aceb9d1d` |
| `basic_accounting/templates/basic_accounting/voucher_workspace.js` | `7fe70afc0b1a675c1bb6a1722db607ff5e9ece9b` |
| `practice/templates/practice/edit.html` | `de3fc47403e3df849c8ce949af7e18ea42b56d84` |

关键实现核对：

1. **Enter 语义**：`practice/edit.html` 第 73/74 行为 `value="submit"` → `value="save"`；`basic_accounting/edit.html` 第 50/51 行同序。基线 `e123c4e` 同为 submit 在前，故本次是「恢复」而非新增行为。
2. **金额口径**：`parseAmount` 用 `BigInt` 按十进制位移换算为整数分值，`shift < 0` 时要求整除，否则判 `scale` 错误；`formatCents` 用整数除法与取余，无 `toFixed`、无浮点。`600.255` 这类输入不再被静默舍入为 `600.25`。
3. **空白与非法态**：`entrySummary` 区分 `empty / partial / balanced / unbalanced / format / range / scale`；空白显示「借贷未填写」，非法金额使合计显示不可用，不再出现 `0.00` 已平衡。
4. **自动保存状态**：`MutationObserver` 观察 `#draft-status` 的属性与子树变化后重算，草稿恢复（直接写值、不派发 `input`）时展示不会滞后。

### D.4 独立复验证据

| 项目 | 内容 |
| --- | --- |
| 报告 | `audit-ui-05-r1-b4d4deb/UI-05-R1-independent-acceptance.md` |
| 复验对象 | `b4d4deb`（树 `f4b756b`） |
| 对照树 | `e123c4e`（基线）、`ebf0cb9`（原验收）、`b4d4deb`（修复） |
| 断言 | 修复树 550 项全通过；基线树 48 项全通过；缺陷树 91 项中 35 项按预期失败（D1–D4 复现） |
| 截图 | 89 张（修复树 81、基线 8） |
| 证据文件 | `SHA256SUMS-evidence.txt` 106 条；目录 1325 个文件 / 95 MB |
| 结论 | 通过，无阻塞缺陷；#45 保持开放待正式发布后关闭 |

### D.5 已验收源码是否遗漏

`git diff --name-status e123c4e..HEAD` 的非文档部分仅 6 个展示层文件，与 UI-05 + UI-05-R1 声明的改动范围完全一致，**未发现遗漏或多余源码改动**。

---

## E. 受保护资产

### E.1 各阶段证据目录（均在仓库外，未被 Git 跟踪）

| 目录 | 文件数 | 大小 |
| --- | --- | --- |
| `phase3a-r1-verification` | 552 | 33 MB |
| `phase3a-r2-verification` | 28 | 2.1 MB |
| `phase3a-r3-verification` | 345 | 53 MB |
| `phase3b1a-evidence` | 149 | 4.4 MB |
| `phase3b1a-r1-evidence` | 1177 | 96 MB |
| `phase3b1b-evidence` | 888 | 51 MB |
| `phase3b1b-r1-baseline-check` | 177 | 3.0 MB |
| `phase3b1b-r1-evidence` | 16 | 1.1 MB |
| `phase3b1b-r1-verification` | 183 | 5.8 MB |
| `phase3b1c-evidence` | 102 | 9.7 MB |
| `phase3b1c-r1-evidence` | 401 | 26 MB |
| `ui05r1-evidence` | 907 | 66 MB |
| `v030-round3-evidence` | 1343 | 131 MB |
| `v030-integration-01-evidence` | 1795 | 100 MB |
| `v030-integration-02-evidence` | 1302 | 103 MB |
| `release-3b1c-r1`（本轮发布报告） | 1 | 8 KB |

### E.2 独立审计目录（仓库外）

| 目录 | 文件数 | 大小 |
| --- | --- | --- |
| `audit-3b1b-09dfa15` | 10841 | 119 MB |
| `audit-3b1b-r1-9ddc125` | 433 | 9.7 MB |
| `audit-3b1c-4d05b7c` | 4304 | 342 MB |
| `audit-3b1c-cccdebf` | 862 | 58 MB |
| `audit-3b1c-r1-77ce036` | 776 | 51 MB |
| `audit-release-cccdebf` | 368 | 24 MB |
| `audit-ui-04-0865521` | 398 | 11 MB |
| `audit-ui-04-r1` | 5446 | 477 MB |
| `audit-ui-04-r1-recheck` | 679 | 27 MB |
| `audit-ui-04-r1v` | 752 | 32 MB |
| `audit-ui-05-ebf0cb9` | 898 | 65 MB |
| `audit-ui-05-r1-b4d4deb` | 1325 | 95 MB |
| `audit-v030-3b1a-r1-18b7afc` | 1370 | 60 MB |
| `audit-v030-phase3a-a59cd10` | 1029 | 51 MB |
| `audit-v030-phase3a-r1-f64a78b` | 565 | 29 MB |
| `audit-v030-phase3a-r2-c656e8a` | 404 | 19 MB |
| `audit-v030-phase3a-r3-3697422` | 406 | 19 MB |
| `audit-v030-phase3b-1a-37be5e1` | 979 | 36 MB |
| `audit-v030-ui03-94b9359` | 1201 | 63 MB |

上述目录内均无 `.git`（`git archive` 导出，非嵌套仓库）。

### E.3 工作树内未跟踪项

| 路径 | 文件数 | 大小 | 说明 |
| --- | --- | --- | --- |
| `v030-resource-center/.handoff-backup-3B-1A-R1` | 12 | 149 KB | 3B-1A-R1 交接备份，3B-1A-R1 时期遗留 |
| `v030-resource-center/.workbuddy-ai` | 3 | 12 KB | 工具数据与项目记忆 |
| `v030-ui/.workbuddy-ai` | 2 | 36 KB | 工具数据 |
| `v030-ui/docs/ui-01` | 14 | 1.2 MB | UI-01 证据，未纳入 Git |
| `v030-ui/docs/ui-02` | 18 | 860 KB | UI-02 证据，未纳入 Git |

### E.4 数据库文件

| 路径 | 大小 | Git 跟踪 |
| --- | --- | --- |
| `v030-resource-center/db.sqlite3` | 0 B（SHA-256 `e3b0c442…`） | 否 |
| `v030-ui/db.sqlite3` | 851 968 B | 否 |
| `accounting-training-platform/db.sqlite3` | 323 584 B | 否 |

三个库均未被跟踪，未执行任何迁移或写入。

### E.5 完整性

本阶段未对上述资产做任何移动、删除或改写。核查只读取了目录树、文件数与大小，未打开或修改文件内容。

---

## F. 工单与 Wiki

### F.1 工单

| 工单 | 标题 | 状态 | 标签 | 评论数 |
| --- | --- | --- | --- | --- |
| [#20](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/20) | 3B-1C 草稿及数据保护 | **Closed** | 业务、待验收 | 11 |
| [#27](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/27) | 首页人工视觉确认 | Open | UI | 2 |
| [#38](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/38) | V0.3.0 第二次双线整合 | **Closed** | 业务 | 2 |
| [#45](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/45) | UI-05 A01 凭证录入工作台视觉改造 | Open | UI、待验收 | 5 |

最近评论要点：

- **#45**：评论 1 为 UI-05 开工（基线 `e123c4e`、提交 `a7c91a0`）；评论 2 为窄屏贴底条实测（`ebf0cb9`）；评论 3 为 UI-05 独立验收通过（基线 `ebf0cb9`，215+23 项断言、86 张截图）；评论 4 为 UI-05-R1 修复待复验（`b4d4deb`）；评论 5（`#issuecomment-78`，约 28 分钟前）为 **UI-05-R1 独立复验通过**（550/48/91 项断言、89 张截图）。工单保持开放等待发布。
- **#20**：11 条评论覆盖 3B-1C 开发、验收、发布、审计侧第二轮复验与计数更正，最终关闭；记录的发布提交为 `cccdebf`。
- **#27**：跟踪范围为 UI-01、UI-02、UI-03 的人工视觉确认，**未包含 UI-05 / UI-05-R1**。
- **#38**：第二次双线整合，已关闭。

### F.2 用户人工视觉确认的事实状态

用户已明确确认 UI-05-R1 截图通过。按任务书要求，本报告将其记为**已确认的项目状态**，但核查发现：该确认目前**没有任何工单评论、Wiki 条目或仓库文档承载**（`#45` 最新评论仅到「独立复验通过」，`#27` 未覆盖 UI-05，Wiki 仅记「待发布」）。本阶段按要求不修改工单。

### F.3 Wiki

| 项目 | 值 |
| --- | --- |
| 克隆目录 | `E:/software/kuaiji/project-management-v030/wiki` |
| HEAD | `89579bf271dac1c6e1cd4168815d3df7697c181d` |
| 与远端 | 一致（`master...origin/master` 无领先落后） |
| 最近提交 | `89579bf` UI-05-R1 独立复验通过 → `d3621a1` UI-05-R1 修复 → `edf1c7b` 3B-1C-R1 发布收尾 |

四个页面当前记录：

| 页面 | 第三次整合 | 3B-1C / R1 | UI-05 / R1 | 第四次整合 | 3B-2A / UI-06 |
| --- | --- | --- | --- | --- | --- |
| `Home.md` | 记 `e123c4e`、树 `b7145b9`，标注「最新共同基线」 | 3B-1C-R1 已验收已发布 `0b90ba8` | 「独立验收后完成 R1…已独立复验通过，等待发布收尾」 | 「保持待启动」 | 3B-2「未启动」；UI-06 未提及 |
| `Development-Plan.md` | 同 | 3B-1C-R1「独立验收通过，分支已发布」 | 「独立复验通过，待发布」，含 689 项断言明细 | 「保持待启动」 | 3B-2 行「待办」；UI-06 未提及 |
| `Development-Log.md` | 有独立条目 | 有独立条目 | UI-05、UI-05-R1 修复、UI-05-R1 复验三条 | 未记录 | 3B-2A 仅在遗留风险中出现；UI-06 仅在「未启动 UI-06」出现 |
| `Release-History.md` | 有 | 有 3B-1C 与 3B-1C-R1 行 | **无 UI-05 / UI-05-R1 行**，仅在「V0.3.0 后续」行提到「UI-05 独立验收通过、等待发布收尾」 | 无 | 无 |

过时或矛盾项：

1. `Release-History.md` 缺 UI-05 与 UI-05-R1 两行，与 `Development-Plan.md`、`Development-Log.md` 的详细记录不一致。
2. `Release-History.md` 的「V0.3.0 后续」行仍写「UI-05 独立验收通过、等待发布收尾」，未反映 R1 已独立复验通过。
3. `Home.md` 第 9 行「最新共同基线」仍指向 `e123c4e`；作为「第三次整合基线」表述正确，但业务分支已到 `0b90ba8`、UI 到 `07e4d3b`，若读者按「最新」理解为当前分支 HEAD 会误判。
4. 无「第四次双线整合」计划条目（阶段一尚未立项，属预期状态，不算缺陷）。

---

## G. 风险清单

| # | 级别 | 风险 | 影响 | 建议 |
| --- | --- | --- | --- | --- |
| G.1 | 中 | UI 线 5 个提交未推送，Gogs `feature/v0.3.0-ui` 仍停在 `e123c4e` | 从远端取 UI 代码会得到 UI-05 之前的版本；第四次整合若以远端为准将丢失 UI-05/R1 | 阶段二前先完成 UI 发布收尾（快进推送，无强推需要） |
| G.2 | 中 | 用户对 UI-05-R1 截图的人工视觉确认无任何正式记录 | 验收链缺一环，后续审计无法复核「谁在何时确认了什么」 | 阶段二在 #45（或 #27）补记确认结论、日期与截图范围 |
| G.3 | 低 | `Release-History.md` 缺 UI-05 / UI-05-R1 行，后续行表述过时 | 版本记录与计划、日志三处不一致 | 阶段二统一补齐 |
| G.4 | 低 | `v030-ui/docs/ui-05/acceptance.md` 第 8 行仍写「交付状态：待独立验收与人工视觉确认」 | 文档快照过期，易被误读为未验收 | 阶段二在 R1 记录中标注该行已被取代，或直接更正 |
| G.5 | 低 | #20 已关闭但标签仍为「业务、待验收」 | 工单看板口径不一致 | 阶段二调整为已发布类标签 |
| G.6 | 低 | 残留工作树注册 `C:\Users\lenovo\AppData\Local\Temp\v030-baseline-3b1c`（detached `e123c4e`，361 文件 / 24 MB） | 占用磁盘；`git worktree prune` 前若误删目录会产生失效注册 | 阶段二经人工确认后 `git worktree prune`，本阶段不动 |
| G.7 | 低 | 两线唯一改动交集 `docs/development-log.md` | 第四次整合必然产生追加式冲突 | 按日期顺序保留双方条目，禁止 `ours`/`theirs` 整体取舍 |
| G.8 | 低 | 本地主仓库存在 `stash@{0}`（V0.2.1 时期） | 误 `stash drop` 将丢失历史快照 | 整合期间不执行任何 stash 操作 |
| G.9 | 低 | 展示层 5 处比服务端更严格（下划线位置、非 ASCII 数字等），见 R1 复验报告第十一节 | 不影响提交与判定，属口径差异 | 后续统一或在文档说明，不阻塞整合 |
| G.10 | 低 | 开发方 `docs/ui-05-r1/acceptance.md` 的 F04 证据描述与实物不完全一致（缺 4 张抵消态） | 证据描述准确性 | 阶段二修正描述，或引用独立复验报告 |
| G.11 | 低 | `allow_downgrade=True` 兼容参数仍在 `update_voucher` | 3B-2A 前须清理 | 已在 3B-1C-R1 遗留风险登记，保持跟踪 |
| G.12 | 低 | `0008` 迁移回退会删除墓碑历史 | 运维回退有数据丢失风险 | 已在遗留风险登记，回退前须备份墓碑表 |

未发现：远端新增提交、非快进风险、已验收提交缺失、现存冲突标记、受保护文件被删除或改写。

---

## H. 阶段结论

| 问题 | 结论 |
| --- | --- |
| 是否具备进入阶段二的条件？ | **具备**。两条分支仍从 `e123c4e` 分叉，源码无重叠，唯一交集为追加式文档；两树均无已跟踪改动，远端无新增提交，无现存冲突。建议阶段二开工前先处理 G.1（UI 推送决策）与 G.2（视觉确认入档）两项非阻塞前置。 |
| 是否存在未提交修改？ | **不存在已跟踪文件的未提交或已暂存修改**。仅有未跟踪目录：业务 2 个（`.handoff-backup-3B-1A-R1/`、`.workbuddy-ai/`）、UI 3 个（`.workbuddy-ai/`、`docs/ui-01/`、`docs/ui-02/`），均为历史证据或工具数据，按原样保留。 |
| 是否存在远端分支差异？ | **存在一处**：UI 本地领先远端 5 个提交（`a7c91a0`..`07e4d3b`），远端仍 `e123c4e`。业务线与 master 均与远端一致。差异为纯快进，无强推需要。 |
| 是否存在缺失的已验收提交？ | **不存在**。业务线 3B-1C-R1 四个关键 Blob 与验收记录相符（`7998cb4` / `6313542` / `b461449` / `d313377`）；UI 线 UI-05（`a7c91a0`）与 UI-05-R1（`b4d4deb`）均已包含在分支内，`b4d4deb..HEAD` 无源码改动。 |
| 是否存在需要人工处理的冲突？ | **无现存冲突**。预期冲突点为 `docs/development-log.md`（双方文末追加），属可机械合并的追加式冲突，但需人工确认条目顺序。 |
| 是否存在受保护文件风险？ | **无删除或改写风险**。全部证据与审计目录原状；唯一需人工决策的是残留工作树注册 G.6。 |

### 本阶段未做的事（按要求）

未修改任何源码、数据库、文件；未执行 commit / push / merge / reset / clean / checkout；未切换分支；未启动 3B-2A 或 UI-06；未终止任何开发线服务；未修改 master；未清理任何历史证据。

### 实际执行的只读命令

```
git status --short --branch / git branch -vv / git log --oneline --decorate -15
git log --graph --oneline --decorate --all -40 / git remote -v / git worktree list
git diff --stat / git diff --cached --stat / git rev-parse HEAD / git show -s --format=fuller HEAD
git ls-tree HEAD <paths> / git show <sha>:<path> / git diff --name-status <a>..<b>
git merge-base / git merge-base --is-ancestor / git rev-list --left-right --count
git stash list / git ls-remote origin / find / du / wc（仅统计，未改动）
Gogs 网页只读会话：读取 #20 #27 #38 #45 的状态、标签与评论（未发评论、未改标签）
```

---

**核查完成，按要求停止。不进入阶段二，不自行修复上述任何问题。**
