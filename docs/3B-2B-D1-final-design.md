# 3B-2B-D1 动态总账及试算平衡详细设计（D1-R1 定稿）

- 日期：2026-12-10
- 设计目录：`E:/software/kuaiji/3B-2B-design/`（独立目录，不归档至业务 Git 仓库）
- 本文档为 D1 审核通过后的修订定稿，逐项落实 R01–R11 人工裁决；修订对照见 `3B-2B-D1-revision-log.md`。
- 原始 D1 文件 `3B-2B-D1-design.md`（SHA256 `eae46fe24fa2211c9f40f63056c79c25f50b2b1fa832644d47af6950a8d39788`，本轮开工核验一致）保留未动。
- 本轮性质：纯设计修订。未修改产品源码、测试、模型、迁移、视图、路由、模板；未触碰数据库；未推送 Gogs；未修改工单 #21；未启动 I1、UI-06、HTTP 接线或财务报表。

## 一、基线核对（2026-12-10 实测）

| 项目 | 值 | 结论 |
| --- | --- | --- |
| 业务本地 HEAD / 树 | `513f17034f7b66bbc98f3085a98d8011ebc4d073` / `78411bd23d6f1d080a696ddd0f13ae0f4161319b` | ✓ |
| Gogs 业务分支 | `513f170` | ✓ |
| UI 分支 | `f5354ed228bdfef038ba521b91f09b0072c7ca2a` | ✓ |
| master | `e4d12c8bce968db5e9a40a20929aae2654ae84b6` | ✓ |
| Wiki | `d54b70d071684056ccd5e08425a5418aedae235f` | ✓ |
| 明细账 Blob / 测试 Blob | `1962e8220836682b631ddc4d0c8ccef7dc011467` / `7c1243d4302b019915f956a7ca92d4e381f7013b` | ✓ |
| 既有测试 | 全量 338 项，其中明细账专项 134 项 | ✓ |
| 工单 #21 | 开放，标签「业务、开发中」，未关联里程碑，维持现状 | ✓ |

## 二、源码依据

沿用 D1 第一节全部行号清单（`dynamic_ledgers.py` 613 行函数/常量表、models、case_design、accounting_books、dynamic_vouchers、case_a01、测试结构），本轮复核无变化。关键结论：

- `read_ledger_source`（L331–387）的目标科目依赖仅三处：L343 `ledger_account` 校验、L345 `check_ledger_capacity` 的 entries 计数（L225–229）、L348–363 目标期初/父级期初选取。
- 其余（授权 L52、快照 L65、期间 L72、科目表 L83、期初 L133、日期 L161、JOIN 读取 L193、分组 L249、凭证校验 L270–322）全部与目标科目无关。
- 现有执行顺序：授权→快照→期间→科目表→期初→日期范围→**目标科目校验**→JOIN 读取→容量→分组→凭证校验。

## 三、共用读取层（R01）

### 3.1 两阶段设计

**禁止**先读取及校验全部凭证、再进行明细账目标科目校验。拆分为两个可复用内部阶段：

**阶段 A —— `load_book_context(actor, book_id, *, account_cap=None, depth_cap=None)`**

```python
def load_book_context(actor, book_id, *, account_cap=None, depth_cap=None):
    """授权与快照核算原料。返回 BookContext（见 3.3）。

    account_cap / depth_cap 仅为总账与试算平衡传入；明细账路径传 None，
    不新增任何科目或深度上限。account_cap 检查在科目树遍历之前执行
    （仅 len(snapshot.accounts)），尽早拒绝超大快照。
    """
    book = load_book(actor, book_id)              # 授权（教师组+双重归属）
    snapshot = load_snapshot(book)                # 快照存在性
    if account_cap is not None and len(snapshot.accounts) > account_cap:
        raise _capacity("accounts", account_cap, len(snapshot.accounts), period_end, label="科目数量")
    period = ledger_period(snapshot)              # 快照结构：企业与期间
    chart = ledger_chart(snapshot)                # 科目树校验（含循环/未知父级）
    if depth_cap is not None:
        depth = _chart_depth(chart[0])            # 迭代深度计算（见 5.2）
        if depth > depth_cap:
            raise _capacity("depth", depth_cap, depth, period_end, label="科目层级")
    openings, opening_debit_total, opening_credit_total = ledger_openings(snapshot, chart[0])
    return BookContext(book=book, snapshot=snapshot, period=period, chart=chart,
                       openings=openings, opening_totals=(opening_debit_total, opening_credit_total))
```

**阶段 B —— `fetch_validated_vouchers(context, resolved_range, *, entries_account=None)`**

```python
def fetch_validated_vouchers(context, resolved_range, *, entries_account=None):
    """有界凭证读取与全量校验。返回 (rows, counts, vouchers)。

    entries_account=None 时跳过目标科目 entries 计数（总账/试算平衡）；
    传入科目编码时与现 check_ledger_capacity 行为逐字段一致（明细账）。
    """
    rows = fetch_ledger_rows(context.book, resolved_range["end"])   # 单条 LEFT OUTER JOIN + 哨兵
    counts = check_ledger_capacity(rows, resolved_range, entries_account)
    vouchers = check_vouchers(group_vouchers(rows), context.chart, context.period[0])
    return rows, counts, vouchers
```

### 3.2 调用顺序与日期解析

日期范围解析（`ledger_range`）位于阶段 A 之后、阶段 B 之前：

- **明细账**：阶段 A → `ledger_range` → `ledger_account(chart, account_code)` → 阶段 B（`entries_account=account_code`）→ 目标期初/父级期初选取。**与现有 L337–363 顺序逐步一致，错误优先级不变。**
- **总账/试算平衡**：`load_book_context(..., account_cap=MAX_GL_ACCOUNTS, depth_cap=MAX_ACCOUNT_DEPTH)` → `ledger_range` → 阶段 B（`entries_account=None`）→ 自身核算。

### 3.3 数据结构

```python
@dataclasses.dataclass(frozen=True)
class BookContext:
    book: AccountingBook
    snapshot: CaseContent
    period: tuple            # (period_start, period_end)
    chart: tuple             # (accounts: {code: {code,name,kind,normal_side,parent}}, parents: set)
    openings: dict           # {code: (debit_cents, credit_cents)} 全部科目原始期初
    opening_totals: tuple    # (opening_debit_total, opening_credit_total)
```

阶段 B 输出沿用现有结构：`rows`（JOIN 行）、`counts`（rows/vouchers/lines/entries）、`vouchers`（已校验、整数分、按 position 排序）。

### 3.4 契约保持与对照测试

`read_ledger_source` 重构为「阶段 A → ledger_range → ledger_account → 阶段 B → 选取」，**签名、返回字段、异常字段、错误码、params、错误优先级、告警全部不变**。原 134 项明细账测试保持原样、零修改通过。

