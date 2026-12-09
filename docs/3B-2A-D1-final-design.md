# 3B-2A-D1 动态明细账详细设计（定稿）

- 版本：D1-R1（定稿）
- 日期：2026-12-09
- 业务分支：`feature/v0.3.0-resource-center`
- 设计基线 HEAD：`12968fa2561b06fd5f8cf5b9d4a0e5487b0a7093`（树 `79224096cf7590fca13a422d4d477f7feab65098`）
- 第四次双线共同基线：`f5354ed228bdfef038ba521b91f09b0072c7ca2a`
- 前置草案：`E:/software/kuaiji/3B-2A-design/3B-2A-D1-design.md`（保留，未改动）
- 裁决状态：草案 §12 的 8 项已全部裁决通过
- 修订记录：`E:/software/kuaiji/3B-2A-design/3B-2A-D1-revision-log.md`
- 状态：定稿，等待最终设计审核；未实现任何产品代码

> 本报告只描述设计与验收契约，不创建 `teaching/dynamic_ledgers.py`，不修改模型、迁移、测试断言、模板或数据库。所有源码结论来自对基线 HEAD 的实际读取，来源标注为“文件:行号”。

## 本版变化（D1-R1）

1. 八项待裁决事项全部转为已裁决，逐项记录于 §12。
2. 父级直接期初的独立性、告警结构、3B-2B 闭合规则与多层测试补齐（§7、§10.5）。
3. 新增查询容量保护契约，明确阈值形态、检查位置与整次拒绝语义（§9.5）。
4. 查询一致性重写为“逐语句职责 + 分路径语句计数 + 事务边界”，并修正草案中 3/4 条语句并存的不一致（§8、§10.6）。
5. 损坏数据检查范围独立成节，明确边界为“查询相关范围”，不是全账套健康检查（§9.3、§9.4）。
6. 金额精度改为输入、存储、内部累计、对外序列化四层口径，给出负零与格式化规则（§4.2、§4.5）。
7. 排序与响应契约合并强化：码点序口径、`warnings` 恒在、字段语义区分（§6）。
8. 修正公共测试数据的编号冲突与语句计数断言（§10.1、§10.3、§10.6）。

## 一、现有架构及源码依据（D01）

### 1.1 账套与内容快照

- `AccountingBook` 字段：`id`、`resource`（PROTECT）、`source_version`/`source_revision`（二选一约束）、`created_by`、`request_key`、`status`（仅 `ready`）、`created_at`；**没有会计期间字段**。依据 `teaching/models.py:132-153`。
- `CaseContent` 通过 `draft`、`version`、`book` 三个可空外键表达“恰好一个父级”，其中 `book` 为 `OneToOneField(..., editable=False)`。依据 `teaching/models.py:156-184`，约束名 `case_content_has_one_parent`。
- 初始化时 `initialize_book` 先把来源内容复制成新的 `CaseContent`，再执行 `snapshot.book = book; snapshot.save()`。依据 `teaching/accounting_books.py:255-272`。
- 之后业务代码没有任何写 `book` 快照的路径：全仓检索 `content_snapshot` 只出现在读取（`teaching/dynamic_vouchers.py:107-111`、`teaching/dynamic_grading.py:241`）与迁移定义中；唯一的 `snapshot.save()` 位于初始化 `teaching/accounting_books.py:270`。
- 来源案例后续修改不会影响账套：编辑路径只处理 `draft` 关联的 `CaseContent`（`teaching/case_editor_views.py:54`、`teaching/resource_views.py:148-149`）。测试也明确断言账套上下文不随来源更新变化，见 `teaching/test_voucher_snapshot_reads.py:155-170`。

结论：账套快照在应用层是**只写一次、之后只读**的独立副本；数据库层没有不可变约束，外部直接改库不在契约内，读取时必须做完整性校验。

### 1.2 科目编码、类别、余额方向与父子关系

- `accounts` 为 JSON 列表，字段 `code`、`name`、`kind`、`normal_side`、可选 `parent_code`。依据 `teaching/models.py:169`、`teaching/accounting_books.py:60-92`。
- `code` 模式为 `[A-Za-z0-9][A-Za-z0-9_.-]{0,19}`，最多 20 字符；初始化按大写去重（大小写不同视为重复），但保存保留原始大小写。依据 `teaching/accounting_books.py:40-47`、`teaching/case_design.py:49`。
- `kind` 仅允许 `asset`、`liability`、`equity`、`cost`、`income`、`expense`；`normal_side` 仅 `debit`/`credit`。依据 `teaching/case_design.py:7-11`、`teaching/accounting_books.py:67-69`。
- `parent_code` 必须指向本账套内已存在的科目、不能自引用、不能形成循环；父级标识会解析为账套内的实际大小写。依据 `teaching/accounting_books.py:70-91`。
- “末级/可记账”没有持久化字段，读取时动态计算：`parents = {row.get("parent_code") ...}`，`postable = code not in parents`。依据 `teaching/dynamic_vouchers.py:118-123`。
- 凭证分录拒绝非末级科目：`elif code in parents: "请选择末级科目录入分录。"`。依据 `teaching/dynamic_vouchers.py:200-212`；测试见 `teaching/test_dynamic_vouchers.py:167-180`。

### 1.3 期初余额数据结构

- `opening_balances` 为 JSON 列表，每行 `account`、`debit`、`credit`。依据 `teaching/accounting_books.py:104-106`、`teaching/models.py:170`。
- 初始化校验：科目必须存在于本账套、科目不得重复（大小写不敏感）、同一行只填一方、全部行借贷合计相等。依据 `teaching/case_design.py:137-151`、`teaching/test_accounting_books.py:183-209`。
- 金额统一格式化为两位小数字符串：`normalize_money`。依据 `teaching/accounting_books.py:177-186`。
- **没有“期初只能填末级科目”的限制**：`opening_issues` 只检查 `code in account_codes`，而 `account_codes` 来自全部 `accounts`（含父级）；`snapshot_accounts` 也不禁止父级带期初。依据 `teaching/case_design.py:188-195`、`teaching/accounting_books.py:60-92`。这是 D07 必须显式处理的兼容点。

### 1.4 凭证表头、分录与有效状态

- `DynamicVoucher`：`book`、`number`、`date`、`business_id`、`memo`、`document_ids`、`status`（`draft`/`ready`）、`revision`、`session_id`、`request_key`、`creation_fingerprint`、`created_at`、`updated_at`。依据 `teaching/models.py:204-236`。
- 约束：`(book, request_key)` 唯一；非空编号在账套内唯一（`unique_numbered_dynamic_voucher`）；`ready` 必须有日期、业务 ID、非空编号与非空摘要（`dynamic_voucher_status_matches_header`）。依据 `teaching/models.py:226-234`。
- 注意：上述约束**不校验分录数量、借贷平衡或科目有效性**，这些由服务层保证；直接改库可产生“ready 但损坏”的凭证。
- `DynamicVoucherLine`：`voucher`、`position`、`account_code`（字符串，无外键，`max_length=20`、允许空串）、`debit`/`credit`（可空，`DecimalField(max_digits=14, decimal_places=2)`）；同凭证 `position` 唯一；每行最多一方为正数。依据 `teaching/models.py:261-278`。
- 服务层有效凭证校验：至少两行、科目存在且为末级、金额为正且最多两位小数、单行只填一方、借贷相等、日期在会计期间内、业务与原始凭证属于本账套且相互匹配。依据 `teaching/dynamic_vouchers.py:140-234`。

### 1.5 账套会计期间

- 期间来自快照 `company.period_start` / `company.period_end`，不是账套表字段。依据 `teaching/dynamic_vouchers.py:121-122`、`teaching/case_design.py:44-47`。
- 写入有效凭证时校验 `start <= voucher_date <= end`。依据 `teaching/dynamic_vouchers.py:162-165`。
- 初始化要求两个日期可解析且 `start <= end`。依据 `teaching/case_design.py:181-187`。
- 一个账套只有一个期间；没有多期间表、结账状态或期间锁。

### 1.6 金额输入与存储精度

- 输入模式：整数最多 12 位、小数最多 2 位，不接受负数、科学计数法与浮点类型（`decimal_value` 只接受 `str`/`int`/`Decimal`，`int` 必须 `< 10**12`）。依据 `teaching/case_design.py:51-53`、`teaching/case_design.py:70-80`。
- 分录金额必须为正；同一行不能同时有借和贷。依据 `teaching/dynamic_vouchers.py:213-233`。
- 存储：`DecimalField(max_digits=14, decimal_places=2)`，单值上限 `999999999999.99`。依据 `teaching/models.py:265-266`。
- 服务层响应把金额格式化为两位小数字符串。依据 `teaching/dynamic_vouchers.py:249-255`、`teaching/dynamic_vouchers.py:271-272`。
- 单条金额上限不等于累计上限；明细账合计必须在整数分累加器中进行，不能复用 14 位字段上限。

