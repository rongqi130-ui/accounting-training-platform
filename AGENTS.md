# Trae UI 开发约定

以下约定适用于 Trae 在 `feature/v0.3.0-ui` 上的 UI 工作。其他开发线以各自任务范围为准。

## 工作目录

- 仅在 `E:/software/kuaiji/v030-ui` 的 `feature/v0.3.0-ui` 分支开发。
- 初始提交为 `c656e8a`，包含 Stitch UI 提交 `14ac869`。保留两者的历史和成果。
- `E:/software/kuaiji/v030-resource-center` 属于业务开发线，`E:/software/kuaiji/accounting-training-platform` 属于 V0.2.2 稳定线。这两个目录供对照读取。

## 开发范围

- 可维护模板、CSS、展示层 JavaScript、UI 资源和 UI 测试。保持现有路由、表单数据和保存行为。
- 权限、草稿版本、评分引擎、成绩、业务模型、迁移和接口由业务线负责。发现相关问题时记录复现条件与证据，交由业务线处理。
- 使用本线合成账号和数据库。避免复制其他工作树的未提交代码，保留各线已有改动。禁止使用正式业务数据、强制重置、向 `master` 合并或推送。
- 开工先检查 Git 状态。交付附改动范围、测试结果和浏览器证据。

## 运行

从 PowerShell 启动 UI 服务。脚本装载独立运行设置和数据库。

```powershell
powershell.exe -NoProfile -File "E:\software\kuaiji\v030-dev-env\Dev.ps1" -Lane UI
```

访问 `http://127.0.0.1:8002/`。教师为 `demo_teacher`，学生为 `demo_student01`。测试密码可用下列命令读取。

```powershell
Get-Content -LiteralPath "E:\software\kuaiji\v030-dev-env\ui\demo-password.txt"
```

测试用 `-Action Test`。两个环境共用现有 Python 3.10 和 Django 5.2 依赖。需要增删依赖时先为当前线建立独立虚拟环境。