新旧对照测试（I1 交付，写入 `teaching/test_dynamic_general.py`）：

| # | 输入组合 | 预期（新旧一致） |
| --- | --- | --- |
| 1 | 不存在科目 + 损坏凭证 | `account_not_found`（科目校验先于凭证读取） |
| 2 | 非法科目类型 + 超容量账套 | `ledger_snapshot_damaged`（科目树校验先于 JOIN 容量） |
| 3 | 父级科目 + 损坏凭证 | `account_not_postable` |
| 4 | 日期错误 + 科目错误 | 日期错误码优先（`ledger_range` 在 `ledger_account` 之前，与现 L342–343 一致） |
| 5 | 有效科目 + 超容量且损坏凭证 | `ledger_capacity_exceeded`（容量先于凭证完整性） |
| 6 | 未授权账套 + 其他所有错误 | `PermissionDenied`（授权最先） |

### 3.5 SQL 数量

成功路径 **4 条业务 SELECT**，与旧版一致（I1 以 `CaptureQueriesContext` 实测固化）：
1. 教师组检查；2. 账套及资源归属（`owned_books` 子查询）；3. 内容快照；4. 凭证联合查询（单条 LEFT OUTER JOIN）。

总账/试算平衡不增加任何 SQL；`entries_account=None` 不改变语句数量。

## 四、全科目直接核算与试算期初口径（D03 + R02）

### 4.1 直接核算（不变）

整数分、借正贷负，每科目 8 项直接值：原始期初借/贷、范围起始净额、本期借/贷发生额、期末净额、实际方向（由净额决定，不受 normal_side 强制）、期末借/贷余额。父级无凭证分录（L302–303 已拒记父级），其直接发生额恒为 0，直接数据仅来自期初。

### 4.2 试算平衡期初口径（R02 正式确定）

**试算平衡表 `opening_debit`/`opening_credit` 表示查询范围起始余额拆分后的借方与贷方金额**，不是原始期初。原始期初保留在总账 `direct.opening` 中。

```
range_opening_net = original_opening_net + 查询开始日前全部相关有效分录净额
试算期初借方 = max(range_opening_net, 0)
试算期初贷方 = max(-range_opening_net, 0)
```

逐科目恒等式（试算平衡表内）：

```
期初借方 − 期初贷方 + 本期借方 − 本期贷方 = 期末借方 − 期末贷方
```

（由 range_opening_net + 本期借 − 本期贷 = 期末净额 直接推出，独立复算脚本逐科目断言。）

### 4.3 省略规则（R02 修订）

试算平衡省略规则以**该查询范围实际展示的六个金额**（期初借/贷、本期借/贷、期末借/贷）是否全部为零为准。原始期初非零但被开始日前分录抵销至范围起始为零的科目同样省略；原始期初为零但范围起始非零的科目正常展示。

### 4.4 无期初无发生额科目

- 总账：返回全部科目（零值行），结构完整。
- 试算平衡：按 4.3 省略，`counts.omitted_empty_accounts` 计数。

## 五、父子科目递归汇总（D04 + R03 + R04）

### 5.1 口径（R03）

| 字段 | 口径 |
| --- | --- |
| `direct.opening` | 自身原始期初借贷金额（原样保留，父级直接期初不分摊） |
| `aggregate.opening` | 自身及后代**原始期初净额累计后拆分**的借贷余额 |
| `aggregate.range_opening` | 自身及后代范围起始净额累计，再确定方向与拆分 |
| `aggregate.period` | 后代及自身的借方发生额、贷方发生额**分别**累计 |
| `aggregate.closing` | 自身及后代期末净额累计后，再拆分期末借贷余额、再定实际方向 |

**严禁**将父级直接期初分摊给末级。若需要原始期初借贷总额的对账数据，使用**全部节点直接期初值分别累计**（Σ直接期初借 / Σ直接期初贷），不得混用汇总净余额拆分值。

### 5.2 拓扑式迭代算法（R04，禁止递归）

```
输入：chart（accounts, parents）、每节点直接值
1. 父节点索引：children[p].append(c)，来自 chart 的 parent 映射
2. 子节点计数：indeg[c] = len(children[c])
3. 深度计算：先序迭代——根（parent 为 None）depth=0；
   按「父先于子」顺序 depth[c] = depth[parent]+1（父级必已处理，chart 已排除循环）
4. 待处理队列：queue = 所有 indeg==0 的节点（无子节点者）
5. 完成条件：节点出队即完成——将其 opening/range_opening/period 借贷/期末净额
   五个累计量分别加给父节点，父 indeg−1；减到 0 入队
6. 防御：队列耗尽后已处理数 < A ⇒ 存在循环（chart 校验已拒绝，此处为不可达断言）
7. 根节点闭合：Σ根节点汇总期末净额 == 0（内部闭合检查项之一）
8. 单次消费：每个节点的直接值恰好在步骤 5 中向父节点贡献一次；
   根节点汇总即其自身累计值，无任何节点被重复消费
```

汇总方向：借贷发生额分别累计；净额累计后**再**计算实际方向（父级方向由汇总净额决定）。

### 5.3 复杂度（如实列出；记号：A 科目数、V 凭证数、L 实际分录总数、D 最大层级深度）

| 环节 | 复杂度 | 说明 |
| --- | --- | --- |
| 现有 `ledger_chart` 科目表校验 | **O(A·D)**（最坏） | L122–129 逐节点回溯父链检测循环，每节点路径长 ≤ D+1；**不宣称 O(A)**。本轮不修改该函数；I1 如需记忆化优化属产品源码变更，须走实施阶段单独评估 |
| 层级处理（子索引+深度+indeg） | O(A) | 每节点常数工作 |
| 拓扑汇总 | O(A) | 每节点入队出队一次、向父贡献一次 |
| 输出排序 | O(A log A) | 按科目编码排序（确定性） |
| 凭证读取+校验 | O(rows + L)，rows ≤ 22001 | JOIN 有界；校验逐行 |
| 总计 | O(A·D + A log A + rows + L) | 无递归帧，深度仅受 MAX_ACCOUNT_DEPTH 约束 |

### 5.4 必覆盖场景

单根树、多根树、三级及更深、父仔同期初、多级父直接期初、父子方向相反、父级汇总净额为零、未知父级与循环引用（chart 拒绝，汇总层断言不可达）。全部并入测试矩阵 C 组。

## 六、总分类账接口（D05 + R05）

### 6.1 服务入口（名称保留）

```python
read_general_ledger(actor, book_id, *, start_date=None, end_date=None)
```

首版展示粒度：**全科目期间汇总**（每科目直接值+汇总值），逐笔明细继续由 3B-2A 提供；不实现分日期汇总、页面、导出、`hierarchy_view`。

### 6.2 响应契约（R05）

