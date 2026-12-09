# V0.3.0 第四次双线整合 · 阶段五 F00：历史 stash 对象保护

- 日期：2026-12-09
- 所在仓库：`E:/software/kuaiji/v030-resource-center`（与业务线、UI 线、整合工作树共享同一对象库）
- 授权范围：仅建立本地保护引用；未执行 `stash apply/pop/drop`、`gc`、`prune`、`reflog expire`，未把任何历史修改恢复到工作树，未推送。

---

## 一、只读检查结果

### 1. 对象存在性

| 对象 | `git cat-file -t` | 存在 |
| --- | --- | --- |
| `cf7a4a00` | commit | 是 |
| `147d3774` | commit | 是 |
| `2e6ee6f0` | commit | 是 |

### 2. 完整 SHA、提交信息与父提交关系

| 对象 | 完整 SHA | 主题 | 父提交 |
| --- | --- | --- | --- |
| 原始 stash | `cf7a4a0010d02b22e47d2adf11ab2fb760046ac8` | `On master: Preserve original daily UI before V0.2.1 fast-forward` | `f1cff9e430bb1e1d9177ef37818328c759ce5055`（基线提交）、`147d37746904098f4d0f72c19dfa28c992cd7f7c`（索引）、`2e6ee6f0671f4e983310b78eb56f9ea1d0a7b265`（未跟踪） |
| 索引快照 | `147d37746904098f4d0f72c19dfa28c992cd7f7c` | `index on master: f1cff9e docs: prepare v0.1 classroom pilot` | `f1cff9e430bb1e1d9177ef37818328c759ce5055` |
| 未跟踪快照 | `2e6ee6f0671f4e983310b78eb56f9ea1d0a7b265` | `untracked files on master: f1cff9e docs: prepare v0.1 classroom pilot` | 无父（孤儿提交，stash 的第三个父） |

三者作者与时间一致（容祁，`Sun Dec 6 12:32:58 2026 +0800`），主题与父提交结构完全符合 Git stash 的三父约定。

### 3. `cf7a4a00` 是否确为原始 stash 提交

是。判定依据：

- 提交主题为 Git stash 的固定格式 `On master: <消息>`。
- 父提交恰好三个，第二父为 `index on master:` 快照、第三父为 `untracked files on master:` 快照，这是 `git stash create/store` 的标准结构。
- 相对第一父 `f1cff9e` 的改动为 **10 个模板文件、+165/−114**，全部是 V0.2.1 之前的原始 UI 模板：
  `basic_accounting/templates/basic_accounting/edit.html`、`submission.html`、`finance_roles/templates/finance_roles/workbench.html`、`teaching/templates/registration/login.html`、`teaching/base.html`、`classroom.html`、`create_classroom.html`、`dashboard.html`、`task.html`、`task_table.html`。
- 第三父树内仅 1 个未跟踪文件 `teaching/templates/teaching/styles.css`。

与阶段四记录的「V0.2.1 时期 stash」描述一致。

### 4. 另外两个对象是否为父提交或其他可达对象

二者正是 `cf7a4a00` 的第 2、第 3 父提交，因此**通过保护 `cf7a4a00` 即可保持三者全部可达**，无需为它们单独建引用。

### 5. 既有保护引用

`git for-each-ref` 在操作前不存在任何 `backup` / `stash` / `protect` 相关引用。

### 6. `refs/stash` 状态

- `git show-ref | grep stash` → 无。
- `.git/logs/refs/stash` → 文件不存在。

即 stash 引用与其 reflog 均已消失，仅对象库中三个 commit 仍存（此前为不可达对象）。按任务书要求，本轮不推测消失原因。

---

## 二、建立的本地保护引用

```
git branch backup/v021-original-ui-stash cf7a4a0010d02b22e47d2adf11ab2fb760046ac8
```

| 项 | 值 |
| --- | --- |
| 引用 | `refs/heads/backup/v021-original-ui-stash` |
| 指向 | `cf7a4a0010d02b22e47d2adf11ab2fb760046ac8`（完整原始 stash 提交） |
| 类型 | commit（本地分支，未推送） |
| 覆盖对象 | 三个对象全部由该引用保持可达，未额外建立其它引用 |

## 三、验证结果

| 验证 | 命令 | 结果 |
| --- | --- | --- |
| 引用已建立 | `git for-each-ref refs/heads/backup` | `refs/heads/backup/v021-original-ui-stash cf7a4a00… commit` |
| `cf7a4a00` 可达 | `git rev-list backup/v021-original-ui-stash` | 命中 1 次 |
| `147d3774` 可达 | 同上 | 命中 1 次 |
| `2e6ee6f0` 可达 | 同上 | 命中 1 次 |
| 不可达对象检查 | `git fsck --unreachable` | 三个对象均**不再**出现在不可达列表中 |
| 其它分支未受影响 | `git for-each-ref refs/heads` | `master` 仍 `e4d12c8`、业务线仍 `0b90ba8`、UI 线仍 `6f4c341`、三条整合分支未变；仅新增 `backup/v021-original-ui-stash` |

## 四、结论

历史 stash 资产**已得到本地保护**：一个保护分支即可覆盖三个对象，验证通过。资产完整，无异常，未发生任何恢复或清理动作。

证据：`f00-stash-inspect.log`、`f00-stash-content.log`、`f00-stash-protect.log`。