### 1.7 权限隔离

- `owned_books(actor)` 先要求教师身份，再按 `created_by=actor AND resource__creator=actor` 过滤。依据 `teaching/accounting_books.py:21-23`、`teaching/accounting_books.py:281-283`。
- `is_teacher(user)` 为 `is_authenticated and is_active and groups.filter(name=TEACHER_GROUP).exists()`。依据 `teaching/services.py:12-13`。
- `ready_books(actor, book_id)` 在 `owned_books` 上再要求 `status=ready`，并把非法 `book_id` 转为 `None` 过滤。依据 `teaching/dynamic_vouchers.py:65-75`。
- 非教师/匿名用户得到“仅教师可以初始化及访问自有案例账套。”；其他教师的账套或不存在账套得到“无法访问该动态账套。”。依据 `teaching/accounting_books.py:21-23`、`teaching/dynamic_vouchers.py:100-104`。
- 测试覆盖其他教师、学生、匿名、跨账套与非法 UUID：`teaching/test_voucher_snapshot_reads.py:155-170`。

### 1.8 当前凭证读取一致性

- `voucher_result` 用**一条** `SELECT` 完成表头与分录读取：`vouchers.filter(pk=...).order_by("lines__position").values(..., line_id=..., account_code=..., debit=..., credit=...)`，即 `LEFT OUTER JOIN`，空草稿保留表头且无幻影行。依据 `teaching/dynamic_vouchers.py:258-272`。
- 测试断言读取只产生一条含 `teaching_dynamicvoucherline` 的 SQL，且包含 `LEFT OUTER JOIN`。依据 `teaching/test_voucher_snapshot_reads.py:128-136`。
- 注释明确说明：分开读取表头与分录会允许并发提交插入两次读取之间。依据 `teaching/dynamic_vouchers.py:259-261`。
- 该方案是本设计 D08 的直接参考，但明细账需要跨多张凭证读取，必须扩展为“单条多凭证查询 + 内存分组”，不能退化为逐凭证查询（N+1）。

### 1.9 期初余额是否允许父级科目

**允许。** 初始化校验只要求期初科目存在于账户表，未要求 `postable`；父级科目可以同时拥有期初余额和子科目。依据 `teaching/case_design.py:137-151`、`teaching/case_design.py:188-195`。现有测试没有覆盖这一组合，也没有禁止它。

### 1.10 快照是否存在初始化后的修改路径

**应用层没有。** `snapshot.save()` 只在 `_initialize_book` 中出现一次（`teaching/accounting_books.py:270`）；来源案例的编辑写入的是 `draft` 关联的另一行 `CaseContent`。数据库层面没有触发器或不可变约束，直接 SQL 改写不受保护，因此明细账仍须在读取时校验快照与凭证的完整性。

### 1.11 参考实现边界：`basic_accounting/case_a01.py`

`build_reports(vouchers, opening=None)` 使用模块级固定 `ACCOUNTS` 与 `OPENING`，只按固定 `SOURCES` 顺序遍历，生成 A01 专用账簿与两张报表。依据 `basic_accounting/case_a01.py:5-19`、`basic_accounting/case_a01.py:57-108`。它不是通用账簿服务：不能接受动态账套、任意科目或日期范围，不能复用于 3B-2A；其金额解析与固定顺序只能作为展示口径参考。

### 1.12 数据库约束的实际能力边界

`DynamicVoucherLine` 的 `CheckConstraint` 已经阻止了“负数/零金额”和“同一行双边”：

```12:26:teaching/models.py
    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["voucher", "position"], name="unique_dynamic_voucher_line_position"),
            models.CheckConstraint(
                condition=(Q(debit__isnull=True) | Q(credit__isnull=True))
                & (Q(debit__isnull=True) | Q(debit__gt=0)) & (Q(credit__isnull=True) | Q(credit__gt=0)),
                name="dynamic_voucher_line_has_at_most_one_positive_side",
            ),
        ]
```

因此直接改库**仍可达**的损坏形态是：凭证零分录、分录借贷两边皆空、`account_code` 为空串、科目不存在、科目为父级、凭证借贷不平衡、单凭证分录数超过服务层上限（DB 不限制 30 行）。不可达的是：负数金额、零金额、双边金额、重复 `position`、`ready` 表头缺日期/编号/摘要。服务层校验仍全部保留，作为纵深防御与历史数据兜底。

### 1.13 Python 计算口径（本机实测）

- 环境：CPython 3.10.6，`sys.int_info(bits_per_digit=30, sizeof_digit=4)`；`int` 为任意精度，仅受内存限制，不存在 64 位回绕。
- `str` 比较按 Unicode 码点逐字符比较，与数据库 collation 无关；凭证编号已在写入时 `strip().upper()`（`teaching/dynamic_vouchers.py:145`），比较对象是大写 ASCII，码点序与字节序一致。
- 金额转换：`Decimal('999999999999.99').scaleb(2).to_integral_value()` 精确得到 `99999999999999` 分，无舍入。
- 上限规模：容量契约（§9.5）下最多 20 000 行 × 每行 `999999999999.99` = `1999999999999980000` 分（17 位整数），远小于序列化上限 `10**19 - 1` 分。

## 二、本阶段范围与总体架构（D02）

### 2.1 范围

本阶段只产出设计与验收契约：

- 不新增持久化过账表、余额表或快照表。
- 不复制凭证形成第二套账务数据。
- 不修改 `AccountingBook`、`CaseContent`、`DynamicVoucher`、`DynamicVoucherLine` 或迁移。
- 不修改账套初始化契约与现有测试断言。
- 不提供 HTTP 接口或页面，不启动 UI-06，不实现总账、试算平衡或报表。

### 2.2 首版架构：只读实时派生

- 明细账在每次查询时，从**当前 `ready` 凭证集合**实时派生。
- `draft` 不参与核算；墓碑 `DiscardedVoucherRequest` 不参与核算。
- 凭证被 `reopen_voucher` 退回后，下一次查询立即不再纳入；重新提交后按最新修订号内容纳入。
- 合法修改有效凭证后，下一次查询按最新已提交内容重算。
- 不提供“过去某一系统时间点”的不可变历史账簿。`start_date`/`end_date` 表示**当前有效凭证集合中按凭证业务日期筛选**，不是系统时间旅行。
- 持久化过账、冲销、反过账、结账、历史报表快照与审计轨迹留待后续专项。

### 2.3 数据流

```
actor, book_id, account_code, start, end
        │
        ├─ 1. 教师身份 + 账套归属/状态（ready_books）
        ├─ 2. 账套内容快照（CaseContent.book），读取 accounts / opening_balances / company
        ├─ 3. 参数校验：日期在期间内、科目存在且为末级
        ├─ 4. 一条 SELECT 读取 date <= end 的全部 ready 凭证及分录
        ├─ 5. 容量检查：按已加载行计数，超限整次拒绝（§9.5）
        ├─ 6. 内存校验：快照结构、凭证完整性、逐凭证借贷平衡、科目有效性
        ├─ 7. 内存排序、推导范围起始余额、逐笔余额、合计与期末
        └─ 8. 返回纯 dict（无 Django 模型、无 Decimal）
```

### 2.4 容量保护在架构中的位置

容量检查放在“取数之后、校验与计算之前”，原因有三：

1. 计数对象就是即将参与计算的行，不需要额外 `COUNT(*)`，从而保持固定语句数（§8）。
2. 完整性校验与余额推导的代价都随行数增长，先挡超限可以避免在超限数据上做无意义计算。
3. 拒绝语义明确：只要超限，就不产生任何部分结果，也不降级为“跳过”。

代价是它属于“加载后保护”，不能阻止驱动先把行读入内存；该限制在 §14 明确列出。

## 三、查询接口设计（D03）

### 3.1 模块与函数

建议新模块：`teaching/dynamic_ledgers.py`（与 `dynamic_vouchers.py` 同层，命名遵循现有“dynamic_*”服务模块）。

```python
def read_account_ledger(
    actor,
    book_id,
    account_code,
    *,
    start_date=None,
    end_date=None,
):
    """Return a read-only derived ledger for one postable account."""
```

