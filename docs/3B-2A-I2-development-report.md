# 3B-2A-I2 开发报告：动态明细账余额计算与日期查询

- 日期：2026-12-09
- 阶段：3B-2A-I2（F00–F10）
- 业务分支：`feature/v0.3.0-resource-center`
- 开发起点：`52ad17bacc356c1f17356e0e67540ca53a8a225a`（树 `43472f9911a480dce5822252f4d4b7432f2e8a9d`）
- 代码提交：`36c1495401c79cab2b9f92ba5077760e6666678f`（树 `daac4c58e4bc66e42e2d0e51ec33cf3c884bb43e`，父 `52ad17b`）
- 报告提交：仅新增本文档，完整 SHA/树/父见证据目录 `commits.txt`
- 交付状态：I2 自测通过，等待人工审核；未进入 I3
- 证据目录：`E:/software/kuaiji/3B-2A-I2-evidence/`
- 契约依据：`docs/3B-2A-D1-final-design.md` §3.4、§3.5、§6、§10；`docs/3B-2A-D1-R2-design.md` §4.2、§7

## 一、F00 开工核查

| 项 | 实测值 |
| --- | --- |
| 分支 / HEAD | `feature/v0.3.0-resource-center` / `52ad17b` |
| HEAD 树 | `43472f9` |
| I1 源码提交 | `8e662f6`（树 `2aff892`） |
| I1 源码是否变化 | 否；`git diff 8e662f6..52ad17b` 仅 `docs/3B-2A-I1-development-report.md` |
| Gogs 业务分支 | `12968fa`（I1 与 I2 本地提交均未外推） |
| Gogs UI / master | `f5354ed` / `e4d12c8`，均未变 |
| 本地 `origin` | `E:\software\kuaiji\accounting-training-platform`（本地主仓库，非 Gogs） |
| stash | `backup/v021-original-ui-stash` = `cf7a4a0`，类型 `commit` |
| stash 三父 | `f1cff9e`（基线）、`147d377`（索引）、`2e6ee6f`（未跟踪），均为 `commit` |
| 工作区未跟踪 | `.handoff-backup-3B-1A-R1/`、`.workbuddy-ai/`、`docs/v0.3.0-round4/`，未改动 |
| 数据库隔离 | 测试使用 `file:kua_business_tests?mode=memory&cache=shared`；未读写开发库与正式库 |

Gogs 回读命令：`git ls-remote https://gogs.swut.cn/202401070931/accounting-training-platform.git`。全程未执行 `stash apply/pop/drop`、`gc`、`prune`，未推送。

### 1.1 停用账号与教师组的复核依据

- 并发读者在 `LedgerAuthorizationTests.read_during` 中重新从数据库取用户：`get_user_model().objects.get(pk=self.actor_id)`（`teaching/test_dynamic_ledgers.py:648`），不复用进程内缓存的用户对象。
- 停用用例的写入是 `get_user_model().objects.filter(pk=self.actor_id).update(is_active=False)`（`:670`），绕过实例缓存；清除教师组用例为 `self.owner.groups.clear()`（`:663`）。
- 观测结果：在途查询成功（授权在语句 1/2 已固定），下一次查询抛 `PermissionDenied`（“仅教师可以初始化及访问自有案例账套。”）。这与 I1 §7、§16.2 一致，未发现安全缺陷。

### 1.2 PROTECT 外键方向

被引用方删除时触发 `ProtectedError`，方向均为“子表外键 → 父表”：

| 子表字段 | 指向 | 行号 |
| --- | --- | --- |
| `AccountingBook.resource` | `CaseResource` | 137 |
| `AccountingBook.created_by` | 用户 | 140 |
| `CaseContent.draft` / `.version` / `.book` | `CaseResource` / `Case` / `AccountingBook` | 160 / 163 / 166 |
| `CaseAssessment.content` | `CaseContent` | 186 |
| `CaseDocumentAttachment.content` | `CaseContent` | 192 |
| `DynamicVoucher.book` | `AccountingBook` | 210 |

`test_protect_blocks_book_resource_and_snapshot_deletion` 实测删除账套、资源与快照均被阻断；`test_snapshot_json_is_not_database_immutable` 实测 JSON 字段仍可被 `update()` 直接改写，说明 PROTECT 只保证行存在性，不保证字段不可变。

## 二、实现范围

