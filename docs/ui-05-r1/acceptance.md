# UI-05-R1 凭证工作台交互与金额展示专项修复

- 日期：2026-12-08
- 分支：`feature/v0.3.0-ui`
- 共同整合基线：`e123c4e587235af094158d6b6fee50471ed0ff10`
- UI-05 功能提交：`a7c91a02ebe6d34bcce116a19b6b2c2855c57961`
- UI-05 独立验收提交：`ebf0cb941d4fe3b4883de68cad570f586d8c537e`（本轮修复起点 HEAD）
- 自动化基线：162 项
- 关联工单：#45（UI-05 专项，本轮追加 R1 记录，保持开放待复验）、#26、#27
- 独立审计证据目录（未改动）：`E:/software/kuaiji/audit-ui-05-ebf0cb9/`
- 本轮证据目录：`E:/software/kuaiji/ui05r1-evidence/`（随提交复制到 `docs/ui-05-r1/`）

## 1. 原始问题

独立验收报告在 `ebf0cb9` 上给出三条阻断项，本轮逐条修复并复验。

| 编号 | 原始问题 | 复现位置 |
| --- | --- | --- |
| D1 | 摘要框、金额框内按 Enter 触发的是「保存」而不是「提交」 | 两个 A01 入口（`/practice/<id>/edit/`、`/tasks/<id>/vouchers/`） |
| D2 | 页内合计在空白态显示 `0.00 / 0.00 / 0.00` 并标注为已平衡，非法金额被静默计入 0 | 同上 |
| D3 | 金额解析用 `Number()` + `toFixed(2)`，与服务端 `DecimalField` 契约不一致（千分位、负数、零、三位小数、超范围） | 同上 |
| D4 | 审计清单中 `visual-practice-1366-blank.png` 与 `-filled.png`、`visual-practice-390-blank.png` 与 `-filled.png` 两组 SHA256 完全相同 | `audit-ui-05-ebf0cb9/evidence/source/` |

### 1.1 D1 根因

UI-05 为把「保存」降为次要操作，在模板里把保存按钮移到了提交按钮之前。HTML 的隐式提交取表单中第一个 `type=submit` 的按钮，因此 Enter 由原来的「提交并评分」变成「保存进度并返回」。修复方式是把提交按钮放回 DOM 首位，视觉层级改由 CSS 表达，不引入任何键盘监听。

### 1.2 D2/D3 根因

改造前的展示层脚本（`a7c91a0` 版本）：

```js
const text = (field?.value || "").replace(/[\s,]/g, "");   // 千分位被当成合法输入
const value = Number(text);                                 // 二进制浮点
const money = (value) => value.toFixed(2);                  // 三位小数被静默舍入
...
debitTotal += debit ?? 0;                                   // 非法金额静默转 0
node.dataset.state = difference < 0.005 ? "balanced" : "unbalanced";  // 空白态也是 balanced
```

后果：空白表单显示「借方合计 0.00 贷方合计 0.00 差额 0.00」且状态为已平衡；`0`、`-600`、`600.255`、`1,234.50` 都被当成正常金额；`100000000` 在页内显示平衡而服务端拒绝。

### 1.3 D4 根因

审计采集脚本 `probe.mjs` 第 669–683 行用 `fillRows(REFERENCE_ROWS)` 直接对 `.value` 赋值且未派发 `input` 事件，而 UI-05 的展示层只在 `input` 事件上重算，于是「已填」截图与「空白」截图渲染结果完全相同；390px 视口下整页截图高度被截断使问题更明显。本轮用真实键盘输入（`Input.insertText`）重采，空白与已填两组截图 SHA256 全部不同。

## 2. 修复前后对照