本阶段只定义，不创建该文件。

### 3.2 参数

| 参数 | 类型 | 必填 | 规则 |
| --- | --- | --- | --- |
| `actor` | `User`/`AnonymousUser` | 是 | 必须为在职教师（`teachers` 组、`is_active`） |
| `book_id` | `UUID` 或可解析为 UUID 的 `str` | 是 | 非法值按“无法访问该动态账套”处理，不泄露是否存在 |
| `account_code` | `str` | 是 | 账套内科目编码，**精确大小写匹配**；必须是末级科目 |
| `start_date` | `date` 或 ISO `YYYY-MM-DD` 字符串 | 否 | 默认 `company.period_start`；含当日 |
| `end_date` | `date` 或 ISO `YYYY-MM-DD` 字符串 | 否 | 默认 `company.period_end`；含当日 |

`account_code` 的大小写口径（裁决 3）：初始化按大写去重，但快照保存原始大小写；明细账查询使用 `str` 精确相等比较，`bank` 与 `BANK` 视为不同编码。调用方必须使用快照中出现的原始编码，否则得到 `account_not_found`，不做大小写归一。

### 3.3 权限与校验顺序

顺序固定，避免通过错误差异探测账套：

1. `is_teacher(actor)`：非教师 → `PermissionDenied("仅教师可以初始化及访问自有案例账套。")`。
2. `ready_books(actor, book_id)` 取账套；不存在、非本人、非 `ready` → `PermissionDenied("无法访问该动态账套。")`。
3. 读取 `book.content_snapshot`；缺失 → `ValidationError({"book": "该账套缺少录入所需的内容快照。"}, code="book_snapshot_missing")`。
4. 校验快照结构与期间：`accounts` 列表、`opening_balances` 列表、`company.period_start/period_end` 可解析且 `start <= end`；失败 → `ValidationError({"book": "账套内容快照损坏：..."}, code="ledger_snapshot_damaged")`。
5. 解析并校验日期参数：
   - 不可解析 → 字段错误 `start_date` / `end_date`，代码 `date_invalid`；
   - 不在期间内 → `date_out_of_period`；
   - `start > end` → `date_range_invalid`。
6. 校验 `account_code`：非字符串或空 → `account_code_invalid`；不在 `accounts` → `account_not_found`；是父级（`code in parents`）→ `account_not_postable`（3B-2A 仅支持末级）。
7. 读取凭证（单条 `LEFT OUTER JOIN`）后先做容量检查；超限 → `ledger_capacity_exceeded`，不进入完整性校验与计算。
8. 校验凭证完整性；任一所纳入凭证损坏 → 拒绝整次查询，不返回部分结果。
9. 计算并返回。

错误优先级固定为：权限 → 快照存在性 → 快照结构/期间 → 日期参数 → 科目 → 容量 → 凭证完整性 → 计算。同一请求只会返回其中最先触发的一类错误。

### 3.4 返回结构

顶层键固定（新增字段只能向后兼容）：

| 键 | 类型 | 含义 |
| --- | --- | --- |
| `book` | object | `id`、`period.start`、`period.end` |
| `account` | object | `code`、`name`、`kind`、`kind_label`、`normal_side`、`normal_side_label`、`postable` |
| `range` | object | `start`、`end`、`defaulted`（是否使用默认期间） |
| `opening_balance` | object | **账套原始期初余额**：`debit`、`credit`、`net`、`side`、`amount` |
| `range_opening_balance` | object | **查询范围起始余额**：`net`、`side`、`amount` |
| `entries` | array | 范围内该科目的明细分录，按 §6.1 排序 |
| `totals` | object | `debit`、`credit`、`entry_count` |
| `closing_balance` | object | `net`、`side`、`amount` |
| `warnings` | array | 只读诊断，不改变数值；**恒在**，无告警时为 `[]` |

规则：

- 所有金额字段为两位小数字符串；`net` 为带符号净额（借正贷负），`amount` 为绝对值；`side` 取 `debit`/`credit`/`balanced`。
- 无金额的一侧在分录中为 `null`，不是 `"0.00"`。
- `opening_balance` 来自快照原始期初，不随 `start_date` 变化；`range_opening_balance`、`entries[].balance`、`totals`、`closing_balance` 都随 `start_date` 变化。
- 原始期初对外暴露已获授权（裁决 6），范围仅限账套所有者；本函数本身就是所有者鉴权入口，不额外降级。
- `warnings` 为数组，元素至少含 `code` 与 `message`；父级期初告警还含 `accounts`（裁决 4，结构见 §7.2）。
- `side` 的中文展示映射为 `debit → 借/借方`、`credit → 贷/贷方`、`balanced → 平`，零余额金额固定 `"0.00"`（裁决 5）。接口只返回枚举值，中文文案由展示层映射，不进入接口契约。

### 3.5 完整 JSON 示例

假设期间 `2026-12-01` 至 `2026-12-31`，科目 `1002` 银行存款（asset/debit），原始期初借方 `1000.00`；12-03 借方 `500.00`（`DZ-1`），12-08 贷方 `200.00`（`DZ-2`），12-15 借方 `300.00`（`DZ-3`）。查询 `2026-12-08` 至 `2026-12-15`：

```json
{
  "book": {
    "id": "0b6f5f0e-6a4e-4a1a-9d0e-8f0f3f9c1a11",
    "period": {"start": "2026-12-01", "end": "2026-12-31"}
  },
  "account": {
    "code": "1002",
    "name": "银行存款",
    "kind": "asset",
    "kind_label": "资产",
    "normal_side": "debit",
    "normal_side_label": "借方",
    "postable": true
  },
  "range": {"start": "2026-12-08", "end": "2026-12-15", "defaulted": false},
  "opening_balance": {
    "debit": "1000.00", "credit": "0.00",
    "net": "1000.00", "side": "debit", "amount": "1000.00"
  },
  "range_opening_balance": {
    "net": "1500.00", "side": "debit", "amount": "1500.00"
  },
  "entries": [
    {
      "voucher_id": "5a1f0f4e-2b7a-4a83-8f6b-3d2f9e0c7a21",
      "voucher_number": "DZ-2",
      "voucher_date": "2026-12-08",
      "revision": 1,
      "position": 1,
      "memo": "支付管理费用",
      "debit": null,
      "credit": "200.00",
      "balance": {"net": "1300.00", "side": "debit", "amount": "1300.00"}
    },
    {
      "voucher_id": "9c7e2d10-4e5b-4c39-9a1e-6f8b0d2c4e33",
      "voucher_number": "DZ-3",
      "voucher_date": "2026-12-15",
      "revision": 2,
      "position": 1,
      "memo": "收到主营业务收入",
      "debit": "300.00",
      "credit": null,
      "balance": {"net": "1600.00", "side": "debit", "amount": "1600.00"}
    }
  ],
  "totals": {"debit": "300.00", "credit": "200.00", "entry_count": 2},
  "closing_balance": {"net": "1600.00", "side": "debit", "amount": "1600.00"},
  "warnings": []
}
```

零余额时（借贷在范围内相抵）：

```json
{
  "closing_balance": {"net": "0.00", "side": "balanced", "amount": "0.00"},
  "warnings": []
}
```

父级期初告警时（`warnings` 其余部分不变）：

```json
{
  "warnings": [
    {
      "code": "parent_opening_balance_unallocated",
      "accounts": [
        {"code": "BANK", "debit": "100.00", "credit": "0.00", "net": "100.00", "side": "debit"}
      ],
      "total": {"debit": "100.00", "credit": "0.00"},
      "message": "父级科目期初余额未计入末级明细账；汇总核算将在 3B-2B 提供。"
    }
  ]
}
```

容量超限时不返回上述响应，而是抛出错误（§9.5）：

```text
ValidationError({"book": "本次查询涉及 24117 条分录，超过上限 20000 条（end=2026-12-31）；请缩小查询结束日期。"},
                code="ledger_capacity_exceeded")
```

### 3.6 查询一致性与复杂度

- 成功路径的业务 SQL **恒为 4 条**，与凭证数量无关，逐条职责见 §8.1。
- 不逐凭证查询、不逐科目查询、不做 N+1。若实现时把账套与快照合并为一条 JOIN，可降为 3 条，但不得以牺牲“缺少快照”的错误区分为代价；此时 §10.6 E4 的断言值须同步评审更新。
- 时间复杂度 O(V + L + E log E)：V 为 `date <= end` 的 ready 凭证数，L 为这些凭证的全部分录数（用于完整性/平衡校验与容量计数），E 为范围内目标科目的分录数（排序）。内存占用 O(V + L)。
- 若后续需要分页，必须先在服务端完成余额推导，不能对明细行直接分页后重算。

