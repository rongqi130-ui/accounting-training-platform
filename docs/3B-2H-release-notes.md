# 3B-2H 动态账簿 HTTP 模块发布说明

**模块**：V0.3.0 第五轮业务开发 · 3B-2H 动态账簿 HTTP 接入
**发布形态**：Gogs 业务开发分支 `feature/v0.3.0-resource-center` 快进同步
**发布提交**：见文末「发布提交」一节
**发布范围声明**：本次仅发布**动态账簿 HTTP 模块**进入业务开发分支，
**不代表整个 V0.3.0 发布，也不代表生产部署**。

---

## 一、发布范围

| 编号 | 能力 | 状态 |
| --- | --- | --- |
| 1 | 动态明细账（单科目逐笔） | 已发布 |
| 2 | 动态总分类账（全科目父子拓扑汇总） | 已发布 |
| 3 | 动态试算平衡（六列合计与平衡判定） | 已发布 |
| 4 | 公共安全读取层（受保护快照读取） | 已发布 |
| 5 | 正式 HTTP 接口（三个只读端点） | 已发布 |
| 6 | 统一认证授权及错误响应 | 已发布 |
| 7 | 容量保护（快照/科目/层级/响应） | 已发布 |
| 8 | 状态码归一及身份检查顺序 | 已发布 |

---

## 二、三个正式接口

### 2.1 路由

```
GET /ledgers/books/<uuid:book_id>/account/
GET /ledgers/books/<uuid:book_id>/general/
GET /ledgers/books/<uuid:book_id>/trial-balance/
```

URLConf：`teaching/ledger_urls.py`，`app_name = "ledgers"`，挂载于
`platform_config/urls.py` 的 `path("ledgers/", include("teaching.ledger_urls"))`。
**未修改** `teaching/urls.py` 既有的无 namespace 结构。

`<uuid:book_id>` 转换器是刻意的：非法 UUID 不会进入视图，由框架返回自身 404，
避免应用层去猜测调用方是否有权看到该账套。

### 2.2 请求参数

| 参数 | 适用接口 | 规则 |
| --- | --- | --- |
| `account_code` | 仅 `account` | 必填；空串或非字符串 → `account_code_invalid`；账套内不存在 → `account_not_found`；父级科目 → `account_not_postable`（422） |
| `start_date` | `general`、`trial-balance` | 可选；缺省与空串均表示「用账套期间」；严格 ISO 日期 |
| `end_date` | `general`、`trial-balance` | 同上 |
| 未知参数 | 全部 | **忽略**，但仍计入原始查询串字节 |

**资源无关防护**（先于任何账套查询）：

- 原始查询串 ≤ **4096 字节**（未解析 `request.GET` 前先测长度）
- 已知参数单值 ≤ **256 字符**
- 已知参数不得重复（`QueryDict.getlist()` 检测）
- 违规统一 400 `invalid_parameters`

**处理顺序**（已批准的正式顺序）：

```
方法 → 身份 → 资源无关参数 → 资源授权 → 安全快照读取 → 资源相关语义 → 核算 → 响应
```

### 2.3 权限规则

- 仅授权教师可读**自有**动态账套（教师组 + `created_by` 双重归属校验）
- 匿名或会话失效 → **401 `not_authenticated`**
- 他人账套与未知账套 → **完全相同的 404 `book_not_found`**（状态、正文、响应头一致）
- 资源无关参数错误先于授权，故在自有/他人/未知账套上结果一致
- 资源相关语义（如日期越界）在授权之后校验，他人账套仍返回 404
- **学生暂不开放**动态账簿读取；学生课堂实训与自主实训的动态账簿接入另行设计

### 2.4 错误码与状态码