仅修改 `teaching/dynamic_ledgers.py` 与 `teaching/test_dynamic_ledgers.py`；未改模型、迁移、凭证服务、视图、路由、模板。

### 2.1 新增函数

| 函数 | 职责 |
| --- | --- |
| `ledger_direction(cents)` | 实际方向：正 `debit`、负 `credit`、零 `balanced` |
| `serialize_cents(cents)` | 带符号两位小数；`abs(cents) > 10**19-1` 时抛 `ledger_overflow` |
| `ledger_balance(cents)` | 生成 `{net, side, amount}` |
| `opening_balance(debit, credit)` | 原始期初：`debit`、`credit`、`net`、`side`、`amount` |
| `_ledger_rows(source, code)` | 目标科目行，按 `(date, number, created_at, id, position)` 内存排序 |
| `_calculate_account_ledger(source)` | 纯计算：范围起始、明细、合计、期末；无 SQL、无副作用 |
| `_read_ledger_balances(...)` | I2 内部组合入口：一次授权读取 + 纯计算；不是公开账簿服务 |

I1 既有函数（`read_ledger_source`、`check_ledger_capacity`、`check_voucher`、`money` 等）函数体未改；模块仅更新文档字符串并新增常量 `MAX_LEDGER_CENTS = 10**19 - 1`。

### 2.2 边界

- `read_ledger_source` 仍只返回已校验的原始数据；新增字段全部由 `_calculate_account_ledger` 派生。
- 未实现 `warnings`、未使用 `MAX_LEDGER_RESPONSE_BYTES`、未新增公开服务名（`read_account_ledger` 留待 I3）。
- 不使用浮点；不调用 A01 固定报表引擎；不修改传入的 `source`。

## 三、计算契约

### 3.1 期初与范围起始

- `opening_net = opening.debit_cents - opening.credit_cents`（原始期初，不随 `start_date` 变化）。
- `range_opening = opening_net + Σ(date < start 的目标科目 ready 分录净额)`。
- 开始日当天的分录属于范围发生额；父级直接期初不分摊、不进入末级（`parent_openings` 不参与计算）。

### 3.2 明细与排序

- 只保留 `account_code == 目标科目` 且 `start <= date <= end` 的分录，同一凭证同一科目的多条分录逐行保留。
- 排序键为 `(date, number, created_at, str(id), position)`，在 Python 内存完成；`DZ-10` 排在 `DZ-2` 之前。
- 每条明细字段：`voucher_id`、`voucher_number`、`voucher_date`（ISO 字符串）、`revision`、`position`、`memo`、`debit`/`credit`（未填一侧为 `null`）、`balance`。

### 3.3 逐笔与期末

- `current = previous + debit_cents - credit_cents`，初始 `previous = range_opening`。
- `totals = {debit, credit, entry_count}`；`closing = range_opening + Σdebit - Σcredit`。
- 无明细时 `closing == range_opening`；发生额为零输出 `0.00`；最后一笔余额与期末由同一 `running` 产生并经测试断言相等。
- 范围起始、逐笔余额、期末的方向各自独立计算，不受 `normal_side` 影响。

### 3.4 金额与溢出

- 复用 I1 `money()`：`money(0) == "0.00"`，不产生 `-0.00`，不使用科学计数法。
- 序列化上限 `10**19 - 1` 分；超限抛 `ValidationError({"book": ...}, code="ledger_overflow")`，`params={limit, actual}`，不截断、不舍入。
- 容量上界与序列化上限的关系由测试断言：`MAX_LEDGER_LINES * 99999999999999 < 10**19 - 1`。

### 3.5 结果结构

顶层键固定为 `book`、`account`、`range`、`opening_balance`、`range_opening_balance`、`entries`、`totals`、`closing_balance`；不含 `warnings`。`account` 含 `kind_label`（取 `ACCOUNT_TYPES`）与 `normal_side_label`（取 `DIRECTIONS`）。该结构可直接 `json.dumps`，但仍是 I2 内部结果，未对外暴露。

## 四、测试结果

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| I2 专项 | `manage.py test teaching.test_dynamic_ledgers` | **87 项通过**（45 项 I1 + 42 项新增，1.8 s） |
| 全量 | `manage.py test` | **291 项通过**（249 基线 + 42 新增，47.7 s） |
| Django check | `manage.py check` | 0 issues |
| 迁移检查 | `makemigrations --check --dry-run` | No changes detected |
| 语法 | `py_compile` 两个文件 | 通过 |
| 空白 | `git diff --check` | 通过 |

