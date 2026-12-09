# V0.3.0 第四次双线整合 · 阶段三：建立独立整合分支与合并提交

- 日期：2026-12-09
- 整合工作树：`E:/software/kuaiji/v030-integration-04`
- 整合分支：`integration/v0.3.0-round4`
- 整合提交：`222c13e1a6ac1020311c351f6afabed771aab973`
- 结论：**合并成功，唯一冲突已按双方内容全量保留解决，未推送、未改动任何原分支。**

---

## 一、开工前本地及 Gogs 状态

### 1.1 固定基线复核（全部一致）

| 项目 | 任务书基准 | 实测 | 结果 |
| --- | --- | --- | --- |
| 第三次整合共同基线 | `e123c4e` | `e123c4e587235af094158d6b6fee50471ed0ff10` | 一致 |
| 业务线已发布提交 | `0b90ba8` | `0b90ba8592b519250635ccc4f4c22ecbec119d4d` | 一致 |
| 业务线提交树 | `5d98c40` | `5d98c40839330eb48805b9b4b67cec5c8988c975` | 一致 |
| UI 线已发布提交 | `6f4c341` | `6f4c341b1e61a0c81f62923f653bd3422e84534e` | 一致 |
| UI 线提交树 | `d2390c3` | `d2390c31e24dc3f61be81e1a335642a3e7676bd9` | 一致 |
| 稳定版 `master` | `e4d12c8` | `e4d12c8bce968db5e9a40a20929aae2654ae84b6` | 一致 |
| 最新 Wiki | `cb5ab5e` | `cb5ab5e1d5ebc4a977cef0c121b1d3c7cdd98717` | 一致 |

### 1.2 Gogs 真实远端（直连 Git 地址，非 `origin` 中转）

```
GIT_TERMINAL_PROMPT=0 GCM_INTERACTIVE=never git ls-remote \
  https://gogs.swut.cn/202401070931/accounting-training-platform.git \
  refs/heads/feature/v0.3.0-resource-center refs/heads/feature/v0.3.0-ui refs/heads/master
```

| 分支 | Gogs SHA | 与本地 |
| --- | --- | --- |
| `feature/v0.3.0-resource-center` | `0b90ba8592b519250635ccc4f4c22ecbec119d4d` | 一致 |
| `feature/v0.3.0-ui` | `6f4c341b1e61a0c81f62923f653bd3422e84534e` | 一致 |
| `master` | `e4d12c8bce968db5e9a40a20929aae2654ae84b6` | 一致 |

### 1.3 工作树状态

| 工作树 | HEAD | 已跟踪改动 | 未跟踪项 |
| --- | --- | --- | --- |
| 业务 | `0b90ba8` | 无 | `.handoff-backup-3B-1A-R1/`、`.workbuddy-ai/`、`docs/v0.3.0-round4/`（阶段二报告） |
| UI | `6f4c341` | 无 | `.workbuddy-ai/`、`docs/ui-01/`、`docs/ui-02/` |
| 本地主仓库 | `master` `e4d12c8` | 无 | 无 |

暂存区均为空。

### 1.4 分叉结构

- 共同祖先：`e123c4e587235af094158d6b6fee50471ed0ff10`（仍为第三次整合基线）。
- 分叉后独有提交：业务线 **8** 个、UI 线 **6** 个（`git rev-list --left-right --count` = `8 6`）。
- 阶段二之后无未经确认的新提交。

基线全部一致，未触发停止条件。

---

## 二、整合工作树与分支创建

| 项目 | 值 |
| --- | --- |
| 目录 | `E:/software/kuaiji/v030-integration-04`（创建前不存在） |
| 分支 | `integration/v0.3.0-round4`（创建前不存在，无同名分支） |
| 命令 | `git worktree add -b integration/v0.3.0-round4 E:/software/kuaiji/v030-integration-04 0b90ba8592b519250635ccc4f4c22ecbec119d4d` |
| 起点 | `0b90ba8`（业务线完整发布提交），树 `5d98c40` |
| 初始状态 | 无未提交修改，无 `db.sqlite3`，不占用业务线或 UI 线分支 |
| 证据目录 | `E:/software/kuaiji/v030-round4-evidence`（新建） |