## 四、余额计算规则（D04）

### 4.1 统一净额

- 内部约定：**借方为正、贷方为负**，净额 = 借方 − 贷方。
- 原始期初净额：`opening_debit − opening_credit`。
- 范围起始净额：`原始期初净额 + 查询开始日之前全部 ready 分录的（借 − 贷）`。
- 逐笔余额：`上一笔余额 + 本笔借方 − 本笔贷方`。
- 期末净额：`范围起始净额 + 范围借方合计 − 范围贷方合计`。
- 实际方向：净额 `> 0` → `debit`；`< 0` → `credit`；`= 0` → `balanced`（展示文案「平」，金额 `0.00`）。
- 展示金额：`abs(净额)`，两位小数字符串；方向单独返回。
- `normal_side` 只用于说明科目的正常方向与判断“反方向余额”，**不得**用它改写实际方向或把负数翻正。

方向与文案映射：

| `side` | 中文 | 零余额时 `amount` |
| --- | --- | --- |
| `debit` | 借 / 借方 | — |
| `credit` | 贷 / 贷方 | — |
| `balanced` | 平 | `"0.00"` |

### 4.2 计算精度与四层口径

| 层级 | 载体/口径 | 范围 | 依据 |
| --- | --- | --- | --- |
| 单条金额输入 | 12 位整数 + 2 位小数，必须为正 | `0.01` ～ `999999999999.99` | `teaching/case_design.py:51-53`、`teaching/case_design.py:70-80` |
| 单条分录存储 | `DecimalField(max_digits=14, decimal_places=2)` | 同上 | `teaching/models.py:265-266` |
| 内部累计 | Python `int`，单位“分” | 无固定上限；容量契约（§9.5）下最大 `1 999 999 999 999 980 000` 分 | `§9.5`、CPython 任意精度整数 |
| 对外序列化/展示 | 十进制字符串，固定两位小数 | 整数部分 ≤ 17 位（`abs(cents) <= 10**19 - 1`） | 本设计 |

- **不得**把单条 `DecimalField(14,2)` 的上限当作累计上限判断依据，禁止在累计过程中 clamp、截断或按 14 位报错。
- `ledger_overflow` 保留为防御性错误：在首版容量契约下不可达（上界 17 位 < 序列化上限），但一旦未来放宽容量或更换后端，必须显式拒绝而不是静默出错。
- 转换契约：仅接受已通过“两位小数”校验的值，用 `Decimal(text).scaleb(2)` 后检查 `scaled == scaled.to_integral_value()`；不相等说明存在分位以下精度，按损坏处理（`ledger_damaged_voucher`），**不得**四舍五入。
- 全程不经过二进制浮点，不使用 `float()`、`round()`、`quantize()` 做隐式舍入。

### 4.3 必须成立的不变量

1. 对任意查询：`closing_net == range_opening_net + total_debit_net − total_credit_net`。
2. 逐笔余额链条：首笔 = 范围起始 + 首笔借 − 首笔贷；末笔 = 期末（当 `entries` 非空）。
3. `entries` 为空时：`closing_net == range_opening_net`，`totals.debit == totals.credit == 0.00`。
4. 同一凭证同一科目的多条分录逐行出现，不合并；每行都推进余额。
5. `side` 与 `net` 符号严格一致，`amount == abs(net)`。
6. 全部中间计算为整数分，任何步骤不产生舍入或精度丢失。

### 4.4 覆盖场景

资产正常借方、负债/权益/收入正常贷方、费用、借方余额转贷方、贷方余额转借方、零余额、仅期初、无发生额、同凭证同科目多行、超 14 位的累计金额。测试矩阵见 §10。

### 4.5 负零与格式化

- 使用有符号整数分后，“负零”在数据上不存在：`0` 没有符号位。因此不会输出 `"-0.00"`，也不需要额外归一。
- 格式化函数限定为：

```
sign = "-" if cents < 0 else ""
units, remainder = divmod(abs(cents), 100)
text = f"{sign}{units}.{remainder:02d}"
```

- 实测：`-1` 分 → `"-0.01"`；`0` 分 → `"0.00"`。
- 禁止对已格式化的字符串再做数值解析或二次格式化。

## 五、日期范围契约（D05）

- 默认：`start_date = company.period_start`，`end_date = company.period_end`，`range.defaulted = true`。
- 两端均包含：`start <= voucher.date <= end`。
- 日期必须落在账套会计期间内；`start > end` 拒绝。
- 范围起始余额 = 原始期初 + `date < start` 的全部 ready 分录净额；**禁止**把原始期初直接当作任意范围的起始余额。
- 查询范围发生额只统计 `start <= date <= end`。
- `date > end` 的凭证不影响本次查询；`date < start` 的凭证只影响起始余额，不出现在明细。
- 日期参数接受 `datetime.date` 或严格 ISO `YYYY-MM-DD` 字符串；`datetime`、时间戳、空字符串以外的非 ISO 文本一律拒绝。空字符串按“未提供”处理（使用默认值）。
- 单日查询：`start_date == end_date`，仍包含当日全部凭证。
- 无发生额：返回空 `entries`，起始=期末，合计为零。

### 5.1 手算例题

账套期初余额：`1000.00`（借方）。
12-03 借方 `500.00`；12-08 贷方 `200.00`；12-15 借方 `300.00`。
查询 `2026-12-08` 至 `2026-12-15`：

- 范围起始余额：`1000.00 + 500.00 = 1500.00`（12-08 的贷方在范围内，不计入起始）。
- 范围借方发生额：`300.00`。
- 范围贷方发生额：`200.00`。
- 期末余额：`1500.00 + 300.00 − 200.00 = 1600.00`。
- 明细：12-08 贷 `200.00` → 余额 `1300.00`；12-15 借 `300.00` → 余额 `1600.00`。

对照 §3.5 响应，`range_opening_balance.net = 1500.00`、`totals = 300/200`、`closing = 1600.00`，与示例逐字段一致。

### 5.2 边界行为

| 输入 | 行为 |
| --- | --- |
| `start_date` 早于期间开始 | `ValidationError`，代码 `date_out_of_period` |
| `end_date` 晚于期间结束 | 同上 |
| `start > end` | `ValidationError`，代码 `date_range_invalid` |
| 无法解析的日期 | 字段错误，代码 `date_invalid` |
| 单日无凭证 | 空明细，起始=期末 |
| 全期间无凭证 | 空明细，起始=原始期初 |

## 六、排序与响应契约（D06）

### 6.1 排序键

首版采用**显式、与数据库排序规则无关**的 Python 排序键，对单条 SQL 读取的结果在内存排序：

```
(date, number, created_at, str(id), position)
```

- `date`：凭证日期升序。
- `number`：按 Unicode 码点逐字符升序。凭证编号在写入时已 `strip().upper()`（`teaching/dynamic_vouchers.py:145`），比较对象为大写 ASCII，码点序与字节序一致，因此不依赖 SQLite `BINARY`、PostgreSQL `C`/`en_US.UTF-8` 等 collation。同日 `DZ-10` 排在 `DZ-2` 之前（`'1' < '2'`），也排在 `DZ-9` 之前，这是**已裁决**的字典序。
- `created_at`：同一日期与编号的兜底（有效凭证编号在账套内唯一，正常不会触发）。
- `id`：UUID 字符串，最终兜底，保证全序。
- `position`：同一凭证内分录顺序。

禁止依赖 `order_by()` 的数据库默认 collation、更新时间或主键物理顺序。不使用 `updated_at` 作为记账顺序。排序必须在 Python 内存完成，SQL 只负责取数。

### 6.2 逐笔明细字段

每条 `entries` 至少包含：

| 字段 | 说明 |
| --- | --- |
| `voucher_id` | 凭证 UUID 字符串 |
| `voucher_number` | 凭证编号（已大写） |
| `voucher_date` | `YYYY-MM-DD` |
| `revision` | 该凭证当前修订号 |
| `position` | 分录位置（1 起） |
| `memo` | 凭证摘要（不是分录级摘要；当前模型只有表头摘要） |
| `debit` / `credit` | 两位小数字符串或 `null` |
| `balance.net/side/amount` | 本笔后的逐笔余额、实际方向、绝对值 |

同一科目在同一凭证的多条分录逐行保留，不合并、不取净额，以保证可追溯；每行都推进一次余额（§4.3 不变量 4）。