| HTTP | 错误码 | 语义 |
| --- | --- | --- |
| 400 | `invalid_parameters` | 查询参数错误（重复、超长、查询串过长） |
| 400 | `account_code_invalid` | 科目编码为空或非字符串 |
| 400 | `account_not_found` | 账套内不存在该科目 |
| 400 | `date_invalid` | 日期格式非法 |
| 400 | `date_out_of_period` | 日期超出账套会计期间 |
| 400 | `date_range_invalid` | 开始日期晚于结束日期 |
| 401 | `not_authenticated` | 未登录或会话失效 |
| 404 | `book_not_found` | 账套不存在或无权访问 |
| 405 | `method_not_allowed` | 方法不支持，附 `Allow: GET` |
| 422 | `account_not_postable` | 父级科目不可直接查询 |
| 422 | `ledger_capacity_exceeded` | 容量超限（8 个 scope，见下） |
| 500 | `book_snapshot_missing` | 账套缺少内容快照 |
| 500 | `ledger_snapshot_damaged` | 快照损坏或读取期间被替换 |
| 500 | `ledger_damaged_voucher` | 存在问题凭证 |
| 500 | `ledger_unbalanced_voucher` | 凭证借贷不平 |
| 500 | `ledger_overflow` | 金额超出处理范围 |
| 500 | `ledger_internal_inconsistency` | 核算闭合校验未通过 |
| 500 | `internal_error` | 未知错误的安全降级码 |
| 413 | — | 仅用于**真实请求体**超限，不用于账簿容量 |

`ledger_capacity_exceeded` 的 8 个 scope 全部映射 **422**：
`snapshot_accounts`、`snapshot_total`、`response`、`accounts`、`depth`、
`vouchers`、`lines`、`entries`。

错误结构固定为：

```json
{"error": {"code": "...", "message": "固定中文文案", "field": null, "params": null}}
```

- `field` 白名单：`book`、`account_code`、`start_date`、`end_date`、`parameters`
- `params` 按错误码白名单与类型校验（bool 不被当作 int）
- 500 类只发布最小诊断，不发布金额、凭证身份或闭合诊断
- 错误体上限 **16 KiB**，超出降级为固定最小 `internal_error`（500）

### 2.5 响应字段

**明细账**（`account`）沿用已发布的 `ledger_response_body`（保留 `default=str`）：

```json
{
  "book": {"id": "...", "period": {"start": "2026-12-01", "end": "2026-12-31"}},
  "range": {"start": "...", "end": "...", "defaulted": false},
  "account": {...},
  "entries": [...],
  "opening": {...}, "period": {...}, "closing": {...},
  "warnings": [...], "counts": {...}
}
```

**总账**（`general`）与**试算平衡**（`trial-balance`）沿用 `strict_response_body`：

```json
{
  "book": {...}, "range": {...},
  "accounts": [...]          // 或 "rows": [...]（试算平衡）
  "warnings": [...], "closure": {...}, "counts": {...}    // 总账
  "totals": {...}, "balance": {...}                       // 试算平衡
}
```

金额一律为**两位小数字符串**（整数分换算），日期与 UUID 为字符串。

### 2.6 响应与缓存

- `Content-Type: application/json; charset=utf-8`
- HTTP 层按对应序列化函数生成字节并用 `HttpResponse` 返回，**不做二次 JSON 包装**
- 成功响应上限 **8 388 608 字节**（未压缩 JSON 实体），超限返回 422 `scope=response`，
  **不返回截断账簿**
- `Cache-Control: private, no-store`，`Vary` 追加 `Cookie` 并保留既有值；不加 ETag

---

## 三、容量保护