| 场景 | 修复前（`a7c91a0`） | 修复后 |
| --- | --- | --- |
| 摘要框 Enter | 提交 `action=save` | 提交 `action=submit` |
| 金额框 Enter | 提交 `action=save` | 提交 `action=submit` |
| 聚焦「保存进度并返回」按 Enter | `action=save` | `action=save`（不变） |
| 聚焦「提交并评分」按 Enter | `action=submit` | `action=submit`（不变） |
| DOM 按钮顺序 | `save, submit` | `submit, save`（与 `e123c4e` 一致） |
| 视觉主次 | 保存在前、主色在提交 | 提交在前且为主色，保存为次要按钮 |
| 空白态合计 | `0.00 / 0.00 / 0.00`，状态 `balanced` | `— / — / —`，状态 `empty`，提示「尚未填写金额。」 |
| 非法金额 | 计入 0，合计显示 `0.00` 并标为已平衡 | 合计 `—`，状态 `invalid`，提示「存在无效金额，合计暂不可用。」 |
| `0` / `-600` | 判为借贷平衡 | 判为范围错误「金额须在 0.01 至 99,999,999.99 之间」 |
| `600.255` | 舍入为 `600.25` 并判平衡 | 判为「小数位超出两位」，不做舍入 |
| `1,234.50` | 去掉逗号后当 1234.50 | 判为「金额格式有误」（与服务端一致） |
| `1e3` / `1_000` / 全角 `６００` / `+600` / `.5` / `600.` | 部分支持，行为不一致 | 与服务端逐条一致 |
| 单笔不平但总差额为 0 | 显示差额 `0.00` 且标为已平衡 | 状态 `offset`，提示「整体差额为 0，但仍有未平衡的分录。」 |

## 3. 修改文件

| 文件 | 说明 |
| --- | --- |
| `practice/templates/practice/edit.html` | 提交按钮移回 DOM 首位，保存按钮置后；合计初值改为 `—` 占位并新增提示节点；脚注改为「按两位小数精确计算」 |
| `basic_accounting/templates/basic_accounting/edit.html` | 同上（按钮为「提交凭证并生成报表」在前、「保存草稿」在后） |
| `basic_accounting/templates/basic_accounting/voucher_workspace.js` | 金额解析按服务端契约重写（整数分值），新增 7 种分录状态与 6 种合计状态、提示节点渲染、`aria-invalid` 维护 |
| `basic_accounting/templates/basic_accounting/voucher_workspace.css` | 新增状态色（部分填写、格式/小数位/范围错误、不平、抵消）与提示样式、错误边框 |

未修改：任何 `.py`、模型、迁移、评分逻辑、权限、`autosave.js`、`voucher_fields.html`、`styles.css`、`dashboard.css`、业务工作树 `v030-resource-center`、`master`、正式数据库。改动合计 `4 files changed, 276 insertions(+), 55 deletions(-)`。

## 4. 金额解析与计算方案

### 4.1 服务端契约（实测 29 条）

用 `VoucherForm` 直接喂原始字符串，结果见 `evidence/backend-contract.json`（17 条合法 / 12 条非法）：

| 类别 | 输入 | 服务端结论 |
| --- | --- | --- |
| 空 | `""` | 合法（`None`，表示未填写） |
| 纯空白 | `" "` | 非法「输入一个数字。」 |
| 整数/两位小数 | `600`、`600.25`、`0.10`、`12.3`、`0.01` | 合法 |
| 零/负数 | `0`、`0.00`、`-600` | 非法「请输入大于 0 的金额。」 |
| 非法字符 | `abc`、`1,234.50`、`6 00` | 非法「输入一个数字。」 |
| 小数位 | `600.255`、`600.250`、`0.005` | 非法「确认小数不超过 2 位.」 |
| 科学计数 | `1e3`、`1.5e2`、`1e-2` | 合法（1000 / 150 / 0.01） |
| 下划线 | `1_000` | 合法（1000） |
| 符号与空白 | `+600`、`" 600 "`、`600.`、`.5` | 合法 |
| 全角 | `６００` | 合法（600） |
| 上限 | `99999999.99` 合法；`100000000`、`1e15` 非法 | `max_digits=10, decimal_places=2` |

### 4.2 展示层解析

`parseAmount(raw)` 只做一次字符串规整（全角数字转半角），然后按与 `DecimalValidator` 等价的规则判定：

```js
const AMOUNT_PATTERN =
  /^([+-]?)(?:(\d(?:_?\d)*)(?:\.(\d(?:_?\d)*)?)?|\.(\d(?:_?\d)*))(?:[eE]([+-]?\d+))?$/;
// 有效数字位数 > 10 → range；小数点前位数 > 8 → range；小数位 > 2 → scale
// 分 = 有效数字 × 10^(2 + 指数 − 小数位)，全程整数运算
```

要点：

1. **整数分值**：解析结果统一折算为「分」，合计与差额全部在整数域内加减，`0.10 + 0.20` 精确等于 `0.30`，不经过二进制浮点。
2. **不做舍入**：三位及以上小数直接判 `scale` 错误，不调用 `toFixed`。
3. **不做静默转 0**：解析失败的输入既不进入合计，也不会让合计显示 `0.00`；合计显示 `—` 并给出提示。
4. **区分「未填写」与「非法」**：空字符串为 `empty`；纯空白按服务端口径判 `format` 错误。
5. **只读**：展示层不写字段值、不新增派生字段、不拦截提交、不参与自动保存。真实提交载荷键集合与修复前完全一致（自主实训 17 项、班级任务 18 项，见 `evidence/visual.json` 的 `payload` 段）。

