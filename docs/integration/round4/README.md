# V0.3.0 第四次双线整合 · 文档归档说明

本目录是第四次双线整合（业务线 `0b90ba8` × UI 线 `6f4c341`）的验收文档归档，
归档提交为已验收整合提交 `222c13e1a6ac1020311c351f6afabed771aab973` 的文档后继。

归档采用**复制**方式，原始报告与证据保留在外部证据目录原位置，未移动、未改写。

## 一、归档文件与外部证据目录对应关系

| 归档文件 | 外部原始位置 |
| --- | --- |
| `stage-01-baseline-audit.md` | `E:/software/kuaiji/audit-round4-stage01/` |
| `stage-02-ui05-release.md` | `E:/software/kuaiji/v030-resource-center/docs/v0.3.0-round4/`（业务工作树未跟踪目录） |
| `stage-03-merge.md` | `E:/software/kuaiji/v030-round4-evidence/` |
| `stage-04-automated-db-acceptance.md` | `E:/software/kuaiji/v030-round4-evidence/stage-04/` |
| `stage-05-chrome-acceptance.md` | `E:/software/kuaiji/v030-round4-evidence/stage-05/` |
| `stage-05-supplement.md` | `E:/software/kuaiji/v030-round4-evidence/stage-05-s1/` |
| `stash-protection.md` | `E:/software/kuaiji/v030-round4-evidence/stage-05/` |
| `manifests/stage-04.evidence-manifest.sha256` | `…/stage-04/evidence-manifest.sha256` |
| `manifests/stage-05.evidence-manifest.sha256` | `…/stage-05/evidence-manifest.sha256` |
| `manifests/stage-05-s1.evidence-manifest.sha256` | `…/stage-05-s1/evidence-manifest.sha256` |
| `release.md` | 本阶段新增（见 `release.md`） |

不同阶段的同名证据清单以 `stage-XX.` 前缀独立命名保存于 `manifests/`。

## 二、证据边界声明

- 三份 `manifests/*.sha256` 指向**外部证据目录**中的原始断言 JSON、截图、日志与数据库转储。
- 本归档**仅含文档**：截图、运行日志、数据库、临时环境、浏览器用户目录与 WorkBuddy 私有数据**未**批量提交至 Git，仍保留在上述外部证据目录。
- 清单逐条 SHA256 与文件大小以外部原始目录为准；归档副本与原件逐文件哈希一致（见阶段六 F04 归档日志）。

## 三、更正与已知差异说明

- 阶段四证据清单中 `f08-protected-assets-verify.json` 为**派生验证产物**，在阶段五 F11 复验受保护资产时合法再生（反映 WorkBuddy 记忆日志追加后的 40/41 现状）；阶段四清单记录的是再生前快照，计数 42 不变，无原始报告或主证据被改动。详见阶段六 F02 复核。
- 金额展示层与服务端**五处口径差异**为 `_100`、`100_`、`1__000`、`٦٠٠`、`६००`（服务端 `Decimal` 合法、展示层判格式错误）；**科学计数法不属此列**（服务端与展示层一致接受）。原阶段五报告的相应表述以 `stage-05-supplement.md` 第九节为准，原始报告未改写。

## 四、敏感信息检查

归档前对全部报告执行敏感关键词扫描（password/secret/api_key/token/私钥/密码/凭据）：
命中项均为**关于"不含真实凭据"的元陈述**（如"暂存区凭据/密钥 | 0"、"证据中不含真实账号密码"），
**无任何真实凭据、密钥、会话令牌或学生个人敏感信息**。合成账号密码仅存于隔离验收环境目录，未写入任何报告或本归档。

## 五、路径冲突 avoidance

归档目标 `docs/integration/round4/` 在整合工作树新建，归档前不存在；与业务工作树未跟踪目录
`docs/v0.3.0-round4/`（含 `stage-02-ui05-release.md`）分属不同工作树与不同路径，**无覆盖冲突**。