| 常量 | 值 | 作用域 |
| --- | --- | --- |
| `MAX_GL_ACCOUNTS` | 2 000 | 总账、试算平衡、HTTP 明细账 |
| `MAX_ACCOUNT_DEPTH` | 64 | 总账、试算平衡、HTTP 明细账 |
| `MAX_ACCOUNT_NAME_CHARS` | 120 | 新账套初始化 |
| `MAX_ACCOUNT_NAME_UTF8_BYTES` | 480 | 同上（冗余防线） |
| `MAX_ACCOUNTS_STORAGE_BYTES` | 4 194 304 | 快照科目数组存储字节 |
| `MAX_SNAPSHOT_STORAGE_BYTES` | 8 388 608 | 快照五字段总存储字节 |
| `MAX_LEDGER_VOUCHERS` | 2 000 | 凭证数 |
| `MAX_LEDGER_LINES` | 20 000 | 分录行数 |
| `MAX_LEDGER_ENTRIES` | 5 000 | 仅明细账目标科目行数 |
| `MAX_GL_RESPONSE_BYTES` | 8 388 608 | 响应实体 |
| `MAX_ERROR_BODY_BYTES` | 16 384 | 错误体 |

**存储字节按数据库实际存储计算**：Django 的 `JSONField` 在 SQLite 上以
`ensure_ascii=True` 序列化，中文为 6 字节、四字节字符为 12 字节。
**不能用紧凑 UTF-8 JSON 大小替代**（四字节字符场景会低估约 62%）。

**受保护快照读取**采用安全双查询：

1. 探测：只读 `snapshot_id` 与五个字段的 `length(CAST(... AS BLOB))`，不取正文
2. 判定：科目数组超限优先于总量超限
3. 读取：同时绑定 `snapshot_id` + 已授权 `book_id` + 双容量谓词，只取符合容量的 JSON
4. 第二条未返回记录 → `ledger_snapshot_damaged`（`replaced_between_reads`），
   **不伪造字节数、不补读**

---

## 四、已关闭问题

| 编号 | 问题 | 关闭依据 |
| --- | --- | --- |
| **P1-C1** | 匿名请求的参数检查先于身份检查 | H-A-R1 修复 + A-R1-A 独立复验：旧版 14/18 → 新版 **18/18**；匿名 401 路径不解析 `request.GET`（守卫 0 次调用、`QueryDict` 0 次构造） |
| **P2-D1** | 四个守卫错误码可被伪造状态穿透 | H-A-R1 修复 + A-R1-A 独立复验：旧版 **47/48** 穿透 → 新版 **0/48**；17 个已登记码与独立预期表 **17/17** 一致 |
| P2-D2 | 2000 科目性能被误测为 8.82 ms | 勘误更正：实测 **66.87 ms**，样本为 `exact_2000_accounts_general`（200，1 410 406 字节） |
| P2-D3 | 授权失败 SQL 统计口径错误 | 勘误更正：「零条」专指 `teaching_casecontent` 上的快照 SQL；完整 HTTP 请求另有 1–2 条业务 SELECT |

---

## 五、性能参考（H-A 阶段实测，非生产保证）

| 场景 | 中位耗时 | 响应字节 |
| --- | --- | --- |
| 恰好 2 000 科目 | **66.87 ms** | 1 410 406 |
| 最大已测试合法组合（2 000 科目 + 2 000 凭证 + 20 000 行分录） | **425.84 ms** | 1 410 498 |

以上为特定硬件与 SQLite 开发库上的实测参考值，**不作为生产环境性能保证**。
2 秒是当前产品目标，不是生产服务承诺。

---

## 六、发布前置补核结论（3B-2H-R F01）