### 6.3 响应字段语义与 `warnings`

四个余额字段必须同时存在且语义互不替代：

| 字段 | 含义 | 是否受 `start_date` 影响 |
| --- | --- | --- |
| `opening_balance` | 账套原始期初（快照值，终身不变） | 否 |
| `range_opening_balance` | 原始期初 + `date < start` 的 ready 净额 | 是 |
| `totals` | `start <= date <= end` 的发生额 | 是 |
| `closing_balance` | 范围期末 | 是 |
| `entries[].balance` | 逐笔累计 | 是 |

- 禁止只返回单一 `opening` 字段，禁止用 `range_opening_balance` 覆盖 `opening_balance`，禁止把原始期初当作默认查询的起始余额。
- `warnings` 恒为数组：无告警时 `[]`，不得省略或返回 `null`；不得因告警而修改任何数值字段。
- 告警只描述“本次响应未纳入但用户应知”的事实，不承担阻断职责；阻断一律使用异常（§9）。

## 七、父子科目与期初余额（D07）

### 7.1 现状

- 父级科目可有直接期初余额（D01 §1.9）。
- 凭证不能记到父级（D01 §1.2）。
- 父子层级只存在于 JSON；无独立科目表、无外键、无层级版本。

### 7.2 3B-2A 规则

1. `read_account_ledger` 只接受**末级科目**（`postable=true`）。父级查询返回 `ValidationError`，代码 `account_not_postable`，消息明确“父级科目的汇总核算将在 3B-2B 提供”。
2. 父级科目的直接期初**不删除、不改写、不分配给子科目、不按比例分摊**；它属于该父级节点自身，与子科目余额互不影响。仍可通过账套内容读取路径原样取得。
3. 为避免“静默丢弃”，当快照中存在父级（非末级）期初余额时，每个 `read_account_ledger` 响应都在 `warnings` 中返回一条 `parent_opening_balance_unallocated`，**数值结果不受影响**。结构至少包含告警代码、相关科目编码、直接期初借贷金额与说明：

   ```json
   {
     "code": "parent_opening_balance_unallocated",
     "accounts": [
       {"code": "BANK", "debit": "100.00", "credit": "0.00", "net": "100.00", "side": "debit"}
     ],
     "total": {"debit": "100.00", "credit": "0.00"},
     "message": "父级科目期初余额未计入末级明细账；汇总核算将在 3B-2B 提供。"
   }
   ```

   - `accounts` 按科目编码码点序排列，逐行给出该父级期初的借、贷、净额与实际方向；同一父级只有一行期初（初始化去重）。
   - `total` 为全部父级直接期初的借贷合计，供 3B-2B 对账使用。
   - 告警**不因净额为零而抑制**：借贷方向相反的多个父级期初仍然全部列出。
   - 告警在每次查询都返回，不缓存、不只在默认范围出现。
4. 末级明细账的合计不承诺等于全账套试算平衡；差额恰为父级直接期初合计（见 §7.3），测试必须显式断言这一差额，而不是把它当作错误吞掉。
5. 父级与子级期初可同时存在；3B-2B 的父级汇总定义为“父级直接期初 + 全部后代直接期初 + 后代分录净额”，因此不会重复累计。本阶段不实现该汇总。
6. 科目树多级（父→子→孙）按 `postable = code not in parents` 判定；中间节点不可记账，但可以有直接期初。
7. 未知科目编码（分录引用了快照中不存在的科目）、父级链缺失/循环、科目字段缺失：视为快照/凭证损坏，整次查询拒绝，代码 `ledger_snapshot_damaged` 或 `ledger_damaged_voucher`，并带出科目/凭证标识。
8. 若未来业务决定“禁止父级期初”，必须在初始化契约与迁移中单独立项，不能由明细账静默忽略。本设计不修改初始化契约。

### 7.3 3B-2B 闭合规则（设计约束，本阶段不实现）

后续父级汇总必须满足以下三条，防止重复累计或遗漏：

1. **单次消费**：`opening_balances` 的每一行只被一个节点消费一次。末级行进入该末级科目自身；父级行只进入该父级节点，绝不下沉到子级、也绝不在子级汇总时再次相加。
2. **递归定义**：`aggregate(节点) = 该节点直接期初 + Σ aggregate(直接子节点) + 该节点自身分录净额`。父级不可记账，故父级自身分录净额为 0。
3. **闭合校验**：`Σ 全部节点直接期初 == 快照期初合计`（借贷双方分别相等）；`Σ 末级节点 aggregate == 全账套试算平衡`。两条同时成立才算闭合，缺一即说明重复或遗漏。

对应的可验证等式（3B-2A 即可断言，无需父级汇总接口）：

```
Σ 末级期初净额 + Σ 父级直接期初净额 == 0.00
```

因为初始化保证全部期初借贷合计相等。该等式把“父级期初被保留但未分配”变成可计算事实，而不是口头约定。

### 7.4 测试要求

必须覆盖：三级科目树（父→子→孙）、多级父科目同时持有直接期初、反方向期初（含父级与末级）、父级期初净额为零仍告警、父级记账凭证被拒绝。具体用例见 §10.5 D5、D6、D9–D14。

### 7.5 裁决状态

本节原“待人工决策”已裁决：采用“末级账 + 父级期初告警 + 3B-2B 汇总闭合”，不在 3B-2A 提前实现父级汇总（§12 第 1 项）。

## 八、查询一致性与语句账本（D08）

### 8.1 语句清单与职责

| 序 | 触发点 | 构造 | 读取内容 | 依据 |
| --- | --- | --- | --- | --- |
| 1 | `require_teacher` → `is_teacher` | `user.groups.filter(name=TEACHER_GROUP).exists()` | 是否存在教师组 | `teaching/services.py:12-13` |
| 2 | `ready_books(actor, book_id).first()` | `AccountingBook` 过滤 `created_by`、`resource__creator`、`pk`、`status='ready'` | 账套行（含归属联表） | `teaching/accounting_books.py:281-283`、`teaching/dynamic_vouchers.py:74-75` |
| 3 | `book.content_snapshot` | 反向一对一 | `CaseContent` 一行 | `teaching/dynamic_vouchers.py:107-111` |
| 4 | 凭证读取 | `filter(book=..., status='ready', date__lte=end)` + `LEFT OUTER JOIN` 分录 | 表头×分录展开行 | 与 `teaching/dynamic_vouchers.py:258-272` 同型 |

职责划分：

- 语句 1 只做身份，不取任何业务数据；它与语句 2 的过滤条件重复（`owned_books` 内部也会调用 `require_teacher`），重复是为保持现有服务层调用习惯，不额外增加语句。
- 语句 2 只做授权与状态，返回账套主键与快照入口；不读 JSON 内容。
- 语句 3 只读快照一行，取得 `accounts`、`opening_balances`、`company`；此后所有科目与期间判断都在内存完成，不再回表。
- 语句 4 一次性取回 `date <= end` 的全部 ready 凭证与全部分录，包括零分录凭证（`LEFT OUTER JOIN` 保留表头）；它是唯一的一致性关键语句。

### 8.2 分路径语句计数

| 路径 | 业务 SQL 条数 | 说明 |
| --- | --- | --- |
| 非教师、停用、匿名 | 1 | 语句 1 后即抛 `PermissionDenied` |
| 教师 + 账套不存在/非本人/非法 UUID/非 ready | 2 | 语句 2 返回空后抛 `PermissionDenied` |
| 本人账套但缺快照 | 3 | 语句 3 抛 `DoesNotExist` |
| 快照结构或期间损坏 | 3 | 不进入凭证读取 |
| 日期参数错误、科目参数错误 | 3 | 均依赖快照内容，故在语句 3 之后判定 |
| 容量超限 | 4 | 已读凭证，未计算 |
| 凭证损坏、借贷不平衡 | 4 | 已读凭证，逐张校验失败 |
| 成功 | 4 | 与凭证数量无关 |

计数口径：只统计上述业务查询；不含事务控制语句、连接建立、夹具、测试辅助与 `connection.queries` 自身读取。

### 8.3 查询顺序、事务边界与一致性依据

