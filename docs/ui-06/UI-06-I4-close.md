# UI-06-I4 关闭记录

2026-12-13，人工确认 UI-06-I4-A 独立验收通过，批准正式关闭 I4。验收分支为 `feature/v0.3.0-ui`，固定提交为 `822b01b89fa898c47997ed8b1bbaf638d1cb3a1d`。本记录引用原验收结果。

## 验收证据索引

| 证据 | 记录 |
| --- | --- |
| [独立验收报告](../../../UI-06-evidence/I4-A/UI-06-I4-A-acceptance-report.md) | 通过，适用范围、Git 基线及首次失败记录。 |
| [场景测试结果](../../../UI-06-evidence/I4-A/UI-06-I4-A-scenarios.md) | A01–A05 在 Windows Chrome 158.0.8127.108 中通过，附浏览器回执、SQLite 回读及截图链接。 |
| [全量日志](../../../UI-06-evidence/I4-A/logs/django-full.log) · [定向日志](../../../UI-06-evidence/I4-A/logs/django-target.log) | Django 全量 **811/811**、I4 定向 **157/157**，系统检查、迁移一致性检查和 4 个 JavaScript 文件语法检查通过。 |
| [SHA-256 清单](../../../UI-06-evidence/I4-A/SHA256SUMS.txt) | 收尾复算 **41/41** 项，与验收清单一致。 |

## 非阻塞限制

- PDF 的“附件已加载”提示可早于 Chrome 原生页面实际绘制，纳入 I7 交互收尾。
- 其他浏览器的 PDF 兼容性留待后续检查。
- Windows 原生输入法候选窗口沿用既有非阻塞限制。

## I5 待开发交接

- **范围。** 交付 P06 动态明细账 HTML 入口、授权只读查询与结果展示。支持末级科目、起止日期、加载与重试、本地分页及凭证深链。分别展示账套原期初、查询期初、分录与发生额、借贷方向、期末、警告；分页沿用同一回执的合计。P07 总账与 P08 试算平衡表列入 I6，共享近限提示列入 I7。[分期计划](../../../UI-06-design/engineering/UI-06-implementation-plan.md)
- **已有后端。** `GET /ledgers/books/{book_id}/account/` 已支持 `account_code`、`start_date` 与 `end_date`，日期空值各自采用账套边界，范围含两端。授权账套返回实际范围、原期初、查询期初、仅由正式凭证产生的完整明细、合计、期末和警告。明细行带凭证 ID 与修订号。容量超限以 422 返回安全错误及可用参数，未知或无权账套返回 404。[HTTP 路由](../../teaching/ledger_urls.py) · [授权与错误](../../teaching/ledger_views.py) · [明细账服务](../../teaching/dynamic_ledgers.py)
- **依赖。** I1 提供授权账套入口和概览，I2 提供凭证 context 和现有 P03 详情路由 `/accounting/books/{book_id}/vouchers/{voucher_id}/edit/`。从授权 context 的 `postable` 科目选择，凭证链接沿用当前详情路由，并提示账簿行所对应的修订。I5 日期和请求状态组件供 I6 后续复用。[现有展示路由](../../teaching/accounting_ui_urls.py) · [接口映射](../../../UI-06-design/engineering/UI-06-final-interface-map.md)
- **待裁决。** 开工时确认本地分页默认页大小，以及账簿行修订与当前凭证详情不一致时的提示呈现。现有深链进入当前凭证详情；如需跳转历史修订、服务端账簿分页或统一精确实时容量摘要，须另行裁决接口范围。G-10 其他维度的近限阈值留 I7 裁决，P06 的 `totals.entry_count` 表示所选科目在查询区间的明细行数。[接口映射与 G-10 口径](../../../UI-06-design/engineering/UI-06-final-interface-map.md#g-10-发布口径)
- **验收重点。** A21、A24–A28 验证默认与缩窄日期、非法父级及日期、无发生额但有余额、跨页合计与凭证深链。验证 404、断网和实际 422 后清除旧明细、合计、统计及警告，保留筛选并可重试，逆序响应以最新查询为准。422 按实际维度提示，截断计数标为“至少”，参数缺省时给通用提示。复核窄视口、键盘操作、本地资源和既有教师入口。[验收矩阵](../../../UI-06-design/engineering/UI-06-acceptance-matrix.md)

I5 等待人工批准启动。
