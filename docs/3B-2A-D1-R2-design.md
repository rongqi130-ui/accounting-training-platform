# 3B-2A-D1-R2 实施版设计（I1 审核修正）

- 版本：D1-R2
- 日期：2026-12-09
- 业务分支：`feature/v0.3.0-resource-center`
- 开发基线 HEAD：`12968fa2561b06fd5f8cf5b9d4a0e5487b0a7093`（树 `79224096cf7590fca13a422d4d477f7feab65098`）
- 依据：D1-R1 定稿（`3B-2A-D1-final-design.md`，SHA256 `81bf27b592516dc4c336c12bdc30767aad142c3e466dcedab1c64cc76d0397ad`）与 F01 审核意见 A–G
- 关系：本文只记录对 D1-R1 的修订与实施口径；未修订条款继续适用 D1-R1。本文不覆盖、不改写 R1 原文。

## 一、修订清单

| 编号 | 审核项 | 修订要点 | 影响章节（R1） |
| --- | --- | --- | --- |
| R2-1 | A 错误码 | 错误码与结构化参数放在字段内部 `ValidationError` 上；dict 外层不保留 `code` | §9.2 |
| R2-2 | B SQL 计数 | 核实调用链，只调用 `ready_books` 一次；按真实执行记录失败路径条数 | §8.1、§8.2 |
| R2-3 | C 有界读取 | 第四条查询改为 `LIMIT MAX_LEDGER_LINES + 1` 哨兵；截断即整次拒绝 | §2.4、§9.5 |
| R2-4 | D 父级闭合 | 闭合以根节点集合表达；禁止父级汇总与后代汇总重复累计 | §7.3 |
| R2-5 | E 异常范围 | 增加期初全账套平衡、重复科目、早于期间、单凭证 30 行、差额方向 | §9.3、§9.4 |
| R2-6 | F 金额上界 | 修正为 19 位整数分；分期初行数不可证时保留可触发溢出错误 | §4.2 |
| R2-7 | G 日期与一致性 | 明确 `defaulted` 语义、拒绝 `datetime`、授权时点与不可修改路径 | §3.2、§5、§8.3 |

## 二、错误码与结构化参数（R2-1）

Django 5.2 的 `ValidationError` 在 `message` 为 dict 时，构造器把每个字段的消息转成独立 `ValidationError`，**外层实例不再设置 `code` 与 `params`**。实测：

```text
ValidationError({"book": "消息"}, code="c1")
  -> AttributeError: 'ValidationError' object has no attribute 'code'
```

因此统一构造方式为：

```python
def error(field, message, code, params=None):
    return ValidationError({field: ValidationError(message, code=code, params=params)})
```

- 读取方式：`exc.error_dict[field][0].code`、`exc.error_dict[field][0].params`。
- 禁止从中文消息文本反解析结构化信息。
- 容量错误必须带 `params`：`scope`（`vouchers`/`lines`/`entries`）、`limit`、`actual`、`end`，并带 `truncated` 标识 `actual` 是否为观测下限。
- 消息文本可含 `%(name)s` 占位，`params` 同时供结构化读取；渲染由 Django 完成。

字段归属固定：`start_date`、`end_date`、`account_code`、`book`。

## 三、查询账本与实际调用链（R2-2）

实际调用关系（源码核对）：

```text
ready_books(actor, book_id)
  -> owned_books(actor)
       -> require_teacher(actor)
            -> is_teacher(actor) -> user.groups.filter(...).exists()     [1 条]
  -> .filter(pk=..., status='ready').first()                             [1 条]
```

`ready_books` 内部已经完成教师校验，因此明细账**只调用 `ready_books`**，不再单独调用 `require_teacher`/`is_teacher`，避免重复教师组查询。非教师的拒绝消息仍由 `require_teacher` 给出（“仅教师可以初始化及访问自有案例账套。”），账套不可见仍由 `first()` 为空给出（“无法访问该动态账套。”）。

成功路径业务 SELECT 恒为 4 条：

| 序 | 语句 | 触发点 |
| --- | --- | --- |
| 1 | 教师组 `EXISTS` | `is_teacher` |
| 2 | 账套（含资源归属联表） | `ready_books(...).first()` |
| 3 | 快照单行 | `book.content_snapshot` |
| 4 | 凭证 `LEFT OUTER JOIN` 分录（有界） | 第四条查询 |

失败路径按真实执行记录（± 由 `CaptureQueriesContext` 断言）：

| 路径 | 业务 SELECT |
| --- | --- |
| 匿名（`is_authenticated` 为假，短路） | 0 |
| 已认证但停用（`is_active` 为假，短路） | 0 |
| 已认证非教师 | 1 |
| 教师 + 账套不存在/非本人/非法 UUID/非 ready | 2 |
| 本人账套缺快照 | 3 |
| 快照损坏、日期错误、科目错误 | 3 |
| 容量超限、凭证损坏、成功 | 4 |

不为了凑条数添加无意义 SQL。匿名与停用账号的提前返回属于允许行为。

## 四、有界读取（R2-3）

