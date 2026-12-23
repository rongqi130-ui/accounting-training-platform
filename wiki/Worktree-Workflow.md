# 双线开发与 Git Worktree

| 用途 | 分支 | 工作树 |
| --- | --- | --- |
| 稳定运行 | `master` | `E:/software/kuaiji/accounting-training-platform` |
| 业务开发 | `feature/v0.3.0-resource-center` | `E:/software/kuaiji/v030-resource-center` |
| Trae UI 开发 | `feature/v0.3.0-ui` | `E:/software/kuaiji/v030-ui` |
| 首次整合留档 | `integration/v0.3.0-ui-round1` | `E:/software/kuaiji/v030-integration-01` |

- 首次技术验收和双线同步基线为 `a90f2cf966fadddc4fcb374025504a0d53aa3c9e`。两条功能线均已备份到 Gogs。稳定版 V0.2.2 仍在 `e4d12c8`。
- 双线文档同步提交为 `ef78da468319b51dce8d00322126ccec51506f64`，仅更新 README 索引和开发日志。
- 开工前核对工作树、分支、在途操作和未跟踪文件。截图和合成数据库在工作树之外留档，源码改动在对应分支提交。
- 两线分叉后，通过独立整合工作树合并并验收。整合完成且目标工作树干净时使用 `git merge --ff-only`。第一轮合并冲突 0 个。
- 推送前核对远端分支及待上传内容。遇到远端冲突先停止，保留工作树和证据文件。同步证据包括 32 个 UI 原件及备份的 SHA-256 校验。

[首次整合报告](https://gogs.swut.cn/202401070931/accounting-training-platform/src/a90f2cf966fadddc4fcb374025504a0d53aa3c9e/docs/v0.3.0-ui-round1-integration.md) · [本地启动和数据隔离](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/Local-Development)