所属仓库为业务仓库对象库（与业务/UI 工作树共享），对象完整可用。未启动 Django 服务。

创建后 `git worktree list` 共 7 条：业务、UI、整合 01/02/03/04、以及残留的临时工作树 `v030-baseline-3b1c`。

---

## 三、双方提交清单与提交图

### 3.1 提交图

```
*   222c13e (HEAD -> integration/v0.3.0-round4) merge: integrate V0.3.0 round four
|\
| * 6f4c341 (origin/feature/v0.3.0-ui, feature/v0.3.0-ui) docs(ui-05): record R1 visual confirmation and release
| * 07e4d3b chore(ui-05-r1): drop scratch screenshots from evidence set
| * 76009e4 docs(ui-05-r1): record Enter, amount and evidence repairs
| * b4d4deb fix(accounting): restore Enter submit and exact amount display
| * ebf0cb9 docs(ui-05): record narrow-viewport action bar measurement
| * a7c91a0 style(accounting): redesign A01 voucher workspace
* | 0b90ba8 (origin/feature/v0.3.0-resource-center, feature/v0.3.0-resource-center) docs: scope 3B-1C-R1 display-layer regression evidence
* | 3d46549 docs: record 3B-1C-R1 discard guard and downgrade repair
* | 77ce036 fix(accounting): keep discarded requests dead and forbid silent downgrade
* | cccdebf docs: fix 3B-1C contract wording
* | a9e722c docs: document 3B-1C autosave service contract and protections
* | 2bc4cc1 docs: record 3B-1C browser regression on existing pages
* | 4d05b7c docs: record 3B-1C draft autosave and data protection
* | 3c76abb feat(accounting): autosave dynamic voucher drafts with conflict payloads
|/
* e123c4e (integration/v0.3.0-round3) docs: reference integration release commit without self-pinning
```

### 3.2 业务线 8 个提交

`3c76abb` → `4d05b7c` → `2bc4cc1` → `a9e722c` → `cccdebf` → `77ce036` → `3d46549` → `0b90ba8`

### 3.3 UI 线 6 个提交

`a7c91a0` → `ebf0cb9` → `b4d4deb` → `76009e4` → `07e4d3b` → `6f4c341`

---

## 四、合并前差异分析

以 `e123c4e` 为基线，`git diff --name-status` 逐项分类：

| 类别 | 业务线 | UI 线 |
| --- | --- | --- |
| Python 业务源码 | 1（`teaching/dynamic_vouchers.py`） | 0 |
| 数据模型 | 1（`teaching/models.py`） | 0 |
| 数据库迁移 | 2（`0007`、`0008`） | 0 |
| 自动化测试 | 6（`test_dynamic_vouchers`、`test_voucher_autosave`、`test_voucher_discard_guard`、`test_voucher_lifecycle`、`test_voucher_snapshot_processes`、`test_voucher_snapshot_reads`） | 0 |
| HTML 模板 | 0 | 4（两入口 `edit.html`、`voucher_fields.html`、`student_navigation.html`） |
| CSS 样式 | 0 | 1（`voucher_workspace.css`） |
| JavaScript | 0 | 1（`voucher_workspace.js`，另 `docs/ui-05-r1/scripts/amounts.test.js` 属证据脚本） |
| 文档 | 3 | 4 |
| 截图及其他证据 | 0 | 158 |
| **合计** | **13** | **168** |

### 4.1 交集

重新计算本轮实际交集：**仅 `docs/development-log.md` 一处**，与阶段一结论一致，未出现额外交集。

### 4.2 业务线内容确认

| 要求 | 证据 |
| --- | --- |
| 3B-1C 动态凭证草稿保护 | `teaching/dynamic_vouchers.py`（`save_draft`、`reopen_voucher`、`discard_draft`、`VoucherConflict`） |
| `0007` 会话标识迁移 | `teaching/migrations/0007_dynamicvoucher_session_id.py`（Blob `5718174`） |
| `0008` 草稿请求墓碑迁移 | `teaching/migrations/0008_discardedvoucherrequest.py`（Blob `b461449`） |
| 3B-1C-R1 生命周期安全修复 | `77ce036`；墓碑表模型 + `allow_downgrade` 默认 `False` |
| 201 项自动化对应代码 | 6 个测试文件全部在合并树内，Blob 与 `0b90ba8` 逐一相同 |