原始输出：`full-test-output.txt`、`checks.txt`。未删除、跳过或弱化既有 45 项 I1 测试与 204 项业务测试。

### 4.1 新增用例分布

| 组 | 类 | 数量 | 覆盖 |
| --- | --- | --- | --- |
| A/B 基础与精度 | `LedgerBalanceMathTests` | 7 | 方向/净额/绝对值、序列化等值与正负超限、容量乘积断言、手算例题、累计溢出、无浮点、无副作用 |
| A 基础余额 | `LedgerBalanceTests` | 11 | 空账套、零期初、贷方期初、借贷跨越、归零、正常方向与实际方向不同、五种科目标签、设计例题端到端、期初独立于范围、0.01+0.02、接近存储上限 |
| C 日期范围 | `LedgerDateRangeTests` | 9 | 默认/显式全期间、仅开始、仅结束、单日、范围内无发生额、开始日前累计、两端包含、范围后排除 |
| D 排序 | `LedgerSortingTests` | 4 | 同日 `DZ-10`/`DZ-2`、乱序创建、同凭证多分录与 position、重复调用一致 |
| E 隔离与只读 | `LedgerCalculationIsolationTests` | 6 | 同编码不同账套、目标与其他科目、父级期初不分摊、纯计算 0 SQL、组合入口 4 SELECT、数据库行不变 |
| F 生命周期 | `LedgerLifecycleTests` | 5 | 草稿排除、ready 计入、更新重算、退回移除与重新提交、放弃草稿无影响 |

## 五、实际 JSON 结果

`example.json` 由探针在隔离库生成（科目 `1002`，原始期初借方 `1000.00`，`DZ-1` 12-03 借 500、`DZ-2` 12-08 贷 200、`DZ-3` 12-15 借 300，查询 12-08 至 12-15）：

```json
{
  "input": {
    "book_id": "79200948-ec38-4141-bf4f-8098aef255cc",
    "account_code": "1002",
    "start_date": "2026-12-08",
    "end_date": "2026-12-15"
  },
  "result": {
    "book": {
      "id": "79200948-ec38-4141-bf4f-8098aef255cc",
      "period": {"start": "2026-12-01", "end": "2026-12-31"}
    },
    "account": {
      "code": "1002", "name": "借方科目", "kind": "asset", "kind_label": "资产",
      "normal_side": "debit", "normal_side_label": "借方", "postable": true
    },
    "range": {"start": "2026-12-08", "end": "2026-12-15", "defaulted": false},
    "opening_balance": {
      "debit": "1000.00", "credit": "0.00", "net": "1000.00", "side": "debit",
      "amount": "1000.00"
    },
    "range_opening_balance": {"net": "1500.00", "side": "debit", "amount": "1500.00"},
    "entries": [
      {
        "voucher_id": "fe732560-9c1d-466b-8b47-cac3280339ae",
        "voucher_number": "DZ-2", "voucher_date": "2026-12-08", "revision": 0,
        "position": 1, "memo": "动态业务凭证", "debit": null, "credit": "200.00",
        "balance": {"net": "1300.00", "side": "debit", "amount": "1300.00"}
      },
      {
        "voucher_id": "6ccd4789-b446-4062-9e22-271fd1d7840b",
        "voucher_number": "DZ-3", "voucher_date": "2026-12-15", "revision": 0,
        "position": 1, "memo": "动态业务凭证", "debit": "300.00", "credit": null,
        "balance": {"net": "1600.00", "side": "debit", "amount": "1600.00"}
      }
    ],
    "totals": {"debit": "300.00", "credit": "200.00", "entry_count": 2},
    "closing_balance": {"net": "1600.00", "side": "debit", "amount": "1600.00"}
  }
}
```

与 D1-final §3.5 手算一致：范围起始 1500.00、逐笔 1300.00/1600.00、本期借 300.00/贷 200.00、期末借 1600.00。示例中的 `revision` 为 0，是合成凭证从未修改的实际值；设计文档中的 1/2 仅为示意。

## 六、只读与零查询证据