- 树结构表达：`parent_code`（根为 null）、`depth`（根为 0）、`postable`（末级 true）。
- 每科目 `direct` 与 `aggregate` 各含 `opening`（debit/credit/net/side）、`range_opening`（net/side/amount）、`period`（debit/credit）、`closing`（net/side/debit/credit）。
- `warnings`：保留字段，首版成功时恒为 `[]`。明细账既有父级告警（`parent_opening_balance_unallocated` 及消息文本）**保持不变**——总账中父级期初已计入核算，不再输出该告警。
- `closure`：同批数据自检块（见第十一节）。
- `counts` 字段：`accounts`（科目总数）、`vouchers`（纳入凭证数）、`lines`（真实分录行数）、`rows`（JOIN 读取行数，含占位行）。
- 序列化（新接口严格契约）：`json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":"))` 后 UTF-8 编码；结果中所有金额为两位小数字符串、日期为 ISO 字符串、UUID 为字符串——**不使用 `default=str`**。**已发布明细账的序列化行为（`ledger_response_body` 含 `default=str`）不做任何修改。**

### 6.3 完整 JSON 示例

见第九节示例 01（三级树总账）、04（父级余额抵消）、05a（空账套）。

## 七、试算平衡接口（D06 + R02 + R05）

### 7.1 服务入口（名称保留）

```python
read_trial_balance(actor, book_id, *, start_date=None, end_date=None)
```

### 7.2 统计基础

**全部科目自身直接核算值，每个节点只参与一次**（含存在直接期初的父级科目）。父级汇总数据不进入试算平衡（首版无 `hierarchy_view`），绝不计入总合计。

### 7.3 响应契约

- `rows`：标准八列（code、name、opening_debit、opening_credit、period_debit、period_credit、closing_debit、closing_credit），期初两列为**范围起始余额拆分**（R02）。
- `totals`：六列合计。
- `balance`：期初/本期/期末三项**独立**返回 `balanced` 与 `difference`。
- `counts`：`total_accounts`（全部科目数）、`listed_accounts`（实际返回数）、`omitted_empty_accounts`（省略数），且 `listed_accounts + omitted_empty_accounts = total_accounts`（验证脚本已断言）；另含 `vouchers`、`lines`。
- `warnings`：保留，首版成功时 `[]`。
- 序列化与 6.2 相同的严格契约。

### 7.4 净额闭合与借贷余额总额不得混淆

- 净额闭合：根节点递归汇总净额之和 = 0。
- 借贷余额总额：直接值口径的期末借合计 = 期末贷合计（含父级直接期初行）。
- 父级下借贷相互抵消后，根汇总口径的借贷规模可与直接口径不同（案例 Z：直接口径借 100.00=贷 100.00，根汇总口径借 60.00=贷 60.00）。两口径净额均闭合，**规模不同，不得混淆**；直接口径用于试算平衡合计，汇总口径仅用于层级展示（后续页面阶段），二者字段归属唯一。

### 7.5 完整 JSON 示例与手算

见第九节示例 02（全期间）、03（部分范围）、05b（空账套）及第十节手算复算。

## 八、日期与凭证生命周期（D08，不变）

- 复用 3B-2A 已审核日期契约：默认全期间、部分范围、单日；含 `defaulted`；`date_invalid`/`date_out_of_period`/`date_range_invalid`。
- 开始日及结束日均包含；开始日前发生额进入范围起始余额。
- 仅纳入当前 `ready` 凭证；修改/退回（`reopen_voucher`）/重新提交后下一次查询实时重算（无缓存、无持久化）。
- 不增加持久化过账、冲销、结账或历史时间点快照。
- 跨科目凭证修改闭合测试并入 F 组（修改→两表同步变化→三项平衡与不变量仍成立→差额恰为凭证变化量）。
## 九、完整 JSON 示例（R06）

以下 8 个文档为服务将实际输出的**紧凑序列化原文**（严格契约产物），已由 `d1r1-json-examples.py` 逐一 `json.loads` 验证解析通过、往返一致、金额两位小数格式、UUID v4 格式，并与复算脚本合计一致（输出见 `d1r1-json-verify-output.json`）。无注释、无占位金额、无省略号、无空壳 aggregate。

### 示例 01 · 三级树总分类账（全期间，5427 字节）

