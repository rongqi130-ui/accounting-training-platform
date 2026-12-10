# 3B-2B-D1 实施契约补充说明（I1）

- 日期：2026-12-10
- 适用：3B-2B-I1 全账套共用读取层及全科目直接核算
- 性质：对已审核定稿 `3B-2B-D1-final-design.md`（SHA256 `d9627add4e433311c7bf813e7e9f0047c25340962cb4dbf4e44c637960016582`）的实施期裁决补充。本文件不覆盖定稿与修订记录原文；定稿中与本文件不一致的描述以本文件为准。

## F01-A 阶段 A 顺序

阶段 A（`load_book_context`）固定顺序：

```
授权 → 加载快照 → 企业及期间校验 → 科目容器类型校验 → 科目数量检查 → 科目树校验 → 深度检查 → 期初校验
```

- 修复定稿 §3.1 伪代码提前引用 `period_end` 的问题：科目数量/深度容量错误的 `params.end` 使用 `ledger_period` 返回的账套期间结束日（先解析期间，再做容量检查）。
- 非法科目容器类型（`snapshot.accounts` 不是列表）必须返回既有结构化异常 `_damaged("科目表不是列表。")`（code `ledger_snapshot_damaged`），与 `ledger_chart` 首项校验同码同消息。
- 禁止直接对未经类型校验的 `snapshot.accounts` 执行 `len`：容器类型检查先于科目数量检查。
- 原明细账路径（不传 `account_cap`/`depth_cap`）的行为及错误优先级保持不变：容器检查与 `ledger_chart` 首项校验同位同码，其余顺序与现源码 L337–346 逐步一致。

## F01-B 提前容量异常

- `accounts`、`depth` 容量异常发生在用户日期参数解析（`ledger_range`）之前。
- 其 `params.end` 使用账套期间结束日的 ISO 字符串。
- `lines`、`vouchers` 及后续 `response` 容量错误继续使用解析后的查询结束日（现行为不变）。

## F01-C 明细账告警

保持原 `read_account_ledger`（L580–592）完整执行顺序：

```
读取（read_ledger_source） → 计算（_calculate_account_ledger） → 告警（ledger_warnings） → 完整响应容量检查（check_response_size）
```

父级告警内容、错误行为、序列化口径全部保持原样。**定稿 §13.1 末段「金额序列化 → 响应容量 → 父级告警（不拒绝）」的顺序描述有误**：实际代码中告警计算在响应容量检查之前完成；告警本身不产生拒绝。以本文件为准，不修改定稿原文。

## F01-D 深度与复杂度

- 现有 `ledger_chart` 的父链校验（L122–129，逐节点回溯）在深度容量判断之前执行（阶段 A 顺序：科目树校验 → 深度检查）。
- **不得宣称所有超深科目均在父链遍历前拒绝**：超深但结构合法的科目树会先完成 O(A·D) 父链校验，再被深度容量检查拒绝。
- 深度计算采用迭代记忆化实现（O(A)），不依赖 Python 递归。
- 实际最大深度与真实测试耗时记录于开发报告；若发现性能问题，先提交优化建议，不擅自改变已发布校验器（`ledger_chart`）的行为。

## F01-E 内部数据类型

- `BookContext` 采用 frozen dataclass 仅限制字段重新赋值；内部 dict、模型对象仍可能可变，**不宣称获得数据库强制不可变快照**。
- 核算函数（`_calculate_direct_accounts`、`_verify_direct_closure`）保持只读：不修改输入 `context`/`vouchers`，测试以输入快照比对与 SQL 计数验证。
- 阶段 B 全账套路径（`entries_account=None`）的 entries 计数明确为**不适用**：`counts` 中省略 `entries` 键，不伪造为实际统计结果。
- 既有明细账 `counts` 结构（rows/vouchers/lines/entries）与语义保持不变。

## F01-F 设计文档文字修正

修订记录 `3B-2B-D1-revision-log.md` R01 验证结果中「SQL 目标固化为学生路径 4 条业务 SELECT」为文字错误，应为「**授权教师成功查询路径** 4 条业务 SELECT」。按任务要求通过本实施补充文档记录，不覆盖原始修订记录。

## 附：开工核查记录的文档差异

定稿及 D1 原文称 `dynamic_ledgers.py` 为 613 行；实际固定版本（Blob `1962e82`）为 662 行。全部行号引用（L28–36 常量、L43 error、L52 load_book、…、L654 _line_cents）经逐一核对与定稿一致，以实际源码为准。
