# UI-06-I2 最终验收

2026-12-13，feature/v0.3.0-ui。人工审核接受有条件通过结论，验收基线为 `a23e068820d441d7a90c6685b57c1f4f56ea45c4`。

| 阶段 | 结论与证据 |
| --- | --- |
| I2 | `c313b897899024186649ff0643e6a7cc7148547a` 交付 P04 凭证列表与筛选、P03 统一录入台、草稿保存与撤离保护。开发自测后申请独立验收。[开发报告](../../../UI-06-evidence/I2/UI-06-I2-development-report.md) |
| I2-A | 未通过。合法未完成草稿被拒、待确认新建内容串入其他凭证、修改恢复时展示和提交不一致、Enter 误触发保存。B13 同键首写与丢回执重放符合预期。[独立验收](../../../UI-06-evidence/I2-A/UI-06-I2-acceptance-report.md) |
| I2-R1 | `e217830804709540afa832f9cde8a2ca4b6731ee` 修复草稿校验、按账号和凭证上下文恢复、还原冻结载荷及 Enter 行为。[开发报告](../../../UI-06-evidence/I2-R1/UI-06-I2-R1-development-report.md) |
| I2-R1-A | 原报四类问题复验通过。保留 opener 的新标签仍继承待确认草稿及确认入口，F02 阻塞放行。[独立验收](../../../UI-06-evidence/I2-R1-A/UI-06-I2-R1-acceptance-report.md) |
| I2-R2 | 在验收基线加入待确认记录的标签页归属与活动锁，阻止带 opener 的新标签恢复原页请求。[开发报告](../../../UI-06-evidence/I2-R2/UI-06-I2-R2-development-report.md) |
| I2-R2-A | F02 原路径及 R2-01 至 R2-12 通过。原录入页刷新保留请求，正常原生复制隔离，两笔异常退出请求恢复后按原键分别确认。离开录入台后的原生复制存在恢复入口转移，独立验收有条件通过。[独立验收](../../../UI-06-evidence/I2-R2-A/UI-06-I2-R2-acceptance-report.md) |

最终独立回归包括 Django 全量 811/811、定向 38/38、UI-05 金额 20/20，原 I2 和保护性 Chrome 回归共 94 项断言通过，系统检查、迁移一致性及 JavaScript 语法检查通过。[回归报告](../../../UI-06-evidence/I2-R2-A/UI-06-I2-R2-regression-report.md) · [原始证据清单](../../../UI-06-evidence/I2-R2-A/evidence-manifest.sha256)

人工接受依据为恢复页明确展示冻结内容、普通保存禁用、确认须由用户明确操作、同键确认受幂等保护。实测未见自动写入、记录重复或所见与实发不一致。使用说明与升级约束随本次归档发布。Windows 原生输入法候选窗口尚未完成实际验证，沿用上轮裁决，单独不构成放行阻塞。[边界实测](../../../UI-06-evidence/I2-R2-A/UI-06-I2-R2-known-limitations.md)

[已知限制](UI-06-I2-known-limitations.md) · [升级清单](UI-06-I2-upgrade-checklist.md) · [I3 放行记录](UI-06-I2-release-gate.md)