- 顺序固定为 §8.1 的 1→2→3→4，容量与完整性校验发生在 4 之后、计算之前（§2.3）。
- 服务**不显式开启事务**，不调用 `transaction.atomic`。在 autocommit 下每条语句独立执行，各自获得一致的读取视图。
- 若调用方已开启事务（如 `ATOMIC_REQUESTS` 或测试 `TestCase`），4 条语句同处一个事务；该事实**不**被用作一致性证明，仅说明语句归属。
- `BEGIN`、`COMMIT`、`SAVEPOINT`、`RELEASE` 属于事务控制语句，不进入业务 SQL 计数；SQLite 驱动在 autocommit 下不发送 `BEGIN`。
- 一致性由三点支撑，而不是由事务包裹支撑：
  1. 语句 4 把表头与分录合并为**一条** `LEFT OUTER JOIN`，同一语句内不会出现“旧表头 + 新分录”或“新表头 + 旧分录”。
  2. 账套快照在应用层初始化后只读（D01 §1.10），来源编辑写入另一行 `CaseContent`，因此语句 3 与语句 4 之间不存在应用层写入导致的版本漂移。
  3. 账套状态只有 `ready`、归属字段不可变，语句 2 与语句 4 之间没有状态迁移窗口。
- **不得**仅凭 `transaction.atomic` 宣称跨数据库一致性已经得到保证。事务边界不提供跨语句的全局快照，也不防御外部直接改库。

### 8.4 明确不承诺的事项

- 不承诺快照行与凭证行来自同一全局快照（它们分属语句 3 与语句 4）。
- 不承诺外部直接改库期间的结果一致性；此类情况由读取校验以损坏错误拒绝，而不是返回混合结果。
- 不承诺 SQLite 以外数据库的一致性行为。SQLite 是首版验收环境；PostgreSQL `READ COMMITTED` 下每个语句各自一致，MySQL 的默认隔离级别差异未验证，其他后端未验证。
- 不承诺高并发压测下的绝对线性扩展。

### 8.5 并发测试方法

- 用 `connection.execute_wrapper` 在凭证查询语句执行前后设置同步点，另一线程执行 `update_voucher` 或 `reopen_voucher`。
- 读取结果只能是以下两种之一：
  - 更新前：旧 revision、旧内容、旧余额；
  - 更新后：新 revision、新内容、新余额。
- 禁止出现：旧 revision 配新内容、新 revision 配旧内容、同一凭证出现两次、合计与明细不一致。
- 对退回：结果要么仍包含该凭证（退回前），要么完全不包含（退回后）；不得出现“表头 ready 但分录已变”的中间态。
- 语句数断言：不同凭证数量下业务 SQL 恒为 4 条。若实现经评审采用合并优化，断言值改为 3，但不得随凭证数变化。

## 九、权限与异常数据契约（D09）

### 9.1 权限

| 场景 | 结果 |
| --- | --- |
| 非教师、学生、匿名、停用用户 | `PermissionDenied("仅教师可以初始化及访问自有案例账套。")` |
| 其他教师的账套、不存在账套、非法 UUID | `PermissionDenied("无法访问该动态账套。")` |
| 本人账套但状态非 `ready`（当前不存在） | 同上 |
| 跨账套科目编码 | 按 `account_not_found` 拒绝；不得返回其他账套数据 |

### 9.2 错误契约

统一形式：`ValidationError({字段: 消息}, code=代码)`，字段取值 `start_date`、`end_date`、`account_code`、`book`；权限错误使用 `PermissionDenied`，无字段。调用方通过 `exc.error_dict[字段][0].code` 或 `exc.code` 定位。

| 场景 | 异常 | 字段 | 代码 | 行为 |
| --- | --- | --- | --- | --- |
| 日期格式非法 | `ValidationError` | `start_date`/`end_date` | `date_invalid` | 拒绝，不查询凭证 |
| 日期越界 | `ValidationError` | 同上 | `date_out_of_period` | 拒绝 |
| 开始晚于结束 | `ValidationError` | 同上 | `date_range_invalid` | 拒绝 |
| 科目编码非字符串/空 | `ValidationError` | `account_code` | `account_code_invalid` | 拒绝 |
| 科目不存在 | `ValidationError` | `account_code` | `account_not_found` | 拒绝 |
| 父级科目 | `ValidationError` | `account_code` | `account_not_postable` | 拒绝，提示 3B-2B |
| 缺少快照 | `ValidationError` | `book` | `book_snapshot_missing` | 拒绝 |
| 快照科目/期初/期间损坏 | `ValidationError` | `book` | `ledger_snapshot_damaged` | 拒绝，消息含字段与原因 |
| 纳入凭证分录为空、两边皆空、科目未知、父级记账、分位以下精度 | `ValidationError` | `book` | `ledger_damaged_voucher` | 拒绝，消息含凭证 ID、编号与 `position` |
| ready 凭证借贷不平衡 | `ValidationError` | `book` | `ledger_unbalanced_voucher` | 拒绝，消息含凭证 ID、借方合计、贷方合计与差额 |
| 凭证/分录/明细/响应体超出容量 | `ValidationError` | `book` | `ledger_capacity_exceeded` | 拒绝，消息含 `scope`、上限、实际值与查询结束日 |
| 累计超出序列化上限（未来） | `ValidationError` | `book` | `ledger_overflow` | 拒绝，不截断 |

### 9.3 快照校验范围

查询所依赖的快照内容全部校验，缺一即 `ledger_snapshot_damaged`：

- `company.period_start`、`company.period_end` 可解析为日期且 `start <= end`。
- `accounts` 为列表，每项为对象；`code` 符合 `[A-Za-z0-9][A-Za-z0-9_.-]{0,19}` 且不重复（大小写不敏感去重口径与初始化一致）。
- `kind` 属于六个枚举值；`normal_side` 属于 `debit`/`credit`；`name` 非空。
- `parent_code` 若存在，必须指向本快照内的科目、不得自引用、不得形成循环；父级解析结果必须是实际存在的大小写。
- `opening_balances` 为列表，每项为对象；`account` 必须在 `accounts` 中（精确匹配）、不得重复；每行只填一方；借贷金额为两位小数非负；分位以下精度视为损坏。
- 父级直接期初合法存在，不算损坏（§7.2）。

### 9.4 凭证校验范围

**纳入范围**：`book_id` 匹配、`status='ready'`、`date <= end_date` 的全部凭证——包括 `date < start_date` 的凭证，因为它们进入起始余额。

**校验粒度**：每张纳入凭证校验其**全部**分录，而不只是查询科目的分录，因为起始余额与借贷平衡依赖对应分录。

逐项检查：

- 表头：`date`、`number`、`memo`、`business_id` 非空（DB 的 `dynamic_voucher_status_matches_header` 已保证；仍复核以兜底历史数据）。
- 分录数 ≥ 2；`position` 唯一且为正。
- 每条分录：恰有一方为正且最多两位小数；两边皆空视为损坏（DB 允许该形态）；`account_code` 非空、存在于快照、且为末级科目。
- 凭证内 `Σdebit == Σcredit`，否则 `ledger_unbalanced_voucher` 并给出差额。
- 任一行金额超出两位小数（例如直接改库写入分位以下数值）视为损坏，不做舍入。

**排除范围**：`date > end_date` 的凭证不参与计算，也不作为拒绝理由；即使它们损坏，本次查询仍正常返回。同理不检查快照中未被查询使用的内容（如 `transactions`、`source_documents` 的附件完整性）与墓碑表。

**范围声明**：本次校验是“与本次查询相关范围的数据完整性检查”，**不是**全账套健康检查，也不得在文案或接口上宣称账套整体健康。需要全账套体检时应另立专项。

### 9.5 查询容量保护契约

首版保持无分页，但必须提供明确的容量保护，避免单次查询退化为无界加载或超大响应。阈值是**建议值**，在 I1 实现阶段按实际测试定稿并经审核确认。

| 常量 | 含义 | 建议值 | 说明 |
| --- | --- | --- | --- |
| `MAX_LEDGER_VOUCHERS` | `date <= end` 的 ready 凭证数 | 2 000 | 教学账套单期间量级 |
| `MAX_LEDGER_LINES` | 上述凭证的全部分录行 | 20 000 | 写入端每凭证 ≤ 30 行（`MAX_ENTRY_ROWS`），约合 667 张满行凭证 |
| `MAX_LEDGER_ENTRIES` | 目标科目在范围内的明细行 | 5 000 | 单账户明细的可读上限 |
| `MAX_LEDGER_RESPONSE_BYTES` | 序列化后 UTF-8 字节 | 8 MiB | 与 `check_payload_size` 同法测量 |

设计原则：