### 4.3 状态机

分录级 7 种：`empty`（借贷未填写）、`partial`（仅填借方/贷方 X）、`format`（金额格式有误）、`scale`（小数位超出两位）、`range`（金额须在 0.01 至 99,999,999.99 之间）、`unbalanced`（差额 X）、`balanced`（借贷平衡 X）。

合计级 6 种：`invalid`（存在无效金额）、`empty`（尚未填写）、`incomplete`（尚有 N 笔未填写完整）、`unbalanced`（借贷合计不相等）、`offset`（整体差额为 0 但仍有未平衡分录）、`balanced`。

只有合计级 `balanced` 才显示 `0.00` 且不出现提示；其余任何状态都不会显示为「已完成平衡校验」。

## 5. Enter 行为验证（三树对照）

三份代码树、两套数据库副本、独立端口，真实 Chrome 逐项派发按键与鼠标事件：

| 树 | 提交 | DOM 顺序 | 摘要框 Enter | 金额框 Enter | 聚焦保存 Enter | 聚焦提交 Enter | 鼠标保存 | 鼠标提交 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 基线 `e123c4e` | `tree-baseline` | `submit, save` | `submit` | `submit` | `save` | `submit` | `save` | `submit` |
| 缺陷 `a7c91a0` | `tree-defect` | `save, submit` | **`save`** | **`save`** | `save` | `submit` | `save` | `submit` |
| 修复 `ebf0cb9`+本轮 | 工作树 | `submit, save` | `submit` | `submit` | `save` | `submit` | `save` | `submit` |

- 两个入口（自主实训、班级任务）结果一致。
- Tab 焦点顺序三棵树完全相同：`memo → debit_account → debit_amount → credit_account → credit_amount → 下一笔 memo`，说明按钮回位没有改变键盘路径。
- 视觉主次由 CSS 表达：提交按钮 `wb-button--primary` 在左，保存按钮为次要样式在右，与基线的主次关系一致。
- 未使用全局 `keydown` 监听、未模拟点击、未修改 `autosave.js`、未改后端视图。校验失败后的行为与自动保存锁定期间的行为均与基线一致（自动保存锁定时表单 `inert`/`disabled`，Enter 不产生提交）。

## 6. 专项与全量回归

| 项目 | 命令/脚本 | 结果 |
| --- | --- | --- |
| 金额专项（Node） | `node scripts/amounts.test.js` | **20/20 通过**（含与服务端 29 条判定逐条比对） |
| 服务端契约实测 | `scripts/backend_contract.py` | 29 条，17 合法 / 12 非法 |
| Enter 三树对照 | `scripts/enter.py` | 3 树 × 2 入口 × 6 场景全部符合预期 |
| 三视口视觉与金额态 | `scripts/visual.py` | 2 入口 × 3 视口 × 5 状态 + 抵消态，**32 张截图，0 失败** |
| 自动保存八态 | `scripts/autosave.py` | **16 项断言全通过**，15 张截图 |
| B01 分岗流程 | `scripts/b01.py` | **15 项断言全通过**，11 张截图 |
| 逐像素回归 | `scripts/regress.py` | 13 个页面 **全部 0 像素差异**，`meta` 一致 |
| 全量自动化 | `Dev.ps1 -Lane UI -Action Test` | Found 162 test(s)，Ran 162 tests in 45.074s，**OK** |
| Django 检查 | `manage.py check` | System check identified no issues (0 silenced) |
| 迁移一致性 | `makemigrations --check --dry-run` | No changes detected |
| JS 语法 | `node --check voucher_workspace.js` | 通过 |
| 空白检查 | `git diff --check` | 通过 |

### 6.1 三视口视觉（1920×1080 / 1366×768 / 390×844）

每个视口采集空白、已填、长摘要、非法金额、键盘焦点五种状态，另在 1366 下采集抵消态：

- 横向溢出 `overflow=0`；无元素越界（`clipped`/`overflowing` 均为空）；控件可见数 = 控件总数（15/15）。
- 已填态合计 `3100.00 / 3100.00 / 0.00`，状态 `balanced`；空白态 `— / — / —`，状态 `empty`；非法态 `— / — / —`，状态 `invalid`。
- 键盘焦点环命中 `:focus-visible`，`outline: 2px solid`，与 UI-05 的焦点样式一致（程序化 `.focus()` 不产生焦点环，因此用真实 Tab 键进入）。
- 抵消态：三笔分别为「差额 100.00」「差额 100.00」「借贷平衡 50.00」，合计差额 `0.00` 但状态为 `offset`，提示「整体差额为 0，但仍有未平衡的分录。」

