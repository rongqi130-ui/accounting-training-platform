# 本地开发与环境隔离

## V0.3.0 安装与使用文档

- [最终版本说明](https://gogs.swut.cn/202401070931/accounting-training-platform/src/734891ee8831723bb64a5efb074e7d417018fde5/docs/release-v0.3.0-final.md) 包含本地演示启动步骤。
- [V0.3.0 Release（教师和学生手册 PDF、DOCX）](https://gogs.swut.cn/202401070931/accounting-training-platform/releases) 提供教师和学生操作手册。
- [生产部署文档](https://gogs.swut.cn/202401070931/accounting-training-platform/src/734891ee8831723bb64a5efb074e7d417018fde5/docs/release-deployment.md) · [数据库升级、备份与恢复](https://gogs.swut.cn/202401070931/accounting-training-platform/src/734891ee8831723bb64a5efb074e7d417018fde5/docs/release-upgrade-restore.md) · [首版已知限制](https://gogs.swut.cn/202401070931/accounting-training-platform/src/734891ee8831723bb64a5efb074e7d417018fde5/docs/release-known-limitations.md)

从项目共享目录运行 `v030-dev-env/Dev.ps1`。在两个 PowerShell 窗口分别启动。

```powershell
powershell.exe -NoProfile -File "E:/software/kuaiji/v030-dev-env/Dev.ps1" -Lane Business
powershell.exe -NoProfile -File "E:/software/kuaiji/v030-dev-env/Dev.ps1" -Lane UI
```

| 开发线 | 地址 | 独立状态目录 |
| --- | --- | --- |
| 业务 | `http://127.0.0.1:8001/` | `v030-dev-env/business/` |
| UI | `http://127.0.0.1:8002/` | `v030-dev-env/ui/` |

各线使用独立 `db.sqlite3`、`attachments/`、`upload-tmp/`、运行密钥与会话及 CSRF Cookie。现阶段同一 Python 依赖环境可供两线读取。合成用户密码放在各线本地状态目录。首次双线同步实测两端 HTTP 200、不同 CSRF Cookie、独立样例数据及完整性检查，三个 SQLite 文件的哈希保持一致。

已有环境可通过 `-Action Check` 检查配置，`-Action Test` 使用独立测试库。初始化目标必须为该开发线的合成数据环境。[双线工作树规范](https://gogs.swut.cn/202401070931/accounting-training-platform/wiki/Worktree-Workflow)
