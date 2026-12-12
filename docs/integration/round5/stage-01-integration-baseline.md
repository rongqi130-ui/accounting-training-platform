# V0.3.0 第五次业务与 UI 双线整合 · Stage-01 基线核查与本地整合

2026-12-12 · **Stage-01 通过，具备 Stage-02 开工条件，等待人工审核。** 整合候选已建立并通过最小运行检查。Stage-02 尚未启动。

## F01 开工基线与远端状态

| 对象 | 本地提交及实际远端提交 | Git 树 | 工作树 |
| --- | --- | --- | --- |
| 业务线 `feature/v0.3.0-resource-center` | `fe7ebd4d49f98e6342d2c4e1658f0c8874812c20` | `889a846a71f44dbb38d79bf712ff28e59f164ab2` | 暂存区与跟踪文件干净，19 个既有未跟踪文件 |
| UI 线 `feature/v0.3.0-ui` | `f5354ed228bdfef038ba521b91f09b0072c7ca2a` | `e8a636e600e0add19316a0e83cd62a40fa293762` | 暂存区与跟踪文件干净，36 个既有未跟踪文件 |
| 稳定线 `master` | `e4d12c8bce968db5e9a40a20929aae2654ae84b6` | `6c2b20f85a49e0210d1315c5a6a96d251affc3fc` | 干净 |
| 独立 Wiki | `4f1b4eeeea565cda719a1315fe9038b3af0c7f86` | `ff56550c2775b572156991a4cc35038c72105b76` | 干净 |

Gogs 实际产品分支和 Wiki 在开收工两次直接只读回查均一致，与对应本地提交的差异各为 **0/0**。业务/UI 仓库的 `origin` 指向本地中转仓库。Wiki 本地 `origin/master` 跟踪缓存仍是 `2ba335e`，故本地状态显示 ahead 1，实际 Wiki 远端与本地 HEAD 一致。Gogs 未出现同名 `integration/v0.3.0-round5` 远端分支。第四次整合发布报告与 W-R 报告已核对，两个交付证据清单分别复算 17 项和 18 项，均匹配。 [开工回查](remote-before.log) · [收尾回查](remote-after.log) · [第四次整合发布](../../v030-round4-evidence/stage-06/stage-06-release.md) · [W-R 发布](../../3B-2W-W-R-evidence/3B-2W-W-R-release-report.md)

## F02 整合方式

实测共同祖先为 `f5354ed228bdfef038ba521b91f09b0072c7ca2a`，也是当前 UI 基线。以 UI 与业务分别计数，独有提交为 **0/53**。采用快进等价方案，直接从已发布业务提交建立候选。由于 UI 的已提交历史已完整包含于业务树，没有创建合并提交或改动两条原分支。业务与候选提交差异为 **0/0**。UI 工作树的未跟踪资料仍留在原处。 [拓扑与路径对照](topology-and-scope.log)

## F03 候选及功能保留

| 项目 | 实际值 |
| --- | --- |
| 整合分支 | `integration/v0.3.0-round5` |
| 提交 | `fe7ebd4d49f98e6342d2c4e1658f0c8874812c20` |
| 树 | `889a846a71f44dbb38d79bf712ff28e59f164ab2` |
| 父提交 | `5400cb2a1d849fa6b32eb4dcfcc1278fcfc10e40` |
| 隔离工作树 | `C:/Users/lenovo/.codex/worktrees/v030-integration-05/v030-resource-center` |
| 工作树状态 | 干净，已挂接到当前会话 |

工作树按 Codex 管理路径创建，Windows 实际解析到 `E:/software/codex/.codex/worktrees/v030-integration-05/v030-resource-center`。用户建议的 `E:/software/kuaiji/v030-integration-05` 未占用。 [候选 Git 记录](candidate-git.log)

- 第四次整合至候选的教师和学生工作台、各应用模板、UI-03 至 UI-05 及修复归档、A01 共享凭证工作台脚本和样式均保持。UI-01 与 UI-02 的已发布实现随第四次共同基线继承，UI 工作树中的同名未跟踪资料不参与候选。
- 教学资源中心、案例编辑器、动态评分、自主实训、A01 及 B01 的关键入口与源码在候选树中保留。关键模块从实际候选目录成功导入。
- 动态账套、凭证创建与生命周期、动态明细账/总账/试算平衡以及已有 HTTP 入口随第五轮业务发布保持在位。候选能够反解 8 个账套与凭证路由和 3 个动态账簿路由。自动化测试目录在候选上发现 788 项。本阶段验证的是源码、路由及测试集合存在性，完整行为验收在 Stage-02 进行。 [模块、文件及路由记录](smoke-results.json)

## F04 最小运行检查

| 检查 | 实测 |
| --- | --- |
| Django `check` | 通过，0 问题 |
| `makemigrations --check --dry-run` | 通过，无模型迁移差异 |
| 隔离空库迁移 | 26 项已应用，SQLite `integrity_check=ok`，外键违规 0 |
| 必要启动验证 | 实际启动候选 WSGI 回环服务，登录页 200，匿名账套列表和动态总账 401 `not_authenticated` |
| 运行收尾 | 回环服务已停止，临时 SQLite 与目录已清理，候选工作树干净 |
| 全量测试及 Chrome | 本阶段发现 788 项测试，未执行用例或真实 Chrome 验收 |

使用独立 SQLite 临时目录及共享 Python 3.10/Django 5.2 环境。首次默认沙箱对 Codex 工作树实际路径的读取被拒，随后以获准权限在同一固定候选完成验证。 [Django 检查与迁移](django-checks.log) · [回环日志](smoke-console.log) · [运行原始记录](smoke-results.json)

## F05 资产保护及 Stage-02 条件

开工与收尾核查业务、UI、稳定线与 Wiki 的 HEAD、分支、索引、工作树状态和既有引用。唯一新增引用是本地整合分支。业务未跟踪的三个目录、UI 未跟踪的三个目录、已登记的正式数据库、开发库、附件及历史保护资产均保留。按第四次整合历史资产清单、本次 W-R 资产清单和原工作树未跟踪文件并集，共比较 42,463 个文件，前后无差异。稳定仓库 `stash@{0}` 与业务仓库保护分支 `backup/v021-original-ui-stash` 同指 `cf7a4a0010d02b22e47d2adf11ab2fb760046ac8`，三个 stash 父提交均可达。历史失效工作树登记保留，未清理。 [开工快照](protection-before.json) · [收尾快照](protection-after.json)

Stage-02 应使用本报告记录的整合分支、提交和树，在独立运行环境开展 788 项全量及真实 Chrome 综合验收。本阶段无待解决的整合冲突。未推送 Gogs，未移动原业务或 UI 分支，未修改产品 master、Wiki、工单或正式数据库。UI-06 及其他新业务保持待办。 [SHA-256 清单](evidence-manifest.sha256)