### 6.2 金额专项 20 项

覆盖：全部为空、仅借方、仅贷方、整数、两位小数、`0.10/0.20` 精确比较、零金额、负金额、非法字符、三位小数、科学计数、千分位与首尾空白、最大合法金额、超范围、整体抵消、恢复后重算、全空不显示 `0.00`、三笔完全平衡、**非法金额时合计显示不可用**、与服务端逐条判定一致。

第 19 项为本轮新增断言：`summarize([row("abc",""), row("","")])` 与 `summarize([row("600","600"), row("600.255","600")])` 的 `debitText`/`creditText`/`diffText` 必须全部为 `—`。

### 6.3 自动保存八态（真实 Chrome）

| 状态 | 构造方式 | 断言 |
| --- | --- | --- |
| `saved` | 初始加载 | 状态 `saved`，无重试按钮 |
| `dirty` | 输入摘要 | 立即变为 `dirty` |
| `saving` | CDP 注入 3s 网络延迟后输入 | 防抖 1.5s 后观测到 `saving`，文案「正在保存草稿…」 |
| `saved`（保存成功） | 延迟恢复 | 版本 13 → 14 递增 |
| `invalid` | 借方金额 `600.255` | 服务端 400，状态 `invalid`，出现「重试保存」 |
| `failed` | `Network.setBlockedURLs` 阻断 `*autosave*` | 状态 `failed`，出现「重试保存」 |
| 重试 | 解除阻断后点击「重试保存」 | 回到 `saved` |
| `conflict` | 两个标签页同账套，先甲后乙 | 乙页状态 `conflict`，出现「加载服务器草稿」 |
| `recovery`（冲突后） | 点击「加载服务器草稿」 | 进入 `recovery`，列出 1 项差异，出现「用本机草稿继续 / 保留服务器草稿 / 对比差异」 |
| `recovery`（版本落后） | 阻断保存写入本机草稿 → 另一标签页写服务器 → 重载 | 状态 `recovery`，表单 `disabled`，差异 1 项 |
| 恢复路径一 | 点击「用本机草稿继续」 | 内容生效、状态回 `saved`、表单解禁 |
| 恢复路径二 | 点击「保留服务器草稿」 | 显示服务器内容，本机草稿键清零（1 → 0） |
| `completed` | 另一标签页提交后，本页继续输入 | 状态 `completed`，文案「这份实训已完成…」，出现「在新标签页查看正式结果」 |
| 完成后再打开 | 重访编辑地址 | 重定向 `/practice/<id>/result/`，页面无 `#draft-status` |

UI-05 验收时遗留的「`completed` 未单独截图」在本轮补齐。

### 6.4 B01 分岗流程（真实 Chrome，15 项）

分配岗位 → 制单提交 → 出纳提前付款被拒 → 审核退回（缺附件说明）→ 制单沿用上次申请补充说明重提 → 审核通过 → 出纳登记回执 `B01-02` → 重复确认不产生第二笔 → 教师评阅通过。

- 账务结果：应付账款借 `1200.00`、余额 `0.00`；银行存款贷 `1200.00`、余额 `3800.00`。
- 交接记录 6 条，含动作、操作者、时间、阶段与退回理由。
- 岗位分配区显示 `demo_student01 / demo_student02 / demo_student03`，与教师分配一致。

### 6.5 逐像素回归（13 页）

学生端 10 页（工作台、自主实训首页/目录/历史/错题/错题详情/评分结果、任务详情、B01 任务、B01 分岗工作台）+ 教师端 3 页（教学工作台、班级详情、评分测试页），基线树与修复树同源库副本，**全部 0 像素差异**，`meta` 信息一致，单 `h1`、无横向溢出。

> 说明：像素回归前把修复库 `state-fix` 还原为与基线同源的副本（`md5 65a048b5…`），否则浏览器实测产生的账套与任务状态会让两棵树渲染不同内容。带测试数据的库已备份到 `env/state-fix.db.with-testdata.bak`（仓库外）。

## 7. 截图证据