第四条查询在 SQL 层限制返回行数，不再“先无界加载再检查”：

```python
rows = list(
    book.vouchers
        .filter(status=READY, date__lte=end)
        .order_by("date", "id", "lines__position")
        .values(*HEADER_FIELDS, line_id=F("lines__id"), position=F("lines__position"),
                account_code=F("lines__account_code"), debit=F("lines__debit"), credit=F("lines__credit"))
        [: MAX_LEDGER_LINES + 1]
)
```

- 取 `MAX_LEDGER_LINES + 1` 行作为哨兵：返回行数大于 `MAX_LEDGER_LINES` 即判定超限，整次抛 `ledger_capacity_exceeded`（`scope=lines`、`truncated=true`、`actual` 为观测下限）。
- 只有“完整读取”的数据才进入后续处理：一旦发生截断必定命中哨兵并拒绝，因此不存在“用被截断的最后一张凭证计算”的路径。
- `LEFT OUTER JOIN` 使零分录凭证保留 1 行占位，因此行数上界同时约束凭证数；零分录凭证不会被误当作不存在。
- 三个维度依次检查：行数（含哨兵）→ 去重凭证数 → 目标科目范围内明细行数。任一超限立即拒绝。
- 分录行数按真实分录（`line_id` 非空）统计，占位行只进入行数上界。
- 若未来需要突破“4 条语句 + 有界读取”的组合，必须先报告替代方案并等待审核，不得私自改为两段式查询。

上限关系：写入端每凭证最多 `MAX_ENTRY_ROWS = 30` 行（`teaching/case_design.py:54`），2000 张满行凭证为 60 000 行，因此行数上限（20 000）先于凭证数上限（2 000）生效；该事实写入测试断言。

## 五、父级闭合规则修正（R2-4）

D1-R1 §7.3 的等式只在“无凭证”情形成立，且未覆盖多根科目树。修正为：

- 根节点集合 `R = {科目 | 无 parent_code}`，允许多个根。
- `aggregate(node) = 该节点直接期初 + Σ aggregate(直接子节点) + 该节点自身分录净额`。
- 闭合条件：

```text
Σ aggregate(r) for r in R == Σ(全部节点直接期初) + Σ(全部凭证分录净额)
Σ(全部节点直接期初_借) == Σ(全部节点直接期初_贷)
```

- 末级余额合计 + 全部父级直接期初余额恰好等于全体节点直接期初合计（无凭证时即为全账套期初合计），这是 R1 等式的适用特例，不得推广为一般等式。
- 禁止把“父级汇总值”再加到其后代汇总或末级余额上：每个期初行只被其所属节点消费一次。
- 3B-2A-I1 只保留父级直接期初原值（不分配、不删除），不实现汇总；3B-2B 按上式实现并用根节点集合核对闭合。

## 六、异常数据范围补充（R2-5）

在 R1 §9.3/§9.4 基础上补充以下必检项：

| 项 | 规则 | 错误 |
| --- | --- | --- |
| 期初全账套平衡 | 全部期初行借方合计 == 贷方合计 | `ledger_snapshot_damaged`（原因“期初余额不平衡”） |
| 期初重复科目 | 按初始化口径大小写不敏感去重，重复即损坏 | `ledger_snapshot_damaged` |
| 期初科目存在性 | 精确匹配（与裁决 3 一致） | `ledger_snapshot_damaged` |
| 期初金额精度 | 非负、≤12 位整数、≤2 位小数，分位以下不接受 | `ledger_snapshot_damaged` |
| 单行借贷 | 不得同时为正 | `ledger_snapshot_damaged` |
| 凭证日期早于期间开始 | `date < period_start` 的 ready 凭证视为损坏 | `ledger_damaged_voucher` |
| 凭证日期晚于查询结束 | 按既定范围排除，不作为拒绝理由 | — |
| 单凭证分录数 | `2 <= n <= MAX_ENTRY_ROWS(30)` | `ledger_damaged_voucher` |
| 借贷差额 | 统一 `debit - credit`，写入消息与 `params.difference` | `ledger_unbalanced_voucher` |

**SQLite 精度掩盖**：`DecimalField` 在 SQLite 读取时经 `format_number` 量化到两位小数，原始存储中若存在分位以下数值（例如 `100.001`），读回时已被量化为 `100.00`，本层无法察觉。因此：

- 内部 `to_cents` 对任何非整分输入拒绝（单测直接覆盖），但不得宣称“已发现所有原始数据库异常”。
- 报告只列“本层可检测的损坏类型”，不宣称全账套健康检查。

## 七、金额上界修正（R2-6）

| 项 | 数值 | 位数 |
| --- | --- | --- |
| 单条分录上限 | `999 999 999 999.99` 元 = `99 999 999 999 999` 分 | 14 位整数分 |
| 分录累计（20 000 行） | `1 999 999 999 999 980 000` 分 = `19 999 999 999 999 800.00` 元 | 19 位整数分 / 17 位整数元 |
| 加单个原始期初 | `2 000 099 999 999 979 999` 分 | 19 位整数分 |
| 序列化上限 | `9 999 999 999 999 999 999` 分（`10**19 - 1`） | 19 位整数分 |