1. **整次拒绝**：任一维度超限即 `ValidationError({"book": ...}, code="ledger_capacity_exceeded")`，消息含 `scope`（`vouchers`/`lines`/`entries`/`response`）、上限、实际值与 `end`。禁止静默截断、部分返回、跳过部分凭证后计算余额。
2. **不追加查询**：计数来自语句 4 已加载的行（`len()`），不额外发 `COUNT(*)`，成功路径与超限路径的业务 SQL 都保持 4 条（§8.2）。
3. **先于计算**：容量检查在完整性校验与余额推导之前完成；一旦超限，不排序、不累加、不构造 `entries`，也不返回任何中间结果。
4. **响应体检查最后执行**：在序列化结果上测量字节数，超限同样整次拒绝，而不是裁剪字段或缩减明细。
5. **阈值形态固定**：使用模块级常量，与 `MAX_ENTRY_ROWS`、`MAX_DRAFT_PAYLOAD_BYTES` 同一风格（`teaching/case_design.py:54`、`teaching/dynamic_vouchers.py:28`）；调整必须留评审记录，禁止按请求或环境变量动态放宽。
6. **边界包含等值**：恰好等于上限通过，只有严格大于才拒绝；测试必须覆盖等值与超限两侧（§10.6 E10、E6–E9）。
7. **错误优先级不变**：权限、快照、日期、科目错误仍先于容量错误判定（§3.3）。
8. **上限与序列化关系**：20 000 行 × `999999999999.99` = `1 999 999 999 999 980 000` 分，低于序列化上限 `10**19 − 1` 分，因此 `ledger_overflow` 在首版不可达；该不等式必须在 I1 测试中写成断言，防止日后单独调高容量而忘记溢出上限。
9. **已知限制**：容量检查发生在单语句取数之后，属于“响应与计算保护”，不能阻止驱动先物化行。极端账套仍可能先占用内存；缓解手段是写入端每凭证 30 行上限与单期间模型，若 I1 实测不足，只能通过预检查（会增加语句数，需评审）或下调阈值解决。

### 9.6 损坏数据策略

优先拒绝并给出可定位错误，禁止静默跳过异常分录或异常金额后返回“看似正确”的账簿。不自动修复数据、不写审计表、不修改 `updated_at`。若未来需要“跳过并告警”，必须另行设计并明确审计要求，不属于首版（裁决 8）。

## 十、测试与验收设计（D10）

### 10.1 公共测试数据

除非另行说明，使用：

- 期间：`2026-12-01` 至 `2026-12-31`。
- 科目：`1002` 银行存款（asset/debit）、`4001` 实收资本（equity/credit）、`6001` 主营业务收入（income/credit）、`6602` 管理费用（expense/debit）。
- 期初：`1002` 借 `1000.00`；`4001` 贷 `1000.00`。
- 有效凭证（均 `ready`）：
  - V1：12-03，`DZ-1`，借 `1002` `500.00` / 贷 `4001` `500.00`。
  - V2：12-08，`DZ-2`，借 `6602` `200.00` / 贷 `1002` `200.00`。
  - V3：12-15，`DZ-3`，借 `1002` `300.00` / 贷 `6001` `300.00`。
- 排序用例在**独立账套**（同期间、同科目表）中创建：12-20 同日两张，编号 `DZ-10` 与 `DZ-2`，避免与主数据集编号冲突（凭证编号在账套内唯一）。

编号唯一约束要求同一账套内编号不重复，草案把 `DZ-10` 同时用于 12-08 与 12-20 属于冲突，本节已修正。

### 10.2 A. 基础核算

| 编号 | 输入/步骤 | 预期与断言 |
| --- | --- | --- |
| A1 | 有期初、无凭证，查 `1002` 全期间 | `entries=[]`；`closing=opening=1000.00`；`totals=0/0`；`defaulted=true` |
| A2 | 无期初、无凭证 | 四个余额均为 `0.00`，`side=balanced` |
| A3 | 期初借 `1000.00`，查 `1002` | `opening_balance.debit=1000.00`，`net=1000.00`，`side=debit` |
| A4 | 同上，查 `4001` | `opening_balance.credit=1000.00`，`net=-1000.00`，`side=credit`，`amount=1000.00` |
| A5 | V1–V3 存在，查 `1002` 全期间 | 起始 1000；逐笔 1500→1300→1600；合计 800/200；期末 1600 |
| A6 | 余额由借转贷：期初借 100，贷方发生 300 | 期末 `net=-200.00`，`side=credit`，`amount=200.00` |
| A7 | 余额由贷转借：期初贷 100，借方发生 300 | 期末 `net=200.00`，`side=debit` |
| A8 | 精确小数：`0.10 + 0.20` | 合计 `0.30`，无浮点误差 |
| A9 | 大金额：单笔 `999999999999.99`，多笔累计超过 14 位 | 合计精确，不截断、不报 14 位错误 |
| A10 | 同一凭证同一科目两条借方 `0.10`、`0.20` | `entries` 两行，余额分别推进；不合并 |
| A11 | 范围内借贷相抵（借 100 / 贷 100） | `closing_balance={"net":"0.00","side":"balanced","amount":"0.00"}`，无 `-0.00` |

### 10.3 B. 日期与排序

| 编号 | 输入/步骤 | 预期与断言 |
| --- | --- | --- |
| B1 | 默认参数 | `range` 等于期间，`defaulted=true` |
| B2 | 12-08 至 12-15 | 起始 1500，借 300、贷 200，期末 1600（见 §5.1） |
| B3 | 12-10 至 12-10，无凭证 | 起始=1000+500−200=1300；空明细；期末 1300 |
| B4 | 12-15 单日 | 起始 1300；借 300；期末 1600 |
| B5 | 独立排序账套，12-20 同日 `DZ-10` 与 `DZ-2` | 先 `DZ-10` 后 `DZ-2`（码点序） |
| B6 | `start=12-01,end=12-31` | 含两端；不包含 12-01 之前或 12-31 之后 |
| B7 | `start=11-30` | `date_out_of_period` |
| B8 | `start=12-20,end=12-10` | `date_range_invalid` |
| B9 | `start="2026/12/01"` | `date_invalid` |

### 10.4 C. 生命周期

| 编号 | 输入/步骤 | 预期与断言 |
| --- | --- | --- |
| C1 | 仅草稿 | 不参与；余额与无凭证一致 |
| C2 | 新建 ready | 参与；按当前内容计入 |
| C3 | 修改 ready（`ready=True`） | 查询反映新金额、新 revision |
| C4 | `reopen_voucher` 后退回 | 该凭证立即从明细与余额移除；下一次查询不含 |
| C5 | 退回后重新提交 | 按最新内容重新纳入；revision 为新值 |
| C6 | 草稿放弃 | 从未生效，不影响 |
| C7 | 墓碑键重放被拒 | 墓碑不参与；账套内无新凭证 |
| C8 | 修改后再退回 | 余额回到不含该凭证的状态 |

### 10.5 D. 权限、层级与损坏数据

| 编号 | 输入/步骤 | 预期与断言 |
| --- | --- | --- |
| D1 | 其他教师查本人账套 | `PermissionDenied("无法访问该动态账套。")` |
| D2 | 学生/匿名查询 | `PermissionDenied("仅教师可以初始化及访问自有案例账套。")` |
| D3 | 跨账套科目（编码存在于另一账套） | `account_not_found` |
| D4 | 查一级父级科目 | `account_not_postable`；消息含 3B-2B |
| D5 | 三级树 A→A1→A1a，查中间节点 A1 | `account_not_postable`；查叶子 A1a 正常，`postable=true` |
| D6 | 快照含父级期初 | 叶子账数值不含父级金额；`warnings` 含 `parent_opening_balance_unallocated`，`accounts` 给出编码与借贷金额 |
| D7 | `accounts` 非列表 / `parent_code` 循环 / 科目缺 `code` | `ledger_snapshot_damaged`，消息含字段与原因 |
| D8 | 凭证引用未知科目（直接改库构造） | `ledger_damaged_voucher`，消息含凭证 ID 与 `position` |
| D9 | A 借 100、A1 借 50、A1a 借 10，A1a 另有凭证借 5；查 A1a | `opening_balance=10.00`，起始 10，期末 15；父级期初不进入 |
| D10 | 同上，查 A1a 的 `warnings` | 同一条告警同时列出 `A` 与 `A1` 两行直接期初，金额各就位，合计 `debit=150.00` |
| D11 | 反方向期初：资产类父级 A 期初贷 30，叶 A1a 借 100 | 查 A1a 起始仍 100；告警项 `net=-30.00`、`side=credit`；叶级反方向期初（贷 30）时起始 `net=-30.00`、`side=credit` |
| D12 | 父级期初净额为零：A 借 100、B 贷 100 | 两条仍进入 `warnings`，不因净额为零被抑制 |
| D13 | 无凭证账套，闭合口径 | `Σ 末级期初净额 + Σ 父级直接期初净额 == 0.00`（借贷两侧分别相等） |
| D14 | 凭证记到父级（直接改库构造） | `ledger_damaged_voucher`，消息含科目编码 |
| D15 | `account_code` 为空串 / 非字符串 | `account_code_invalid` |
| D16 | 账套缺快照（构造 `CaseContent` 缺失） | `book_snapshot_missing` |
| D17 | ready 凭证借贷不平衡（直接改库：借 100 / 贷 90） | `ledger_unbalanced_voucher`，消息含差额 `-10.00` 与凭证 ID |
| D18 | ready 凭证零分录（直接改库） | `ledger_damaged_voucher` |
| D19 | 分录两边皆空（DB 允许） | `ledger_damaged_voucher` |
| D20 | 损坏凭证在 12-25，查询 `end=12-15` | 正常返回，不因范围外损坏拒绝；同一账套查询 `end=12-31` 时拒绝 |
| D21 | 直接调用格式化内部函数并传入 `abs(cents) >= 10**19` | `ledger_overflow`，不发生截断或科学计数法 |