### 4.3 UI 线内容确认

| 要求 | 证据 |
| --- | --- |
| UI-05 A01 凭证录入工作台 | `a7c91a0`，4 个模板 + 1 CSS + 1 JS |
| UI-05-R1 Enter 提交语义恢复 | 两入口 `type=submit` 按钮 DOM 首位为 `value="submit"`（`b4d4deb`） |
| 精确整数分值计算 | `parseAmount` 用 `BigInt` 十进制位移，`formatCents` 不舍入 |
| 空白 / 非法 / 差额抵消状态 | `entrySummary` 七态 + `summarize` 汇总口径 |
| 自动保存状态展示 | `MutationObserver` 跟随 `#draft-status` 的 `data-state` 重算 |
| 全部已验收模板及证据 | 168 个文件全部进入合并树，`docs/ui-05/`（50）、`docs/ui-05-r1/`（111）完整 |

---

## 五、实际冲突与处理

### 5.1 合并命令与输出

```
git merge --no-ff --no-commit 6f4c341b1e61a0c81f62923f653bd3422e84534e

Auto-merging docs/development-log.md
CONFLICT (content): Merge conflict in docs/development-log.md
Automatic merge failed; fix conflicts and then commit the result.
```

- `--no-ff` 保留双方完整历史，未使用 rebase，未使用 squash。
- 实际冲突 **1 处**，即预期的 `docs/development-log.md`；无源码、迁移、测试、模板冲突。

### 5.2 冲突结构

| 版本 | 行数 | 尾部新增章节 |
| --- | --- | --- |
| 共同基线 `e123c4e` | 153 | 止于「第三次双线整合」 |
| 业务线 `0b90ba8` | 172 | +「3B-1C 草稿及数据保护」、「3B-1C-R1 草稿生命周期安全修复」 |
| UI 线 `6f4c341` | 162 | +「UI-05 A01 凭证录入工作台视觉改造」 |

冲突标记位于第 155 / 174 / 183 行，属双方在同一位置追加条目的典型追加式冲突。

### 5.3 处理方式

- 保留共同历史内容（1–154 行原样）。
- 依次保留业务线两节、UI 线一节，顺序为 `3B-1C` → `3B-1C-R1` → `UI-05`（按日期与任务逻辑，与 Wiki 记录顺序一致）。
- 未使用 `ours` / `theirs` 整体取舍，未改写任何一方条目文字，未删除冲突标记外的任何内容。
- 解决后 181 行 = 153 + 19（业务新增）+ 9（UI 新增），章节计数 26 节，三个新章节各出现 1 次。
- 冲突标记清零。

### 5.4 证据

| 文件 | 内容 |
| --- | --- |
| `v030-round4-evidence/devlog-base.md` | 共同基线版本 |
| `v030-round4-evidence/devlog-ours.md` | 业务线版本 |
| `v030-round4-evidence/devlog-theirs.md` | UI 线版本 |
| `v030-round4-evidence/devlog-resolved.md` | 解决后版本 |

---

## 六、非文档源码一致性检查

### 6.1 范围

不是只查 8 个关键文件：对**双方各自修改的全部文件**逐一比对暂存区 Blob 与其来源分支。

| 项目 | 数值 |
| --- | --- |
| 业务线改动文件 | 13 |
| UI 线改动文件 | 168 |
| 去重合计 | 180 |
| 逐文件 Blob 核对 | 179（唯一交集 `docs/development-log.md` 由冲突解决产生，单独校验） |
| 不一致 | **0** |
| 合并后缺失 | **0** |
| 两方都没有的额外文件 | **0** |

### 6.2 八个关键文件

