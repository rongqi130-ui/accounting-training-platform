# V0.3.0 第四次双线整合 · 阶段二：UI-05-R1 发布收尾报告

- 日期：2026-12-09
- 分支：`feature/v0.3.0-ui`
- 结论：**UI-05-R1 已正式发布，工单 #45 已关闭，Wiki 已同步。第四次双线整合保持为下一阶段、未启动。**

## 一、现场复核（开工前）

| 项目 | 阶段一记录 | 本阶段实测 | 结果 |
| --- | --- | --- | --- |
| UI HEAD | `07e4d3b` | `07e4d3bf25aaacd93b485c14a414054b15005fe6` | 一致 |
| 业务 HEAD | `0b90ba8` | `0b90ba8592b519250635ccc4f4c22ecbec119d4d` | 一致 |
| `master` | `e4d12c8` | `e4d12c8bce968db5e9a40a20929aae2654ae84b6` | 一致 |
| UI 已跟踪改动 | 无 | 无 | 一致 |
| UI 未跟踪项 | 3 个 | `.workbuddy-ai/`、`docs/ui-01/`、`docs/ui-02/` | 一致 |
| 业务未跟踪项 | 2 个 | `.handoff-backup-3B-1A-R1/`、`.workbuddy-ai/` | 一致 |

UI 待推送提交仍为 5 个：`a7c91a0`、`ebf0cb9`、`b4d4deb`、`76009e4`、`07e4d3b`。

四个核心文件 Blob 与阶段一记录相同：

| 文件 | Blob |
| --- | --- |
| `basic_accounting/templates/basic_accounting/edit.html` | `a2d2e34` |
| `basic_accounting/templates/basic_accounting/voucher_workspace.css` | `711c217` |
| `basic_accounting/templates/basic_accounting/voucher_workspace.js` | `7fe70af` |
| `practice/templates/practice/edit.html` | `de3fc47` |

阶段一之后无新增修改，现场未变化，可继续。

## 二、Gogs 远端独立核实

### 2.1 三类引用的区分

| 类型 | 读取方式 | 说明 |
| --- | --- | --- |
| 本地仓库引用 | `git rev-parse HEAD`（在 `v030-ui`） | 本工作树真实提交，不受远端影响 |
| 本地 origin 引用 | `git rev-parse origin/feature/v0.3.0-ui` | 远程跟踪缓存，可能滞后，**不能代表 Gogs** |
| Gogs 真实远端 | ① 直连 Gogs Git 地址 `git ls-remote`；② Gogs 网页提交页 | 两条通道互不依赖 |

`origin` 配置指向本地主仓库 `E:\software\kuaiji\accounting-training-platform`，这是本地中转，不是 Gogs。因此本阶段不以 `origin` 读数作为远端依据。

### 2.2 通道一：直连 Gogs Git 地址

```
GIT_TERMINAL_PROMPT=0 GCM_INTERACTIVE=never \
  git ls-remote https://gogs.swut.cn/202401070931/accounting-training-platform.git \
  refs/heads/feature/v0.3.0-ui refs/heads/feature/v0.3.0-resource-center refs/heads/master
```

发布前读数：

| 分支 | SHA |
| --- | --- |
| `feature/v0.3.0-ui` | `e123c4e587235af094158d6b6fee50471ed0ff10` |
| `feature/v0.3.0-resource-center` | `0b90ba8592b519250635ccc4f4c22ecbec119d4d` |
| `master` | `e4d12c8bce968db5e9a40a20929aae2654ae84b6` |

与任务书给定的三个基准 SHA **完全一致**。

### 2.3 通道二：Gogs 网页提交页

读取 `/202401070931/accounting-training-platform/commits/<branch>` 首条提交：

| 分支 | HTTP | 首条提交 |
| --- | --- | --- |
| `feature/v0.3.0-ui` | 200 | `e123c4e587235af094158d6b6fee50471ed0ff10` |
| `feature/v0.3.0-resource-center` | 200 | `0b90ba8592b519250635ccc4f4c22ecbec119d4d` |
| `master` | 200 | `e4d12c8bce968db5e9a40a20929aae2654ae84b6` |