| 项 | 结论 |
| --- | --- |
| F01-A 查询字段数量 | Django `DATA_UPLOAD_MAX_NUMBER_FIELDS = 1000`。**1024 字段仅 4 095 字节**（在 4096 内），已登录返回 400，匿名返回 401。原报告「1500 字段」实为 5 999 字节，是先被总长度防线拦截，不能作为字段数量防线证据。已更正。 |
| F01-B 错误体 16 KiB | 原报告「184 字节」是**正常短响应**，未触发超限分支（20 000 字符 `reason` 投影后仍只有 184 字节）。用明确标记的测试替身真正触发超限 → **500 `internal_error`**，117 字节固定安全体，`private, no-store` 与 `Vary: Cookie` 保留。正常 422 不受影响。 |
| F01-C A01 评分与截图 | A01 班级任务**无分数**，产品契约为「提交 + 生成账簿报表 + 教师评阅」，页面只显示「已提交」。正确样本与科目对调样本的报表差异见下。原两张截图同哈希系**同一任务已提交后重新打开会回填**所致，已在本轮新目录重新截取空/已填对比图，未覆盖原图。 |
| F01-D B01 服务端保护 | 真实 HTTP 补核：支付后重复提交（同 revision）、制单员提交 `authorize`、制单员提交 `pay`、审核员提交 `pay` —— **四种越权/重复请求均未改变业务状态**，最终 `postings = 1`。 |
| F01-E 自主实训冲突 | 两类冲突已分开记录：编辑期间过期 revision → **409 `conflict`**（较新草稿未被覆盖）；已提交后迟到保存 → **409 `completed`**。编辑页可恢复最新草稿。 |
| F01-F 竞态口径 | **更正上一轮结论**：在正确同步位置（探测游标已关闭、条件查询即将执行）下，**delete 模式写入成功**，条件读取返回 **0 行**，正确拒绝。上一轮「写入被共享锁拒绝」是探针在探测 `with cursor` 块内部写入所致，**不是产品行为**。delete / WAL × 提交/不提交读事务 **四种组合结果一致**。 |

### A01 两类样本的报表差异（无分数，按真实契约）

| 报表项 | 正确样本 | 科目对调样本 |
| --- | --- | --- |
| 1001 库存现金 | 期末**借** 500.00 | 期末**贷** 500.00 |
| 1002 银行存款 | 期末借 **10 900.00** | 期末借 **11 900.00** |
| 试算平衡合计 | 借贷各 12 000.00 平衡 | 仍然平衡（金额相等，方向错） |

系统**未自动纠错**，如实反映学生作答，由教师评阅。

---

## 七、遗留风险

1. 直接构造 `method_not_allowed` 异常时，`Allow` 头依赖调用方正确提供；
   现有真实路由的唯一构造点已显式提供 `Allow: GET`。后续维护安全适配层时可统一加强。
2. 非 SQLite 后端目前**安全拒绝**（零快照 SQL），不做静默回退。未来数据库迁移另行验收。
3. `0008` 回退迁移可能丢失废弃请求键墓碑记录，回退前必须**停写、备份并验证恢复**。
4. 部署层 URI 长度限制待验证（反向代理或服务器可能早于应用层 4096 字节拒绝）。
5. 生产部署、长期并发与跨浏览器行为待验证。
6. 历史 `audit-3b2h-i1-74d1d23/probes/a10_static.py` 单项证据差异**永久如实记录**。
7. **教师正式案例版本发布尚未开发**（代码库中 `Case` 版本无创建路径）。
8. 3B-3C 正式发布路径必须**复用**名称、科目数量、深度及快照存储容量守卫。
9. Portal API 登记为后续版本事项。
10. A01 账簿报表与 B01 工作台的旧版界面留待 UI 统一阶段。

---

## 八、尚未完成的后续工作

| 项 | 状态 |
| --- | --- |
| 教师动态账套及凭证操作 HTTP 接口 | **未开发**（写入类接口，需单独设计） |
| UI-06 动态账簿工作台 | **未启动**（需先具备账套/凭证写接口与分支对齐） |
| 动态财务报表（资产负债表、利润表） | **未启动** |
| 3B-3C 案例版本正式发布 | **未开发** |
| 学生动态实训接入 | **未启动** |
| 第五次双线整合 | **未启动** |

---

## 九、发布提交

见 `3B-2H-release-evidence/3B-2H-release-report.md` 的「发布提交」一节，
其中记录最终发布提交 SHA、提交树、父提交与各产品 Blob。

**已验收产品源码**：`101da9637647e2855ae5474e41978c8f2bb3a96a`
（树 `a0d40926b8e49bb1a99cfcf9f6db2a0038845336`）。
发布提交仅在其后追加文档，**产品源码零变更**。