R1 曾把 `1 999 999 999 999 980 000` 描述为 17 位整数，实际是**19 位整数分**（17 位是元）。以分为单位后：

- 分录与单账户项在容量内可证小于序列化上限（约 2.0×10^18 < 1.0×10^19）。
- 父级期初告警合计、期初行数没有容量约束（初始化不限制期初行数），因此“总上界”不能无条件证明。
- 结论：`ledger_overflow` 保留为**可触发的防御性错误**，在 I2 序列化前检查 `abs(cents) <= 10**19 - 1`；禁止静默舍入、截断或转浮点。
- I1 自身只有两类算术：单行转分（≤ 10^14）与单凭证 30 行合计（≤ 3×10^15），远低于任何上界，不触发溢出。

## 八、日期参数、默认值与一致性边界（R2-7）

### 8.1 `range.defaulted`

`defaulted = 是否至少有一端使用了账套期间默认值`：

| 输入 | 解析 | `defaulted` |
| --- | --- | --- |
| 两端都未提供 / 都为空字符串 | 期间两端 | `true` |
| 仅提供 `start_date` | 结束取 `period_end` | `true` |
| 仅提供 `end_date` | 开始取 `period_start` | `true` |
| 显式提供两端（即使与期间边界相同） | 原值 | `false` |

空字符串按“未提供”处理。`None` 同理。

### 8.2 类型与格式

- 接受：`datetime.date`（`type(value) is date`）、严格 `YYYY-MM-DD` 字符串。
- 拒绝：`datetime.datetime`（虽为 `date` 子类）、`int`/`float`/`bool`、`YYYY/MM/DD`、`YYYYMMDD`、带时间或时区、前后空格、其他非 ISO 文本。
- 拒绝一律 `date_invalid`，字段为对应参数名。

### 8.3 授权时点与不可变路径

源码核查结论：

- `AccountingBook` 无删除路径（全仓无 `AccountingBook...delete()`），`CaseContent.book` 为 `PROTECT`，账套行不可被级联删除。
- `created_by` 无更新路径；`AccountingBook.Status` 只有 `ready`，创建后无状态迁移服务。
- `CaseResource.creator` 无更新路径，`owned_books` 只按 `created_by` 与 `resource__creator` 过滤，资源归档不影响账套归属。
- 教师组成员关系可由管理后台变更，属于外部运维；本设计在语句 2 完成授权后不再复核，授权时点即为查询开始。

因此：授权结果在单次查询内稳定；不依赖 `transaction.atomic` 声称跨库一致快照。语句 3 与语句 4 之间没有应用层写快照路径（快照仅初始化写入一次），SQLite 下两条语句各自一致；跨语句全局快照与外部直接改库均不在承诺内。

## 九、I1 实现范围

| 项 | 内容 |
| --- | --- |
| 新增模块 | `teaching/dynamic_ledgers.py` |
| 公开入口 | `read_ledger_source(...)`，明确标注“I1 内部读取，不含余额，不得作为正式账簿接口” |
| 内部函数 | 账套加载、快照加载、科目表校验、期初校验、期间解析、日期范围、科目定位、有界凭证读取、容量检查、分组与完整性校验 |
| 不实现 | 逐笔余额、合计、期末、方向、`warnings` 响应、响应序列化、HTTP 接口 |

返回结构（全内部，金额为整数分）：

```text
book:   {id, period: {start, end}}
account:{code, name, kind, normal_side, postable=true}
range:  {start, end, defaulted}
opening:{debit_cents, credit_cents}                 # 目标末级科目的原始期初
parent_openings: [{code, debit_cents, credit_cents}] # 父级直接期初原值，不分配
vouchers: [{id, number, date, revision, created_at, memo, business_id,
            lines: [{id, position, account_code, debit_cents, credit_cents}]}]
counts: {vouchers, lines, entries}
```

不含任何 balance/totals/closing 字段，避免被误当作完整账簿。

## 十、I2 数据契约

- I2 在 `read_ledger_source` 之上计算，不重新查询数据库。
- `entries` 只取 `account_code == 目标科目` 且 `start <= date <= end` 的行；余额起点 = `opening` + `date < start` 的净额。
- 所有金额以整数分传递；序列化统一走“符号 + divmod(100)”，`0` 输出 `0.00`、方向 `balanced`。
- I2 必须在返回前检查 `abs(cents) <= 10**19 - 1`，超限抛 `ledger_overflow`。

## 十一、验证要求

- 四类修复各有可执行证据：错误码 `exc.error_dict[field][0].code`、SQL 条数、哨兵截断、根节点闭合等式（3B-2B 前仅记录）。
- 容量测试使用真实数据库与真实行数，同时用下调常量验证边界；不得只用 mock 宣称规模通过。
- 并发测试使用独立连接与真实线程，记录时序并区分锁等待与数据缺陷。
- 全量回归以 204 项为基线，不得删除或弱化既有安全测试。