```json
{"book":{"id":"3f2b8c1e-9d4a-4f6b-8c2e-1a5d7e9b0c34","period":{"start":"2026-12-01","end":"2026-12-31"}},"range":{"start":"2026-12-01","end":"2026-12-31","defaulted":true},"accounts":[{"code":"1000","name":"资产","kind":"asset","kind_label":"资产","normal_side":"debit","normal_side_label":"借方","parent_code":null,"depth":0,"postable":false,"direct":{"opening":{"debit":"100.00","credit":"0.00","net":"100.00","side":"debit"},"range_opening":{"net":"100.00","side":"debit","amount":"100.00"},"period":{"debit":"0.00","credit":"0.00"},"closing":{"net":"100.00","side":"debit","debit":"100.00","credit":"0.00"}},"aggregate":{"opening":{"debit":"160.00","credit":"0.00","net":"160.00","side":"debit"},"range_opening":{"net":"160.00","side":"debit","amount":"160.00"},"period":{"debit":"100.00","credit":"20.00"},"closing":{"net":"240.00","side":"debit","debit":"240.00","credit":"0.00"}}},{"code":"1001","name":"流动资产","kind":"asset","kind_label":"资产","normal_side":"debit","normal_side_label":"借方","parent_code":"1000","depth":1,"postable":false,"direct":{"opening":{"debit":"50.00","credit":"0.00","net":"50.00","side":"debit"},"range_opening":{"net":"50.00","side":"debit","amount":"50.00"},"period":{"debit":"0.00","credit":"0.00"},"closing":{"net":"50.00","side":"debit","debit":"50.00","credit":"0.00"}},"aggregate":{"opening":{"debit":"60.00","credit":"0.00","net":"60.00","side":"debit"},"range_opening":{"net":"60.00","side":"debit","amount":"60.00"},"period":{"debit":"100.00","credit":"20.00"},"closing":{"net":"140.00","side":"debit","debit":"140.00","credit":"0.00"}}},{"code":"1002","name":"银行存款","kind":"asset","kind_label":"资产","normal_side":"debit","normal_side_label":"借方","parent_code":"1001","depth":2,"postable":true,"direct":{"opening":{"debit":"10.00","credit":"0.00","net":"10.00","side":"debit"},"range_opening":{"net":"10.00","side":"debit","amount":"10.00"},"period":{"debit":"100.00","credit":"20.00"},"closing":{"net":"90.00","side":"debit","debit":"90.00","credit":"0.00"}},"aggregate":{"opening":{"debit":"10.00","credit":"0.00","net":"10.00","side":"debit"},"range_opening":{"net":"10.00","side":"debit","amount":"10.00"},"period":{"debit":"100.00","credit":"20.00"},"closing":{"net":"90.00","side":"debit","debit":"90.00","credit":"0.00"}}},{"code":"2000","name":"负债","kind":"liability","kind_label":"负债","normal_side":"credit","normal_side_label":"贷方","parent_code":null,"depth":0,"postable":false,"direct":{"opening":{"debit":"0.00","credit":"0.00","net":"0.00","side":"balanced"},"range_opening":{"net":"0.00","side":"balanced","amount":"0.00"},"period":{"debit":"0.00","credit":"0.00"},"closing":{"net":"0.00","side":"balanced","debit":"0.00","credit":"0.00"}},"aggregate":{"opening":{"debit":"0.00","credit":"0.00","net":"0.00","side":"balanced"},"range_opening":{"net":"0.00","side":"balanced","amount":"0.00"},"period":{"debit":"20.00","credit":"0.00"},"closing":{"net":"20.00","side":"debit","debit":"20.00","credit":"0.00"}}},{"code":"2202","name":"应付账款","kind":"liability","kind_label":"负债","normal_side":"credit","normal_side_label":"贷方","parent_code":"2000","depth":1,"postable":true,"direct":{"opening":{"debit":"0.00","credit":"0.00","net":"0.00","side":"balanced"},"range_opening":{"net":"0.00","side":"balanced","amount":"0.00"},"period":{"debit":"20.00","credit":"0.00"},"closing":{"net":"20.00","side":"debit","debit":"20.00","credit":"0.00"}},"aggregate":{"opening":{"debit":"0.00","credit":"0.00","net":"0.00","side":"balanced"},"range_opening":{"net":"0.00","side":"balanced","amount":"0.00"},"period":{"debit":"20.00","credit":"0.00"},"closing":{"net":"20.00","side":"debit","debit":"20.00","credit":"0.00"}}},{"code":"4000","name":"所有者权益","kind":"equity","kind_label":"所有者权益","normal_side":"credit","normal_side_label":"贷方","parent_code":null,"depth":0,"postable":false,"direct":{"opening":{"debit":"0.00","credit":"0.00","net":"0.00","side":"balanced"},"range_opening":{"net":"0.00","side":"balanced","amount":"0.00"},"period":{"debit":"0.00","credit":"0.00"},"closing":{"net":"0.00","side":"balanced","debit":"0.00","credit":"0.00"}},"aggregate":{"opening":{"debit":"0.00","credit":"160.00","net":"-160.00","side":"credit"},"range_opening":{"net":"-160.00","side":"credit","amount":"160.00"},"period":{"debit":"0.00","credit":"100.00"},"closing":{"net":"-260.00","side":"credit","debit":"0.00","credit":"260.00"}}},{"code":"4001","name":"实收资本","kind":"equity","kind_label":"所有者权益","normal_side":"credit","normal_side_label":"贷方","parent_code":"4000","depth":1,"postable":true,"direct":{"opening":{"debit":"0.00","credit":"160.00","net":"-160.00","side":"credit"},"range_opening":{"net":"-160.00","side":"credit","amount":"160.00"},"period":{"debit":"0.00","credit":"100.00"},"closing":{"net":"-260.00","side":"credit","debit":"0.00","credit":"260.00"}},"aggregate":{"opening":{"debit":"0.00","credit":"160.00","net":"-160.00","side":"credit"},"range_opening":{"net":"-160.00","side":"credit","amount":"160.00"},"period":{"debit":"0.00","credit":"100.00"},"closing":{"net":"-260.00","side":"credit","debit":"0.00","credit":"260.00"}}}],"warnings":[],"closure":{"opening_balanced":true,"period_balanced":true,"closing_balanced":true,"leaf_plus_parent_openings_net":"0.00","root_aggregate_net_sum":"0.00"},"counts":{"accounts":7,"vouchers":2,"lines":4,"rows":4}}
```

### 示例 02 · 三级树试算平衡（全期间，1510 字节）

```json
{"book":{"id":"3f2b8c1e-9d4a-4f6b-8c2e-1a5d7e9b0c34","period":{"start":"2026-12-01","end":"2026-12-31"}},"range":{"start":"2026-12-01","end":"2026-12-31","defaulted":true},"rows":[{"code":"1000","name":"资产","opening_debit":"100.00","opening_credit":"0.00","period_debit":"0.00","period_credit":"0.00","closing_debit":"100.00","closing_credit":"0.00"},{"code":"1001","name":"流动资产","opening_debit":"50.00","opening_credit":"0.00","period_debit":"0.00","period_credit":"0.00","closing_debit":"50.00","closing_credit":"0.00"},{"code":"1002","name":"银行存款","opening_debit":"10.00","opening_credit":"0.00","period_debit":"100.00","period_credit":"20.00","closing_debit":"90.00","closing_credit":"0.00"},{"code":"2202","name":"应付账款","opening_debit":"0.00","opening_credit":"0.00","period_debit":"20.00","period_credit":"0.00","closing_debit":"20.00","closing_credit":"0.00"},{"code":"4001","name":"实收资本","opening_debit":"0.00","opening_credit":"160.00","period_debit":"0.00","period_credit":"100.00","closing_debit":"0.00","closing_credit":"260.00"}],"warnings":[],"totals":{"opening_debit":"160.00","opening_credit":"160.00","period_debit":"120.00","period_credit":"120.00","closing_debit":"260.00","closing_credit":"260.00"},"balance":{"opening":{"balanced":true,"difference":"0.00"},"period":{"balanced":true,"difference":"0.00"},"closing":{"balanced":true,"difference":"0.00"}},"counts":{"total_accounts":7,"listed_accounts":5,"omitted_empty_accounts":2,"vouchers":2,"lines":4}}
```

### 示例 03 · 试算平衡（部分范围 2026-12-10 ~ 12-31，1506 字节）

```json
{"book":{"id":"3f2b8c1e-9d4a-4f6b-8c2e-1a5d7e9b0c34","period":{"start":"2026-12-01","end":"2026-12-31"}},"range":{"start":"2026-12-10","end":"2026-12-31","defaulted":false},"rows":[{"code":"1000","name":"资产","opening_debit":"100.00","opening_credit":"0.00","period_debit":"0.00","period_credit":"0.00","closing_debit":"100.00","closing_credit":"0.00"},{"code":"1001","name":"流动资产","opening_debit":"50.00","opening_credit":"0.00","period_debit":"0.00","period_credit":"0.00","closing_debit":"50.00","closing_credit":"0.00"},{"code":"1002","name":"银行存款","opening_debit":"110.00","opening_credit":"0.00","period_debit":"0.00","period_credit":"20.00","closing_debit":"90.00","closing_credit":"0.00"},{"code":"2202","name":"应付账款","opening_debit":"0.00","opening_credit":"0.00","period_debit":"20.00","period_credit":"0.00","closing_debit":"20.00","closing_credit":"0.00"},{"code":"4001","name":"实收资本","opening_debit":"0.00","opening_credit":"260.00","period_debit":"0.00","period_credit":"0.00","closing_debit":"0.00","closing_credit":"260.00"}],"warnings":[],"totals":{"opening_debit":"260.00","opening_credit":"260.00","period_debit":"20.00","period_credit":"20.00","closing_debit":"260.00","closing_credit":"260.00"},"balance":{"opening":{"balanced":true,"difference":"0.00"},"period":{"balanced":true,"difference":"0.00"},"closing":{"balanced":true,"difference":"0.00"}},"counts":{"total_accounts":7,"listed_accounts":5,"omitted_empty_accounts":2,"vouchers":2,"lines":4}}
```