两条通道读数一致，远端身份确认成立。**未修改任何 remote 配置**，未使用凭据以外的任何写入操作。

### 2.4 快进条件

`git merge-base --is-ancestor e123c4e HEAD` 成立，本地 `07e4d3b` 是 `e123c4e` 的线性后继，可纯快进。

## 三、文档收尾

### 3.1 `docs/ui-05/acceptance.md`

第 8 行原为「交付状态：待独立验收与人工视觉确认」，已更正为已验收、已确认、已发布，并补充四项指向：UI-05 独立验收（基线 `ebf0cb9`、报告路径）、UI-05-R1 修复（`b4d4deb`、复验报告路径）、用户人工视觉确认结论、最终源码基线与发布记录位置。

差异为 1 行替换 + 5 行新增，未改动正文任何历史记录。

### 3.2 `docs/ui-05-r1/release.md`（新增）

记录内容：提交链（含各提交树）、验收与复验结论及断言数、四项修复（D1–D4）、四个文件 Blob、证据位置清单、推送区间、未改动项声明。

未伪造独立审计报告，未复制或覆盖任何原始截图。

## 四、提交

| 项目 | 值 |
| --- | --- |
| 提交 | `6f4c341b1e61a0c81f62923f653bd3422e84534e` |
| 树 | `d2390c31e24dc3f61be81e1a335642a3e7676bd9` |
| 提交说明 | `docs(ui-05): record R1 visual confirmation and release` |
| 改动 | 2 个文件，+83/−1 |

暂存方式：逐文件 `git add docs/ui-05/acceptance.md docs/ui-05-r1/release.md`，未使用 `git add -A`，未批量添加 `docs/`。提交前检查 staged diff 只有这两个文件。

`docs/ui-01/`、`docs/ui-02/`、`.workbuddy-ai/` 保持未跟踪原状（提交后 `git status` 仍为这 3 项）。

## 五、发布

| 项目 | 值 |
| --- | --- |
| 发布前 Gogs `feature/v0.3.0-ui` | `e123c4e587235af094158d6b6fee50471ed0ff10` |
| 推送区间 | `e123c4e..6f4c341`（6 个提交） |
| 推送方式 | 普通快进，未强制 |
| 推送路径 | UI 工作树 → 本地主仓库 → Gogs |
| 发布后 Gogs `feature/v0.3.0-ui` | `6f4c341b1e61a0c81f62923f653bd3422e84534e` |

推送前再次直连读取 Gogs，确认仍为 `e123c4e` 后才执行。两次推送输出均为 `e123c4e..6f4c341`，无 `+` 强制标记。

回读（发布后）：直连 `git ls-remote` 与网页提交页均返回 `6f4c341b1e61a0c81f62923f653bd3422e84534e`，与本地 HEAD、本地跟踪引用、本地主仓库分支三者一致。

未推送业务分支，未修改 `master`。

## 六、工单