### 10.6 E. 并发、语句数与容量

| 编号 | 输入/步骤 | 预期与断言 |
| --- | --- | --- |
| E1 | 读取期间另一线程 `update_voucher` | 结果为更新前或更新后完整版本；无混合 |
| E2 | 读取期间另一线程 `reopen_voucher` | 要么包含该凭证（旧），要么完全不包含；无“ready 表头 + 草稿分录” |
| E3 | 两线程同时读 | 各自完整；互不影响 |
| E4 | 1 张 vs 100 张凭证 | 业务 SQL 恒为 4 条，不随凭证数增长 |
| E5 | 1000 张凭证、每张 2 行 | 合计与逐笔余额正确；耗时随行数线性，无 N+1 |
| E6 | 凭证数超过 `MAX_LEDGER_VOUCHERS`（用 `mock.patch` 下调常量构造） | `ledger_capacity_exceeded`，`scope=vouchers`；无部分结果；SQL 仍 4 条 |
| E7 | 分录行数超过 `MAX_LEDGER_LINES` | 同上，`scope=lines` |
| E8 | 目标科目明细超过 `MAX_LEDGER_ENTRIES` | 同上，`scope=entries` |
| E9 | 序列化结果超过 `MAX_LEDGER_RESPONSE_BYTES` | 同上，`scope=response`；不裁剪字段 |
| E10 | 各维度恰好等于上限 | 成功返回，不误报 |
| E11 | 超限路径 | 不进入排序与累加（以打桩断言未调用计算函数）；错误消息含 `scope`、上限、实际值 |
| E12 | 容量上界与序列化上限关系 | 断言 `MAX_LEDGER_LINES * 99999999999999 < 10**19 - 1` |

### 10.7 全量基线

以现有 **204 项** Django 测试为基线；新增测试数量由实现阶段按上表实际需要确定，不在设计阶段虚构通过数量。专项测试建议单独模块 `teaching/test_dynamic_ledgers.py`，可使用 `TransactionTestCase` 覆盖并发，损坏数据用 `QuerySet.update` 或原生 SQL 直接构造。

## 十一、计划新增或修改的文件

| 文件 | 动作 | 说明 |
| --- | --- | --- |
| `teaching/dynamic_ledgers.py` | 新增 | 唯一公开入口 `read_account_ledger`、容量常量与内部校验/计算辅助函数 |
| `teaching/test_dynamic_ledgers.py` | 新增 | §10 A–E 测试矩阵 |
| `docs/3B-2A-D1-final-design.md` | 后续归档 | 本报告审核通过并获授权后再归档；本阶段保留在独立目录 |
| `docs/3B-2A-D1-revision-log.md` | 后续归档 | 与定稿同批归档 |

不改动：`teaching/models.py`、`teaching/accounting_books.py`、`teaching/dynamic_vouchers.py`、`teaching/case_design.py`、迁移、模板、静态资源、视图与路由。

## 十二、裁决结果（原待决策事项）

| 编号 | 事项 | 裁决 | 落点 |
| --- | --- | --- | --- |
| 1 | 父级期初兼容 | 采用“末级账 + 父级期初告警 + 3B-2B 汇总闭合”，不在 3B-2A 提前实现父级汇总 | §7.2、§7.3、§10.5 |
| 2 | 同日编号排序 | 采用码点字典序，`DZ-10` 排在 `DZ-2` 之前 | §6.1、§10.3 B5 |
| 3 | 科目编码大小写 | 精确匹配，不做大小写归一 | §3.2、§7.2、§9.3 |
| 4 | `warnings` 字段 | 正常响应保留结构化告警，无告警时为 `[]` | §3.4、§6.3、§7.2 |
| 5 | 零余额方向 | `side=balanced`，中文「平」，金额 `0.00` | §3.4、§4.1、§4.5 |
| 6 | 期初原始值暴露 | 允许对外返回原始期初，仅账套所有者可见 | §3.4、§6.3 |
| 7 | 性能边界 | 首版不分页，增加容量保护契约，阈值 I1 定稿 | §9.5、§10.6 |
| 8 | 损坏数据策略 | 整次拒绝并定位错误，不静默跳过 | §9.4、§9.6、§10.5 |

残留事项（不属于本阶段可关闭范围）：

- 容量阈值最终值需在 I1 实测后审核确认。
- 非 SQLite 数据库的并发一致性仍未验证。
- 父级汇总与闭合实现属于 3B-2B。
- 定稿归档至业务仓库需另行授权。

## 十三、后续实现阶段划分（D11）

| 阶段 | 范围 | 退出条件 |
| --- | --- | --- |
| 3B-2A-I1 | 账套/快照/权限加载、科目与日期校验、单语句凭证读取、容量常量与检查骨架 | 成功路径语句数恒为 4；容量边界可复现；权限矩阵通过 |
| 3B-2A-I2 | 排序、范围起始余额、逐笔余额、合计、期末与实际方向、JSON 序列化 | A/B 组测试与手算例题通过 |
| 3B-2A-I3 | 生命周期、父级期初告警、损坏数据定位、并发与性能、容量阈值定稿 | C/D/E 组通过；无 N+1；并发无混合版本；阈值经审核 |
| 3B-2A-A | 独立验收 | 204 项基线 + 新增专项全部通过；设计契约逐项核对 |
| 3B-2A-R | 业务分支发布 | 仅业务分支快进推送；UI、master、stash 不变 |

不扩展至总账、试算平衡、财务报表或 UI 开发。父级汇总、过账、冲销、结账、历史快照另立专项。

## 十四、风险与限制

- 容量检查在单语句取数之后，属于响应与计算保护，不能阻止驱动先物化行；极端账套仍可能先占用内存。缓解依赖写入端每凭证 30 行上限与单期间模型，必要时下调阈值。
- 若把账套与快照合并为 3 条语句，必须保留 `book_snapshot_missing` 的错误区分，并同步修改 E4 断言值。
- 快照不可变仅由应用层保证，数据库无强制；读取校验是最后一道防线。
- 实时派生下，退回会立即改变本期账簿；这是教学场景的既定语义，不提供历史时点重建。
- 父级期初在首版不进入末级明细账，必须通过告警与 3B-2B 汇总闭合，不能宣称末级合计等于试算平衡。
- 仅在 SQLite 上验证过现有并发方案；PostgreSQL 等环境需在 I3 单独验证。
- 设计中的错误码、字段名与容量常量为契约草案，审核通过后实现阶段不得随意改名；阈值调整需留评审记录。
- `ledger_overflow` 在首版容量下不可达，属于防御性契约；若单独放宽容量，必须同时复核序列化上限。

## 十五、交付状态

本定稿保存于 `E:/software/kuaiji/3B-2A-design/3B-2A-D1-final-design.md`，修订记录保存于 `E:/software/kuaiji/3B-2A-design/3B-2A-D1-revision-log.md`，原始草案 `3B-2A-D1-design.md` 保持原样。

未创建或修改任何产品源码、模型、迁移、测试、页面或数据库；未推送 Gogs；业务分支保持 `12968fa`，UI 分支保持 `f5354ed`，`master` 保持 `e4d12c8`；工单 #21 保持开放；未启动 3B-2A-I1 或 UI-06；未归档至业务 Git 仓库。

等待最终设计审核。