| 文件 | 期望 | 实测 | 结果 |
| --- | --- | --- | --- |
| `teaching/dynamic_vouchers.py` | `7998cb4` | `7998cb4` | 一致 |
| `teaching/models.py` | `6313542` | `6313542` | 一致 |
| `teaching/migrations/0008_discardedvoucherrequest.py` | `b461449` | `b461449` | 一致 |
| `teaching/test_voucher_discard_guard.py` | `d313377` | `d313377` | 一致 |
| `basic_accounting/.../edit.html` | `a2d2e34` | `a2d2e34` | 一致 |
| `basic_accounting/.../voucher_workspace.css` | `711c217` | `711c217` | 一致 |
| `basic_accounting/.../voucher_workspace.js` | `7fe70af` | `7fe70af` | 一致 |
| `practice/templates/practice/edit.html` | `de3fc47` | `de3fc47` | 一致 |

补充核对：`0007` 迁移 Blob `5718174`，与业务线发布版本一致；`voucher_fields.html`、`student_navigation.html` 及其余 170 个改动文件均与来源分支逐字节相同。

### 6.3 测试断言完整性

6 个测试文件与 `0b90ba8` 的 Blob 完全相同（内容逐字节一致），因此不存在断言被删除、覆盖或降低的情况。未执行测试本身（属阶段四、五）。

---

## 七、历史证据保留情况

| 项目 | 结果 |
| --- | --- |
| 业务侧 369 个文件 | 合并后全部存在 |
| UI 侧 525 个文件 | 合并后全部存在 |
| 合并结果文件总数 | 532（= 双方并集，无额外、无缺失） |
| `docs/ui-05/` | 50 个文件，完整 |
| `docs/ui-05-r1/` | 111 个文件（含 `release.md`），完整 |
| 业务线 3 份文档 | `development-log.md`（合并）、`v0.3.0-phase3b-1c-acceptance.md`、`v0.3.0-phase3b-1c-r1-repair.md` 全部在树内 |
| 唯一 `.log` 文件 | `docs/ui-design/resource-center-evidence/regression.log`，基线 `e123c4e` 已存在的继承文件，非本轮新增 |

---

## 八、整合提交

| 项目 | 值 |
| --- | --- |
| 完整 SHA | `222c13e1a6ac1020311c351f6afabed771aab973` |
| 提交树 | `b3e6aeef1c0707499f318848aba87ed2ff2905ec` |
| 第一父提交 | `0b90ba8592b519250635ccc4f4c22ecbec119d4d`（业务线） |
| 第二父提交 | `6f4c341b1e61a0c81f62923f653bd3422e84534e`（UI 线） |
| 提交说明 | `merge: integrate V0.3.0 round four`（正文记录冲突处理与一致性结论） |
| 作者 / 时间 | 容祁 · 2026-12-09 14:22:39 +0800 |
| 改动统计 | 168 个文件，+10680 / −53（相对第一父） |

校验：

1. 第一父为 `0b90ba8`、第二父为 `6f4c341` —— 通过（`git rev-list --parents -n 1`）。
2. 两条已发布分支均为整合提交祖先 —— 通过。
3. 分叉后独有提交全部保留：`e123c4e..HEAD` 共 15 个提交 = 8（业务）+ 6（UI）+ 1（合并）。
4. 整合工作树无未解决冲突、无已跟踪文件的未提交修改。
5. 未推送整合分支。

---

## 九、工程静态检查

| 检查 | 结果 |
| --- | --- |
| 未解决冲突数 | 0 |
| `git diff --check` | 通过 |
| `git diff --cached --check` | 通过 |
| 暂存区数据库文件 | 0 |
| 暂存区凭据 / 密钥（`.env`/`.pem`/`.key`/`.p12`） | 0 |
| 暂存区缓存（`__pycache__`/`.pyc`） | 0 |
| 暂存区临时文件 | 0 |

未执行数据库迁移、全量测试与 Chrome 验收（属阶段四、五）。

---

## 十、合并后工作树与远端状态