说明：1002 期初借 110.00 = 原始期初 10.00 + 开始日前 DZ-001 借方 100.00；4001 期初贷 260.00 = 原始 160.00 + 开始日前贷方 100.00。原始期初仅存于总账 `direct.opening`。

### 示例 04 · 父级余额抵消案例（总账，3243 字节）

```json
{"book":{"id":"3f2b8c1e-9d4a-4f6b-8c2e-1a5d7e9b0c34","period":{"start":"2026-12-01","end":"2026-12-31"}},"range":{"start":"2026-12-01","end":"2026-12-31","defaulted":true},"accounts":[{"code":"A","name":"总分类资产","kind":"asset","kind_label":"资产","normal_side":"debit","normal_side_label":"借方","parent_code":null,"depth":0,"postable":false,"direct":{"opening":{"debit":"0.00","credit":"0.00","net":"0.00","side":"balanced"},"range_opening":{"net":"0.00","side":"balanced","amount":"0.00"},"period":{"debit":"0.00","credit":"0.00"},"closing":{"net":"0.00","side":"balanced","debit":"0.00","credit":"0.00"}},"aggregate":{"opening":{"debit":"60.00","credit":"0.00","net":"60.00","side":"debit"},"range_opening":{"net":"60.00","side":"debit","amount":"60.00"},"period":{"debit":"0.00","credit":"0.00"},"closing":{"net":"60.00","side":"debit","debit":"60.00","credit":"0.00"}}},{"code":"L1","name":"末级一","kind":"asset","kind_label":"资产","normal_side":"debit","normal_side_label":"借方","parent_code":"A","depth":1,"postable":true,"direct":{"opening":{"debit":"100.00","credit":"0.00","net":"100.00","side":"debit"},"range_opening":{"net":"100.00","side":"debit","amount":"100.00"},"period":{"debit":"0.00","credit":"0.00"},"closing":{"net":"100.00","side":"debit","debit":"100.00","credit":"0.00"}},"aggregate":{"opening":{"debit":"100.00","credit":"0.00","net":"100.00","side":"debit"},"range_opening":{"net":"100.00","side":"debit","amount":"100.00"},"period":{"debit":"0.00","credit":"0.00"},"closing":{"net":"100.00","side":"debit","debit":"100.00","credit":"0.00"}}},{"code":"L2","name":"末级二","kind":"asset","kind_label":"资产","normal_side":"debit","normal_side_label":"借方","parent_code":"A","depth":1,"postable":true,"direct":{"opening":{"debit":"0.00","credit":"40.00","net":"-40.00","side":"credit"},"range_opening":{"net":"-40.00","side":"credit","amount":"40.00"},"period":{"debit":"0.00","credit":"0.00"},"closing":{"net":"-40.00","side":"credit","debit":"0.00","credit":"40.00"}},"aggregate":{"opening":{"debit":"0.00","credit":"40.00","net":"-40.00","side":"credit"},"range_opening":{"net":"-40.00","side":"credit","amount":"40.00"},"period":{"debit":"0.00","credit":"0.00"},"closing":{"net":"-40.00","side":"credit","debit":"0.00","credit":"40.00"}}},{"code":"R2","name":"另一根节点","kind":"liability","kind_label":"负债","normal_side":"credit","normal_side_label":"贷方","parent_code":null,"depth":0,"postable":true,"direct":{"opening":{"debit":"0.00","credit":"60.00","net":"-60.00","side":"credit"},"range_opening":{"net":"-60.00","side":"credit","amount":"60.00"},"period":{"debit":"0.00","credit":"0.00"},"closing":{"net":"-60.00","side":"credit","debit":"0.00","credit":"60.00"}},"aggregate":{"opening":{"debit":"0.00","credit":"60.00","net":"-60.00","side":"credit"},"range_opening":{"net":"-60.00","side":"credit","amount":"60.00"},"period":{"debit":"0.00","credit":"0.00"},"closing":{"net":"-60.00","side":"credit","debit":"0.00","credit":"60.00"}}}],"warnings":[],"closure":{"opening_balanced":true,"period_balanced":true,"closing_balanced":true,"leaf_plus_parent_openings_net":"0.00","root_aggregate_net_sum":"0.00"},"counts":{"accounts":4,"vouchers":0,"lines":0,"rows":0}}
```

说明：全体直接余额口径借 100.00 = 贷（40.00+60.00）100.00；根节点汇总口径 A 借 60.00、R2 贷 60.00。两口径净额均闭合、规模不同。

### 示例 05a · 空账套总分类账（1832 字节）

```json
{"book":{"id":"3f2b8c1e-9d4a-4f6b-8c2e-1a5d7e9b0c34","period":{"start":"2026-12-01","end":"2026-12-31"}},"range":{"start":"2026-12-01","end":"2026-12-31","defaulted":true},"accounts":[{"code":"1002","name":"银行存款","kind":"asset","kind_label":"资产","normal_side":"debit","normal_side_label":"借方","parent_code":null,"depth":0,"postable":true,"direct":{"opening":{"debit":"0.00","credit":"0.00","net":"0.00","side":"balanced"},"range_opening":{"net":"0.00","side":"balanced","amount":"0.00"},"period":{"debit":"0.00","credit":"0.00"},"closing":{"net":"0.00","side":"balanced","debit":"0.00","credit":"0.00"}},"aggregate":{"opening":{"debit":"0.00","credit":"0.00","net":"0.00","side":"balanced"},"range_opening":{"net":"0.00","side":"balanced","amount":"0.00"},"period":{"debit":"0.00","credit":"0.00"},"closing":{"net":"0.00","side":"balanced","debit":"0.00","credit":"0.00"}}},{"code":"4001","name":"实收资本","kind":"equity","kind_label":"所有者权益","normal_side":"credit","normal_side_label":"贷方","parent_code":null,"depth":0,"postable":true,"direct":{"opening":{"debit":"0.00","credit":"0.00","net":"0.00","side":"balanced"},"range_opening":{"net":"0.00","side":"balanced","amount":"0.00"},"period":{"debit":"0.00","credit":"0.00"},"closing":{"net":"0.00","side":"balanced","debit":"0.00","credit":"0.00"}},"aggregate":{"opening":{"debit":"0.00","credit":"0.00","net":"0.00","side":"balanced"},"range_opening":{"net":"0.00","side":"balanced","amount":"0.00"},"period":{"debit":"0.00","credit":"0.00"},"closing":{"net":"0.00","side":"balanced","debit":"0.00","credit":"0.00"}}}],"warnings":[],"closure":{"opening_balanced":true,"period_balanced":true,"closing_balanced":true,"leaf_plus_parent_openings_net":"0.00","root_aggregate_net_sum":"0.00"},"counts":{"accounts":2,"vouchers":0,"lines":0,"rows":0}}
```