| 工单 | 变更前 | 变更后 | 说明 |
| --- | --- | --- | --- |
| [#45](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/45) | Open · UI、待验收 | **Closed · UI** | 追加发布评论（提交链、验收与复验、用户确认、发布 SHA、报告与证据位置），关闭工单，移除「待验收」 |
| [#20](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/20) | Closed · 业务、待验收 | **Closed · 业务** | 清理与关闭状态矛盾的「待验收」，未重新打开 |
| [#27](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/27) | Open · UI | **Open · UI** | 未改动，范围仍为 UI-01/02/03，UI-05 结论未混入 |
| [#38](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/38) | Closed · 业务 | **Closed · 业务** | 未改动 |

标签调整遵循仓库既有惯例：已发布的专项工单保留领域标签（UI 或 业务），去掉流程态「待验收」——与 #18、#19、#38 的最终标签形态一致。标签操作使用网页端 `POST /issues/<n>/label`（`action=detach`，单标签），每次操作后回读确认，未批量覆盖。

## 七、Wiki

| 项目 | 值 |
| --- | --- |
| 提交 | `cb5ab5e1d5ebc4a977cef0c121b1d3c7cdd98717` |
| 推送 | `89579bf..cb5ab5e  master -> master`（普通推送） |
| 远端回读 | `cb5ab5e1d5ebc4a977cef0c121b1d3c7cdd98717`，与本地一致 |
| 改动 | 4 个文件，+16/−4 |

逐页变更：

| 页面 | 变更 |
| --- | --- |
| `Home.md` | 新增「独立验收通过并已发布」行记录 UI-05 / UI-05-R1（含发布 SHA、断言数、用户确认）；「后续计划」行改为第四次双线整合为下一阶段，注明业务 `0b90ba8`、UI `6f4c341`、共同基线 `e123c4e` |
| `Development-Plan.md` | UI-05 行状态改为「独立验收通过，分支已发布」，补 D1–D4 与发布信息；路线图段落同步，第四次整合标为下一阶段、待启动 |
| `Release-History.md` | 新增 `V0.3.0 · UI-05` 与 `V0.3.0 · UI-05-R1` 两行；「V0.3.0 后续」行改为第四次整合为下一阶段，3B-2 / 3B-3 / UI-06 未启动 |
| `Development-Log.md` | 追加「2026-12-09 · UI-05-R1 发布收尾」条目（现场复核、远端双通道核实、文档收尾、发布、工单、边界） |

回读：四页均 HTTP 200 渲染正常，均含发布 SHA `6f4c341`。

未记录第四次整合已完成；第三次整合基线仍为 `e123c4e`。

## 八、最终核查

| 项目 | 值 | 状态 |
| --- | --- | --- |
| UI 本地 HEAD | `6f4c341b1e61a0c81f62923f653bd3422e84534e` | — |
| Gogs UI 分支 | `6f4c341b1e61a0c81f62923f653bd3422e84534e` | 一致 |
| 业务本地 HEAD | `0b90ba8592b519250635ccc4f4c22ecbec119d4d` | — |
| Gogs 业务分支 | `0b90ba8592b519250635ccc4f4c22ecbec119d4d` | 一致 |
| `master` 本地 | `e4d12c8bce968db5e9a40a20929aae2654ae84b6` | — |
| Gogs `master` | `e4d12c8bce968db5e9a40a20929aae2654ae84b6` | 一致 |
| UI 工作树 | 无已跟踪改动；未跟踪 `.workbuddy-ai/`、`docs/ui-01/`、`docs/ui-02/` | 正常 |
| 业务工作树 | 无已跟踪改动；未跟踪 `.handoff-backup-3B-1A-R1/`、`.workbuddy-ai/`、`docs/v0.3.0-round4/`（本报告） | 正常 |
| Wiki 本地 / 远端 | `cb5ab5e` / `cb5ab5e` | 一致 |
| #45 | Closed · UI | 符合预期 |
| #20 / #27 / #38 | Closed · 业务 / Open · UI / Closed · 业务 | 符合预期 |
| UI-01 / UI-02 证据 | 14 / 18 个文件，未跟踪原状 | 完整 |

## 九、遗留与注意

1. **本报告引入了 1 个未跟踪目录**：业务工作树的 `docs/v0.3.0-round4/`（仅本文件）。按任务书指定路径落盘；该目录不覆盖任何既有文件。建议在第四次整合提交中一并纳入，或在阶段三开工前确认处理方式。
2. 阶段一报告位于 `E:/software/kuaiji/audit-round4-stage01/stage-01-baseline-audit.md`，未复制入库。
3. UI-05-R1 遗留（不阻塞）：展示层 5 处比服务端更严格；开发方 F04 证据描述已在 R1 记录中修正，原始截图未重采。
4. #27 仍只跟踪 UI-01/02/03 人工视觉，UI-05 的确认已记录在 #45 与 Wiki，未混入 #27 范围。
5. 阶段一登记的 G.6（残留临时工作树 `C:\...\Temp\v030-baseline-3b1c`）与 G.8（主仓库 `stash@{0}`）本阶段未处理，仍待人工决定。

## 十、边界确认

未合并业务分支；未创建第四次整合提交；未修改 `master`；未启动 3B-2A 或 UI-06；未修改已验收业务源码；未修改 UI-05-R1 核心实现；未删除任何证据；未删除历史工作树；未执行 `git clean`；未删除 stash；未修改正式数据库；未修改任何 remote 配置。

**UI-05-R1 发布收尾完成，按要求停止。不进入阶段三。**