| 对象 | HEAD | 状态 |
| --- | --- | --- |
| 业务工作树 | `0b90ba8`（未变） | 3 个未跟踪项原状 |
| UI 工作树 | `6f4c341`（未变） | 3 个未跟踪项原状 |
| 本地主仓库 | `master` `e4d12c8`（未变） | 干净 |
| 整合工作树 | `222c13e` | 干净，无未跟踪项 |
| `v030-integration-01` | `a90f2cf` | 0 项改动 |
| `v030-integration-02` | `3bc59c3` | 0 项改动 |
| `v030-integration-03` | `e123c4e` | 0 项改动 |
| 临时工作树 `v030-baseline-3b1c` | `e123c4e`（detached） | 未触碰 |
| Gogs 业务分支 | `0b90ba8` | 未变 |
| Gogs UI 分支 | `6f4c341` | 未变 |
| Gogs `master` | `e4d12c8` | 未变 |

整合分支仅存在于本地，未推送。

---

## 十一、受保护资产完整性核验

建立本轮清单：`v030-round4-evidence/protected-assets.json`（41 个目录）与逐文件明细 `protected-assets.files.sha256`（42452 行）。

合计：**41 个目录、42452 个文件、2237.5 MiB**。

合并完成后按同一清单重新计算文件数、字节数与目录树 SHA256：

```
未变化 41 个目录，变化 0 个
```

覆盖范围：

- 业务交接备份 `.handoff-backup-3B-1A-R1`、两线 `.workbuddy-ai`
- UI-01（14）、UI-02（18）证据
- 3A-R1/R2/R3 验证、3B-1A/A-R1/B/B-R1/C/C-R1 各阶段证据
- `ui05r1-evidence`（907）、`v030-round3-evidence`（1343）、第一/二次整合证据
- 19 个独立审计目录（含 `audit-ui-05-r1-b4d4deb` 1325 个文件）
- 阶段一审计报告、3B-1C-R1 发布报告

未删除、未移动、未覆盖任何历史证据；未清理旧工作树；未删除 `stash@{0}`。

---

## 十二、工单

查询结果：当前最高工单为 **#45**（UI-05，已关闭）；`#46` 返回 404，**不存在第四次整合专项工单**。

本阶段未创建、未关闭、未修改任何工单。

---

## 十三、是否具备进入阶段四的条件

| 问题 | 结论 |
| --- | --- |
| 合并是否成功？ | **成功**。`--no-ff` 合并完成，整合提交 `222c13e` 已生成。 |
| 实际发生多少处冲突？ | **1 处**，`docs/development-log.md`，追加式冲突，已按双方内容全量保留解决。 |
| 双方已验收源码是否完整保留？ | **完整**。179 个非冲突文件逐字节与来源分支相同；8 个关键 Blob 全部相符；双方文件并集无缺失、无额外。 |
| 两个父提交是否正确？ | **正确**。第一父 `0b90ba8`（业务），第二父 `6f4c341`（UI）。 |
| 两条原功能分支是否保持原状？ | **保持原状**。业务 `0b90ba8`、UI `6f4c341`，工作树无新增已跟踪改动。 |
| Gogs 远端是否保持原状？ | **保持原状**。三条分支 SHA 与开工前一致，本阶段未推送任何内容。 |
| 是否具备进入阶段四的条件？ | **具备**。整合分支已建立且干净，源码一致性、历史保留、静态检查均通过。阶段四可在此基础上做迁移验证、全量测试与 Chrome 综合验收。 |

### 本阶段未做的事

未推送任何分支；未更新业务/UI 分支 HEAD；未修改 `master`；未修改正式数据库；未改动业务与 UI 工作树；未批量暂存未跟踪文件；未删除历史证据、stash 或旧工作树；未处理五处金额解析兼容性差异；未移除 `allow_downgrade` 兼容参数；未启动 3B-2A 与 UI-06；未宣布第四次整合验收通过。

### 待阶段四处理的事项

1. 阶段一、二、三报告统一归档到整合分支（本阶段未改动业务与 UI 工作树）。
2. 展示层 5 处比服务端更严格的金额口径差异，按约定不在本阶段修复。
3. `allow_downgrade=True` 兼容参数按计划在 3B-2A 前清理。
4. 残留临时工作树 `v030-baseline-3b1c` 与主仓库 `stash@{0}` 仍待人工决定。
5. 第四次整合专项工单尚未建立，可在阶段四按需创建。

**阶段三完成，已停止。不进入阶段四。**