### 示例 05b · 空账套试算平衡（601 字节，全零科目全部省略）

```json
{"book":{"id":"3f2b8c1e-9d4a-4f6b-8c2e-1a5d7e9b0c34","period":{"start":"2026-12-01","end":"2026-12-31"}},"range":{"start":"2026-12-01","end":"2026-12-31","defaulted":true},"rows":[],"warnings":[],"totals":{"opening_debit":"0.00","opening_credit":"0.00","period_debit":"0.00","period_credit":"0.00","closing_debit":"0.00","closing_credit":"0.00"},"balance":{"opening":{"balanced":true,"difference":"0.00"},"period":{"balanced":true,"difference":"0.00"},"closing":{"balanced":true,"difference":"0.00"}},"counts":{"total_accounts":2,"listed_accounts":0,"omitted_empty_accounts":2,"vouchers":0,"lines":0}}
```

### 示例 06 · 结构化容量错误（248 字节）

```json
{"error":{"field":"book","code":"ledger_capacity_exceeded","message":"科目数量 2001 超过上限 2000（end=2026-12-31）。","params":{"scope":"accounts","limit":2000,"actual":2001,"end":"2026-12-31","truncated":false,"label":"科目数量"}}}
```

### 示例 07 · 内部闭合失败错误（455 字节）

```json
{"error":{"field":"book","code":"ledger_internal_inconsistency","message":"试算平衡内部闭合检查失败：期末借方合计与期末贷方合计差额 0.01。","params":{"scope":"trial_balance","check":"closing_balance","expected_debit":"260.00","expected_credit":"259.99","difference":"0.01","failed_checks":["closing_balance","node_identity:1002"],"note":"正常数据不可达；防御性断言，整次拒绝，不返回调整后的结果"}}}
```

错误响应为设计期契约示意：实现沿用项目 `error(field, message, code, params)` 构造的字段级 `ValidationError`，上表为其结构化投影（field/code/message/params）。
## 十、手算案例与复算核验（R02 修正 + R06）

复算脚本 `d1r1-recalc.py`（独立整数分实现，不 import 产品代码）全部断言通过，输出 `d1r1-recalc-output.json`。

### 10.1 主案例（保留原三级树）

科目树 1000→1001→1002、2000→2202、4000→4001；期初：1000 借 100.00、1001 借 50.00、1002 借 10.00、4001 贷 160.00（借 160 = 贷 160）。凭证：DZ-001（12-05）借 1002 100.00/贷 4001 100.00；DZ-002（12-20）借 2202 20.00/贷 1002 20.00。

**全期间（无开始日前分录，范围起始=原始期初，数字与原 D1 一致）**：期初借贷各 160.00，本期各 120.00，期末各 260.00。

**部分范围 12-10 ~ 12-31（R02 修正）**：DZ-001 早于起始进入范围起始。

| 科目 | 期初借 | 期初贷 | 本期借 | 本期贷 | 期末借 | 期末贷 |
| --- | --- | --- | --- | --- | --- | --- |
| 1000 | 100.00 | — | — | — | 100.00 | — |
| 1001 | 50.00 | — | — | — | 50.00 | — |
| 1002 | **110.00** | — | — | 20.00 | 90.00 | — |
| 2202 | — | — | 20.00 | — | 20.00 | — |
| 4001 | — | **260.00** | — | — | — | 260.00 |
| 合计 | **260.00** | **260.00** | **20.00** | **20.00** | **260.00** | **260.00** |

范围期初借贷各 260.00，本期各 20.00，期末各 260.00（与任务书修正数字一致，脚本断言通过）。1002 范围起始净额 = 10.00 + 100.00 = 110.00。

递归汇总（全期间净额）：1002 +90.00；1001 = 50+90 = **+140.00**；1000 = 100+140 = **+240.00**；2202 +20.00；2000 = **+20.00**；4001 −260.00；4000 = **−260.00**。根汇总净额和 = 240+20−260 = 0 ✓。

### 10.2 新增案例 X：原始期初为零但范围期初非零

科目 A、B；凭证 12-02 借 A 50.00/贷 B 50.00；查询 12-10 起。A 原始期初净额 0.00，范围起始净额 **+50.00**，试算平衡展示期初借 50.00、期末借 50.00（脚本断言通过）。

### 10.3 新增案例 Y：原始期初非零但范围内六个金额均为零

科目 C 期初借 80.00（由 E 期初贷 80.00 平衡）；凭证 12-05 贷 C 80.00/借 D 80.00（早于查询起始 12-10）。C 的范围起始净额 = 80.00 − 80.00 = 0，六个展示金额全为零，**按新省略规则被省略**（`omitted_empty_accounts=1`）；D 原始期初为零但范围期初借 80.00，正常展示（脚本断言通过）。

### 10.4 新增案例 Z（R03）：两种口径对比

父级 A 下末级 L1 借 100.00、L2 贷 40.00；另一根节点 R2 直接贷 60.00（期初实现，期初借 100 = 贷 40+60）。

- 全体直接余额口径：借 100.00 = 贷 100.00 ✓
- 根节点汇总余额口径：A 汇总净额 +60.00（借 60.00）、R2 −60.00（贷 60.00），借 60.00 = 贷 60.00 ✓
- 两口径净额均闭合，**借贷总规模不同（100.00 vs 60.00）**，不得混淆（脚本断言通过，JSON 见示例 04）。

## 十一、交叉核对不变量与内部闭合（D07 + R08）

### 11.1 交叉核对不变量（同一批凭证数据）

对任意末级科目及相同日期范围：
1. 明细账原始期初 = 总账 `direct.opening`（debit/credit 逐分）。
2. 明细账范围起始净额 = 总账 `direct.range_opening.net`。
3. 明细账本期借/贷发生额 = 总账 `direct.period.debit/credit`。
4. 明细账期末净额 = 总账 `direct.closing.net`。
5. 全账套末级净余额之和 + 全部父级直接期初净额之和 = 0。
6. 根节点递归汇总净额之和 = 0。

核对 1–4 必须在同一隔离库、无并发写入窗口内执行，或直接对同一 source 双算（推荐）；**跨请求比较不是产品保证**（总账与试算平衡分别调用可能观察不同凭证版本，见第十三节）。同一请求内部所有科目必须使用同一批数据（单次 `load_book_context` + 单次阶段 B）。