| 目录 | 张数 | 内容 |
| --- | --- | --- |
| `shots/f04/` | 32 | 两入口 × 三视口 × 空白/已填/长摘要/非法/焦点 + 1366 抵消态 |
| `shots/autosave/` | 15 | 八态、冲突、两条恢复路径、完成后提示 |
| `shots/b01/` | 11 | 分配前/后、待审核、出纳提前、退回、重提、通过、付款、重复确认、教师评阅 |
| `shots/regress-*.png` | 26 | 13 个页面在基线树与修复树上的成对截图（像素比对用） |
| `shots/enter-*.png` | 6 | 三棵树 × 两个入口的 Enter 结果截图 |

### 7.1 D4 修正结果（空白 vs 已填 SHA256）

| 截图 | SHA256 |
| --- | --- |
| `visual-practice-1366-blank.png` | `0051eb8ade3b23bd00c08018e9b8432df9bda04f3b7e6a1e1c8a1aeb9dfab9aa` |
| `visual-practice-1366-filled.png` | `3750cd0585f2125220756b3a9732ac07549ea11b8153a9be0a168112ce6bd2db` |
| `visual-practice-390-blank.png` | `f9805154bf0cac2b94483c11b9ddf04ac3f5dee9170f8c3885d705dce4b421ee` |
| `visual-practice-390-filled.png` | `2ab73cbb6b74d940f4b1beeef50d5cdfa5ea8388be85fed41add0d344328d35f` |
| `visual-task-1366-blank.png` | `5ed3f1370ce16d26f0f2d425c23f1325b2add463c9578c814765065f3aad6942` |
| `visual-task-1366-filled.png` | `ebeef5662680794ab521d4ed491f2fc70a55674813aaec72893366f812a2bc29` |
| `visual-task-390-blank.png` | `33acaf4c7e73bf850a7f3f0fad843b98c28f75fc3a572a7a0a282abf0965f309` |
| `visual-task-390-filled.png` | `5ed1d23a418433e8fb21ad0d5e709d655ebee02f8eea3148d40205c086dd3317` |

四组「空白/已填」SHA256 全部不同，且已填截图经人工目视确认：金额为 `600.00 / 2000.00 / 500.00`、徽标为「借贷平衡」、合计 `3100.00 / 3100.00 / 0.00`。

### 7.2 SHA256 清单

完整清单见 `docs/ui-05-r1/SHA256SUMS.txt`（97 个文件：`evidence/*.json` 7 个、截图 90 张，`sha256sum -c` 全部 OK）。原始审计证据 `E:/software/kuaiji/audit-ui-05-ebf0cb9/` 全程只读，未覆盖、未删除、未重命名。

## 8. 未验证事项

1. **班级任务入口的金额控件是 `type=number`**：`forms.DecimalField` 的默认控件在 DOM 层就会丢弃 `abc`、`1,234.50`、全角数字等输入，而自主实训入口在视图里改成了 `TextInput(inputmode=decimal)`。展示层按字段实际值计算，两者都正确，但两个入口「能输入什么」不一致。本轮按约定不改 Python，建议业务线统一控件类型。
2. **浏览器覆盖**：仅桌面 Chrome（`--headless=new`）1920/1366/390 三视口；未验证 Firefox、Safari、真实触屏设备、非 SQLite 数据库。
3. **网络异常构造**：`failed` 状态用 CDP 阻断请求与注入延迟构造，未在真实弱网/断网环境复测。
4. **自动保存的并发边界**：`recovery` 依赖 Web Locks 与 `localStorage`，在禁用存储或隐私模式下未复测（UI-05 已覆盖「本机存储不可用」文案，本轮未重跑该分支）。
5. **`offset` 态只做展示**：页内判定与正式校验仍以服务端为准，提交时由 `VoucherForm.clean()` 与评分引擎裁决，展示层不参与。
6. **B01 依赖隔离库的既有发布**：`B01 v1` 发布（任务 #7，第 1 组）为隔离库既有数据，脚本仅在运行前把该任务复位为「未提交、无练习记录」，未新建发布、未改班级结构。

## 9. 交付

- 修复提交：`b4d4debdc4f1db126777ecbc857a5a530a8a9c2e`（`fix(accounting): restore Enter submit and exact amount display`），仅本地提交，**未推送**。
- 证据与报告提交：本目录（`docs/ui-05-r1/`），紧随修复提交。
- 工单：#45 追加 R1 复验记录，标签「UI」+「待验收」，保持开放；关联 #26、#27。
- Wiki：`Development-Log.md`、`Test-Acceptance.md` 追加本轮条目。
- 未启动 UI-06，未执行第四次双线整合，未合并 `master`，未改动业务工作树与正式库。