| 检查 | 证据 |
| --- | --- |
| 纯计算 SQL | `_calculate_account_ledger` 在 `CaptureQueriesContext` 下 0 条 |
| 组合入口 SQL | `_read_ledger_balances` 恒为 4 条 SELECT，其中 1 条 `LEFT OUTER JOIN` |
| source 未被修改 | `deepcopy` 后逐字段相等（纯计算与数据库两处测试） |
| 数据库未被修改 | 计算前后 `DynamicVoucher`/`DynamicVoucherLine` 的 `values()` 完全相等 |
| 排序稳定 | 连续两次计算结果完全相等 |

`sql-log.txt` 保存了 1000 张凭证场景的 4 条实际 SQL，末条仍为 `LIMIT 22001`。

## 七、性能数据

环境：SQLite 内存测试库，Python 3.10.6，Django 5.2.20；读阶段为 I1 未改动代码，计算阶段为 I2 纯函数。计时不含 `tracemalloc`；峰值内存在独立的第三次执行中测量。

| 场景 | 读取 ms | 计算 ms | 总耗时 ms | 计算 SQL | 总 SQL | 峰值 KB | 明细条数 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 空账套 | 2.326 | 0.068 | 2.586 | 0 | 4 | 38.7 | 0 |
| 1 张凭证 | 2.355 | 0.062 | 2.651 | 0 | 4 | 39.9 | 1 |
| 100 张 | 4.270 | 0.297 | 5.032 | 0 | 4 | 488.5 | 100 |
| 1000 张 / 2000 行 | 25.103 | 2.992 | 29.537 | 0 | 4 | 4809.0 | 1000 |

结论：计算阶段无 SQL；语句数不随规模增长；计算耗时约为读取的 1/10，1000 张凭证总计 30 ms 内。上述规模不是 20000 行极限容量验收，真实容量等值与响应体验收留待 I3。

## 八、变更清单

| 文件 | 变更 | 说明 |
| --- | --- | --- |
| `teaching/dynamic_ledgers.py` | +145 / −7 | 新增计算函数、`MAX_LEDGER_CENTS` 与文档字符串；I1 函数体未改 |
| `teaching/test_dynamic_ledgers.py` | +629 / −2 | 新增 42 项用例与纯计算夹具；既有 45 项未改 |
| `docs/3B-2A-I2-development-report.md` | 新增 | 本文档 |

`git diff --shortstat 52ad17b..36c1495`：2 files changed, 774 insertions(+), 9 deletions(-)。无迁移、无模型、无服务层、无视图变更。

## 九、遗留问题与 I3 输入

1. `warnings` 未组装；父级期初告警（`parent_opening_balance_unallocated`）留待 I3，且不得改变本文任何数值。
2. `MAX_LEDGER_RESPONSE_BYTES` 仍未使用；I3 需在序列化后测量响应体并决定是否拒绝。
3. 公开服务名与入口（`read_account_ledger`）未实现；`_read_ledger_balances` 仅为内部组合，不得直接对外暴露。
4. 并发账簿版本矩阵（更新/退回/授权与计算的组合）留待 I3；I2 只验证单次读取后的纯计算。
5. 仅 SQLite 验收；PostgreSQL/MySQL 的排序规则、并发与隔离未验证。
6. 容量阈值仍为建议值，需在 I3 按响应体与更大数据量复核。
7. I2 结果已可直接 JSON 序列化，但字段集合不含 `warnings`，I3 接入时须保持字段名不变、仅向后兼容新增。

## 十、边界声明

- 未推送 Gogs；UI 分支、master、stash 保护分支未改动。
- 未新增迁移、未改模型、未改凭证生命周期服务。
- 未修改正式库与开发库；探针仅在隔离测试库运行。
- 未启动 I3、UI-06、总账、试算平衡或财务报表；工单 #21 保持开放。

## 十一、证据与哈希

证据目录 `E:/software/kuaiji/3B-2A-I2-evidence/` 包含：`probe.py`、`perf.json`、`sql-log.txt`、`example.json`、`full-test-output.txt`、`checks.txt`、`commits.txt`、`repo-blobs.txt`、本报告副本，以及 `evidence-manifest.sha256`（不含自身）。

哈希口径：`core.autocrlf=true`，仓库 blob 以 LF 存储，工作区检出可能为 CRLF；`repo-blobs.txt` 记录已提交文件的 blob 哈希，`evidence-manifest.sha256` 记录证据目录内文件的实际字节哈希，两者不混用。报告自身的哈希登记在外部清单中，不写入正文。