### 11.2 内部闭合检查（不得只比较总净额）

每次总账/试算平衡请求在组装响应前执行全部四项：

1. **逐节点恒等式**：每科目 `范围起始净 + 本期借 − 本期贷 = 期末净`，且期末借贷拆分与净额方向一致。
2. **根节点汇总发生额一致**：Σ根节点 `aggregate.period.debit` = Σ根节点 `aggregate.period.credit` = 全部直接发生额借/贷合计；根汇总净额和 = 0。
3. **直接核算借贷总额平衡**：Σ直接期初借 = Σ直接期初贷；Σ直接期末借 = Σ直接期末贷；Σ本期借 = Σ本期贷。
4. **单次消费**：拓扑处理计数 == 科目数（无节点遗漏、无重复消费）；父级直接期初恰一次进入其自身 aggregate。

任一失败 → `ledger_internal_inconsistency` 整次拒绝（field=book，params 见示例 07：`scope`、`check`、`expected_debit/credit` 或差额、`difference`、`failed_checks` 列表、`note`）。**不返回经过调整或补造金额的结果。**

## 十二、权限、异常三分类（D09，不变）

- 权限：沿用 `load_book` → `ready_books` → `owned_books` 双重归属 + 教师组；新接口不新增权限路径。
- 异常三分类：输入数据损坏（复用既有错误码，整次拒绝）/ 内部闭合失败（新增 `ledger_internal_inconsistency`，防御断言）/ 正常结果。
- 禁止通过调整余额、补造分录、四舍五入使试算平衡。

## 十三、错误优先级矩阵（R08）

### 13.1 明细账（完全保持现有优先级）

授权 → 快照结构（期间/科目表/期初）→ 日期范围 → 目标科目 → 凭证容量（rows/vouchers/lines/entries）→ 凭证完整性 → 金额序列化 → 响应容量 → 父级告警（不拒绝）。

### 13.2 总账与试算平衡（新契约，精确顺序）

| 序 | 检查 | 错误码 |
| --- | --- | --- |
| 1 | 权限 | `PermissionDenied` |
| 2 | 快照结构（企业资料/会计期间） | `book_snapshot_missing` / `ledger_snapshot_damaged` |
| 3 | **科目容量**（len(accounts)，早于层级遍历） | `ledger_capacity_exceeded`（scope=accounts） |
| 4 | 科目树（编码/类型/方向/父级/循环） | `ledger_snapshot_damaged` |
| 5 | **层级容量**（深度 ≤ 64） | `ledger_capacity_exceeded`（scope=depth） |
| 6 | 期初（引用/重复/单边/整体平衡） | `ledger_snapshot_damaged` |
| 7 | 日期（含 `date_invalid`、越界、倒挂） | `date_invalid` / `date_out_of_period` / `date_range_invalid` |
| 8 | 凭证与分录容量（rows/vouchers/lines，含截断判定） | `ledger_capacity_exceeded`（scope=lines/vouchers） |
| 9 | 凭证完整性（表头/行数/位置/科目/单边/凭证平衡） | `ledger_damaged_voucher` / `ledger_unbalanced_voucher` |
| 10 | 内部核算闭合（11.2 四项） | `ledger_internal_inconsistency` |
| 11 | 金额序列化（10^19−1 上限） | `ledger_overflow` |
| 12 | 响应容量 | `ledger_capacity_exceeded`（scope=response） |

**设计取舍**：科目容量（3）与层级容量（5）属 O(1)/O(A) 廉价检查，先于科目树深层校验与凭证完整性（9）执行，可避免对超限快照做昂贵逐行校验；此为有意取舍，如实记录。既有明细账优先级完全不变（其不传容量参数，3/5 两行不适用）。

### 13.3 容量 scope 与 params（R07）

| scope | params | 触发 |
| --- | --- | --- |
| `accounts` | limit=2000, actual=科目数, end, truncated=false, label=科目数量 | len(snapshot.accounts) 超限 |
| `depth` | limit=64, actual=最大深度, end, truncated=false, label=科目层级 | 深度 65 超限（根为 0） |
| `lines`/`vouchers` | 既有语义不变 | JOIN 容量 |
| `response` | 既有语义不变（label=响应体） | 总账/试算平衡用 `MAX_GL_RESPONSE_BYTES` |

## 十四、容量及性能（D10 + R07）

### 14.1 常量

继续复用：`MAX_LEDGER_VOUCHERS=2000`、`MAX_LEDGER_LINES=20000`、`MAX_JOIN_ROWS=22000`（读 22001）。

建议新增（**暂定，I3 性能审核后最终确认**）：`MAX_GL_ACCOUNTS=2000`、`MAX_ACCOUNT_DEPTH=64`（根节点深度 0，最大允许 64，65 超限）、`MAX_GL_RESPONSE_BYTES=8*1024*1024`。

- 科目数量检查尽可能早于昂贵的层级遍历（优先级 3 先于 4/5）。
- 新上限**只作用于总账及试算平衡**；既有明细账不新增科目或深度上限。
- 不向全账套服务套用 5000 条单科目明细限制（`MAX_LEDGER_ENTRIES` 语义不变）。

### 14.2 有界性如实声明（R07）

- 快照 JSON 在检查科目前**已被 ORM 完整加载**——科目数检查限制的是核算规模，不限制加载前内存。
- 响应字节限制在**组装完成后**生效，组装期峰值内存不受该常量约束。
- JOIN 读取有界（哨兵），但快照读取无分页。
- **不得宣称所有输入读取均已完全有界**；如需快照级硬上限，属案例编辑器/账套初始化侧的既有边界，另行评估。

### 14.3 复杂度与性能验收矩阵

复杂度见 5.3（如实含 `ledger_chart` 的 O(A·D)）。I3 执行性能验收：

| 场景 | 规模 | 目标（待 I3 实测确认） |
| --- | --- | --- |
| 典型小账套 | 20 科目/50 凭证/200 行 | 总账+试算平衡 < 100 ms |
| 容量边界凭证 | 2000 凭证/20000 行 | 读取+核算 < 2 s，响应 < 8 MiB |
| 大科目树 | 2000 科目/深度 10 | 汇总 < 50 ms |
| 深树防御 | 深度 65 | 整次拒绝，scope=depth |
| 科目数防御 | 2001 科目 | 整次拒绝，scope=accounts |
| 响应上限 | 构造超限 | 拒绝，scope=response |

## 十五、验收测试矩阵（D11，更新）

