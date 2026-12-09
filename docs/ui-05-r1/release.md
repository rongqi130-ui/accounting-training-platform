# UI-05-R1 发布记录

- 日期：2026-12-09
- 分支：`feature/v0.3.0-ui`
- 共同整合基线：`e123c4e587235af094158d6b6fee50471ed0ff10`（树 `b7145b9`，第三次双线整合）
- 最终源码基线（发布 HEAD）：`07e4d3bf25aaacd93b485c14a414054b15005fe6`（树 `e272e84`）
- 工单：[#45](https://gogs.swut.cn/202401070931/accounting-training-platform/issues/45)（关联 #26、#27）

## 1. 提交链

| 提交 | 树 | 内容 | 范围 |
| --- | --- | --- | --- |
| `a7c91a0` | `7b20b62` | UI-05 原始开发 · `style(accounting): redesign A01 voucher workspace` | 6 个展示层文件，+486/−53 |
| `ebf0cb9` | `7139fab` | UI-05 独立验收基线 · 窄屏贴底操作条实测记录 | 2 个文档 |
| `b4d4deb` | `f4b756b` | **UI-05-R1 修复** · `fix(accounting): restore Enter submit and exact amount display` | 4 个文件，+276/−55 |
| `76009e4` | `365017c` | R1 验收记录与证据 | 112 个文件，+6821 |
| `07e4d3b` | `e272e84` | 移除证据集中 2 张草稿截图 | 2 个文件 |

`b4d4deb..07e4d3b` 对 `basic_accounting/` 与 `practice/` 的差异为空，R1 修复后源码未再变动。

## 2. 验收与确认

| 环节 | 结论 | 依据 |
| --- | --- | --- |
| UI-05 独立验收 | 通过，无阻塞缺陷 | 基线 `ebf0cb9`（树 `7139fab`）；最终提交 215 项断言 + 基线 23 项断言，86 张截图；报告 `E:/software/kuaiji/audit-ui-05-ebf0cb9/UI-05-independent-acceptance.md` |
| UI-05-R1 独立复验 | 通过，无阻塞缺陷 | 对象 `b4d4deb`（树 `f4b756b`）；修复树 550 项全通过、基线树 48 项全通过、缺陷树 91 项中 35 项按预期失败（D1–D4 复现）；89 张截图；报告 `E:/software/kuaiji/audit-ui-05-r1-b4d4deb/UI-05-R1-independent-acceptance.md` |
| 用户人工视觉确认 | 已确认 UI-05-R1 截图通过 | 2026-12-09 由用户确认 |

## 3. 四项修复

| 编号 | 原问题 | 修复 |
| --- | --- | --- |
| D1 | 摘要框、金额框内按 Enter 触发「保存」而非「提交」 | 提交按钮移回 DOM 首位，视觉主次改由 CSS 表达；未加键盘监听、未模拟点击、未改 `autosave.js` 与后端视图 |
| D2 | 空白态合计显示 `0.00 / 0.00 / 0.00` 并标注已平衡 | 空白态显示不可用，不再出现 `0.00` 已平衡 |
| D3 | 金额解析用 `Number()` + `toFixed(2)`，与服务端 `DecimalField` 契约不一致 | 改为按十进制位移换算的整数分值（`BigInt`），`formatCents` 不做舍入；三位小数不再被静默截断 |
| D4 | 非法金额被静默计入合计 | 非法金额使合计与差额整体不可用，并提示「存在无效金额，合计暂不可用。」 |

另修正审计证据中两组「空白/已填」截图 SHA256 相同的问题（`76009e4` 重采，`07e4d3b` 清理草稿图）。

## 4. 最终文件基线

| 文件 | Blob |
| --- | --- |
| `basic_accounting/templates/basic_accounting/edit.html` | `a2d2e343a67a6cc247b0c8126aa72c0865ab3792` |
| `basic_accounting/templates/basic_accounting/voucher_workspace.css` | `711c2178b4c13a98e431af6b6e45c032aceb9d1d` |
| `basic_accounting/templates/basic_accounting/voucher_workspace.js` | `7fe70afc0b1a675c1bb6a1722db607ff5e9ece9b` |
| `practice/templates/practice/edit.html` | `de3fc47403e3df849c8ce949af7e18ea42b56d84` |

## 5. 证据位置

| 内容 | 位置 |
| --- | --- |
| UI-05 独立验收报告 | `E:/software/kuaiji/audit-ui-05-ebf0cb9/UI-05-independent-acceptance.md` |
| UI-05-R1 独立复验报告 | `E:/software/kuaiji/audit-ui-05-r1-b4d4deb/UI-05-R1-independent-acceptance.md` |
| R1 复验证据清单 | `E:/software/kuaiji/audit-ui-05-r1-b4d4deb/SHA256SUMS-evidence.txt`（106 条） |
| 开发方 R1 证据清单 | `docs/ui-05-r1/SHA256SUMS.txt`（99 条）；原始目录 `E:/software/kuaiji/ui05r1-evidence/` |
| R1 证据文件 | `docs/ui-05-r1/shots/`（90 张）、`docs/ui-05-r1/evidence/`（8 份 JSON）、`docs/ui-05-r1/scripts/`（11 个脚本） |
| UI-05 证据文件 | `docs/ui-05/shots/`（45 张，含改造前 14 张）、`docs/ui-05/sticky-bar-390.json` |

本记录只引用既有报告与证据，未复制、未覆盖、未重采任何原始截图。

## 6. 发布

| 项目 | 值 |
| --- | --- |
| 发布前 Gogs `feature/v0.3.0-ui` | `e123c4e587235af094158d6b6fee50471ed0ff10` |
| 推送区间 | `e123c4e..07e4d3b`（5 个提交，快进，未强制推送） |
| 发布后 Gogs `feature/v0.3.0-ui` | `07e4d3bf25aaacd93b485c14a414054b15005fe6` |

发布前远端身份经两条独立通道核对：Gogs 网页提交页与直连 `https://gogs.swut.cn/202401070931/accounting-training-platform.git` 的 `git ls-remote`，两者与本地引用一致。

## 7. 未改动项

- 未改任何 Python 代码（视图、表单、服务、模型、权限、评分引擎）、迁移、`practice/autosave.js`。
- 未改 UI-05 / UI-05-R1 已验收的核心实现。
- 未合并业务分支，未创建第四次整合提交，未修改 `master`。
- 未删除任何证据，未改动 `docs/ui-01/`、`docs/ui-02/` 与 `.workbuddy-ai/`（保持未跟踪原状）。
- 未对正式数据库执行迁移或写入。
