# UI-06-I5 关闭记录

2026-12-13，人工确认 UI-06-I5-A 独立验收通过，批准正式关闭 I5。验收分支为 `feature/v0.3.0-ui`，固定提交为 `c0082dd475f69f8d26c5bc776fd1368340c79c20`。

## 验收证据索引

| 证据 | 已验收结果 |
| --- | --- |
| [独立验收报告](../../../UI-06-evidence/I5-A/UI-06-I5-A-acceptance-report.md) · [场景及截图索引](../../../UI-06-evidence/I5-A/UI-06-I5-A-scenarios.md) | A01–A06 全部通过。 |
| [独立会计核算记录](../../../UI-06-evidence/I5-A/accounting-results.json) · [独立浏览器结果](../../../UI-06-evidence/I5-A/independent-results.json) | 8 组查询、29 条明细的独立会计预期与 HTTP 回执及页面逐项一致；101 条记录在 20／50／100 条分页下完整、有序，全范围合计一致。 |
| [Django 全量日志](../../../UI-06-evidence/I5-A/logs/django-full.log) · [I5 定向日志](../../../UI-06-evidence/I5-A/logs/django-target.log) | 全量 **813/813**、定向 **338/338**，系统检查、迁移一致性和 5 个相关 JavaScript 文件语法检查通过。 |
| [SHA-256 清单](../../../UI-06-evidence/I5-A/SHA256SUMS.txt) | 收尾复算 **29/29** 项一致。 |

## I6 待开发交接

- **P07 动态总账。** 新增授权 HTML 展示入口，复用 `GET /ledgers/books/{book_id}/general/`。按 `parent_code` 和 `depth` 显示多级科目、树折展和两种核算口径。行级直算 `direct` 含该科目自身值；含下级汇总 `aggregate` 由后端汇总父级自身值和各级下属。原期初、查询期初、期间发生额、期末、`closure`、`counts` 及警告按回执展示。折展只改变可见行，合计沿用服务端口径。[接口映射](../../../UI-06-design/engineering/UI-06-final-interface-map.md) · [账簿服务](../../teaching/dynamic_ledgers.py#L1350)
- **总账与明细账关联。** 两者从授权账套快照和当前正式凭证取数。仅 `postable` 末级科目提供链接，沿用 I5 的 `/accounting/books/{book_id}/ledgers/account/`，传递 `account_code` 和总账回执的实际 `range.start/end`。同一账套、范围和数据时点下，末级直算的原期初、查询期初、期间发生额及期末对应 P06；父级自有期初保留在总账，末级明细不会分摊。独立请求可能观察到不同修订，跨页比对须使用同一数据时点。[展示路由](../../teaching/accounting_ui_urls.py) · [账簿契约](../3B-2W-W-R/final-contract.md)
- **P08 试算平衡。** 新增授权 HTML 展示入口，复用 `GET /ledgers/books/{book_id}/trial-balance/`。服务与总账共用授权的账套直算数据和整数分运算，直接从账套期初及正式凭证分录生成六列金额。期初采用查询期初，期初、期末按实际净额方向拆分借贷，本期按双边发生额。非零父级直算行计入；六列全零行省略。展示同一回执的六列合计、三组 `balanced/difference`（差额为借减贷）及科目省略数。全零成功仍有零合计和省略数，失败时清除旧合计。[HTTP 路由](../../teaching/ledger_urls.py) · [试算计算及回执](../../teaching/dynamic_ledgers.py#L1450)
- **依赖与测试。** P07/P08 复用 I1 授权工作区、公共 GET 请求处理和 I5 日期规则及读失败恢复；日期范围按接口回执显示。已有 `test_dynamic_general.py` 覆盖独立预期、层级聚合、父级期初、跨账簿核对、全零省略与差额；`test_dynamic_ledgers.py`、`test_ledger_api.py`、`test_ledger_views.py` 覆盖明细、授权、日期、容量与凭证生命周期。I6 待补 A22–A24、A25–A28 展示及浏览器测试，重点为三级以上科目折展及切换口径、同范围末级深链、六列及三组平衡显示、真实读失败清旧和乱序回包。三组非零差额用受控回执验证展示，既有服务端闭合校验照常执行。[现有总账与试算单测](../../teaching/test_dynamic_general.py) · [HTTP 用例](../../teaching/test_ledger_views.py) · [分期计划](../../../UI-06-design/engineering/UI-06-implementation-plan.md) · [验收矩阵](../../../UI-06-design/engineering/UI-06-acceptance-matrix.md)
- **待人工裁决。** P07 原型以含下级汇总为首屏口径，开工时确认是否沿用，以及父级默认展开展示和从 P06 返回是否恢复口径及树折展状态。现有契约可支撑 I6 核心功能，无须变更会计口径。跨页共享近限提醒和其他维度阈值留 I7；I6 交付真实 422 恢复。[P07 原型](../../../UI-06-design/engineering/prototypes/p07.html) · [容量口径](../../../UI-06-design/engineering/UI-06-final-interface-map.md#g-10-发布口径)

## 遗留限制

- P06 深链展示当前凭证修订，历史修订查阅与服务端分页留待另行裁决。布局验收基于 Windows Chrome 的三档视口。
- PDF 加载提示与原生页面绘制的衔接留 I7；其他浏览器 PDF 兼容性和 Windows 原生输入法候选窗口沿用 I4 记录。[I4 非阻塞限制](UI-06-I4-close.md#非阻塞限制)

I6 等待人工批准启动。