| 组 | 用例要点 | 判定标准 |
| --- | --- | --- |
| A 全科目余额 | 6 类科目期初+发生；无期初无发生科目（总账零行/试算平衡省略+计数） | 与手算逐分相等 |
| B 日期范围 | 默认/部分/单日/开始日前发生额入范围起始/含边界；**范围期初拆分口径**（案例 X/Y） | 与 `_calculate_account_ledger` 同科目一致；X/Y 断言通过 |
| C 父子汇总 | 5.4 全部场景；防重复累计（改末级仅祖先链 aggregate 变）；拓扑单次消费 | aggregate 逐项等于手算；案例 Z 两口径数字精确 |
| D 三类平衡 | 正常三项 balanced；内部闭合注入验证 `ledger_internal_inconsistency` 可达 | 正常数据恒真；注入路径错误码与 params 正确 |
| E 交叉核对 | 不变量 1–6，同批数据 | 全部成立 |
| F 凭证生命周期 | ready→修改→重算；reopen/重提；draft 不入表；跨科目修改闭合 | 两表同步、平衡仍立、差额恰为变化量 |
| G 权限隔离 | 非教师/他人/不存在账套 | PermissionDenied，零泄漏 |
| H 损坏与优先级 | 13.2 矩阵逐级注入 + 3.4 六项新旧对照 | 错误码与顺序精确匹配 |
| I 精度与溢出 | 整数分边界、`serialize_cents`、合计溢出 | `ledger_overflow` 行为不变 |
| J 并发一致性 | 总账读取与写入并发；单请求同批数据 | 请求内闭合恒成立；JOIN 快照不撕裂 |
| K SQL 数量与真实容量 | 成功路径 SQL=4（CaptureQueriesContext）；2000/20000/2000 科目/深度 64-65/响应上限逐项边界 | 通过或按 13.2 拒绝 |
| L 全量回归 | 338 项既有测试零修改通过（含明细账 134 项）；`check`、`makemigrations --check`、`git diff --check` | 全部通过 |

手算完整案例即第十节（主案例 + X/Y/Z），作为 A/B/C/D/E 组判定基准；JSON 示例 01–07 作为契约快照基准。

## 十六、分阶段实施计划（D12 + R10 调整）

| 阶段 | 范围 | 涉及文件 | 风险 | 退出条件 |
| --- | --- | --- | --- | --- |
| **3B-2B-I1** | 共用读取层（阶段 A/B）提取、科目容量与深度保护、全科目直接核算、直接核算恒等式、既有明细账兼容回归 | `teaching/dynamic_ledgers.py`、新建 `teaching/test_dynamic_general.py` | 重构破坏明细账契约 | 338 项零修改通过；6 项新旧对照通过；SQL=4；直接核算恒等式单测通过；**不提前实现依赖 I2 汇总结果的根节点断言**；无迁移 |
| **3B-2B-I2** | 迭代层级汇总、根节点闭合、完整总分类账服务及其响应容量保护 | 同上 | 汇总重复累计/方向错误 | C 组通过；总账 JSON 与示例 01/04/05a 一致；**对外完整服务具备全部必要错误及容量保护（不留待 I3）**；accounts/depth/response 三类拒绝路径通过 |
| **3B-2B-I3** | 试算平衡服务、三类平衡、完整响应契约、综合生命周期与并发测试、真实容量及性能验收 | 同上 | 统计基础混淆；平衡误报；性能不达标 | D/E/F/J/K 组通过；示例 02/03/05b/06/07 一致；案例 Z 精确；性能矩阵达标或提交阈值修订；三个新常量最终确认 |
| **3B-2B-A** | 整体独立验收（外部审计目录、隔离库、交叉核对+并发+真实容量） | 独立目录 | — | 审计通过，阻塞缺陷 0 |
| **3B-2B-R** | 正式发布（文档归档、快进推送、工单 #21 评论、Wiki） | `docs/` | — | 双通道回读一致；master/UI 分支不动 |

每阶段独立提交、独立证据目录。**本轮不启动 I1。**

## 十七、文件组织（R11）

- 共用读取层继续位于 `teaching/dynamic_ledgers.py`。
- 总账及试算平衡首版允许在该模块内实现。
- 新建专项测试文件 `teaching/test_dynamic_general.py`；不向既有明细账测试文件追加大量新业务测试。
- 若后续模块职责过重，单独提交拆分方案供审核。
- **本轮不实际修改上述任何文件。**

## 十八、技术债与数据库边界（R09）

- **保留已证实风险**：SQLite ORM 量化掩盖原始三位小数（S1 补核结论：Django SQLite `DecimalField` 转换器 `quantize(0.01)`；正常写入路径有服务层 `decimal_value` 防线；直接改库异常被部分掩盖）。3B-2B 核算基于 ORM 读取值，继承该边界。
- **更正 D1 表述**：原 D1 称 PostgreSQL `numeric(14,2)` 可「直接保证原始输入精度」——该表述不准确。**数据库存储精度约束（numeric(14,2) 的存储舍入行为）与拒绝超精度输入（应用层校验）属于不同的验证事项**；具体数据库行为待独立实测，本轮不宣称任何结论。
- 不新增数据库约束、触发器或迁移。
- 保留既有边界：入口授权、单条 JOIN 一致性、跨语句全局快照未承诺；总账与试算平衡分别调用可能观察不同凭证版本；同一请求内部所有科目必须使用同一批数据。
- 保留技术债：`default=str` 序列化类型检查（仅明细账既有行为，新接口已用严格契约）、实际响应字节 HTTP 接线、非 SQLite 兼容性。

## 十九、裁决状态清单

| 原 D1 待裁决事项 | D1-R1 状态 |
| --- | --- |
| 1. `MAX_GL_ACCOUNTS`/`MAX_ACCOUNT_DEPTH`/`MAX_GL_RESPONSE_BYTES` 取值 | **已暂定采纳** 2000/64/8 MiB；I3 性能审核后最终确认 |
| 2. 试算平衡零科目行策略 | **已确定**：按查询范围六个展示金额全零省略 + `omitted_empty_accounts` 计数（R02） |
| 3. `hierarchy_view` 是否首版提供 | **已确定**：不新增（R05） |
| 4. 测试文件组织 | **已确定**：新建 `teaching/test_dynamic_general.py`（R11） |
| 5. 共用读取层文件位置 | **已确定**：留在 `dynamic_ledgers.py`；过重时单独提交拆分方案（R11） |
| 6. 工单 #21 里程碑 | **维持现状**（未关联里程碑，本轮不修改工单） |
| 新增：`ledger_chart` O(A·D) 是否优化 | 留待 I1 实施阶段单独评估（本轮不修改产品源码） |

## 二十、禁止事项遵守声明

本轮只修改独立设计文档及其验证证据。未修改产品源码、现有测试、模型、迁移、视图、路由或模板；未修改正式及开发数据库；未归档设计至业务 Git 仓库；未推送 Gogs；未修改工单 #21；未启动 I1、UI-06、HTTP 接线或财务报表。原始 D1 文件与 D1 证据清单保留未动。
