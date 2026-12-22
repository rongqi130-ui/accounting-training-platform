# DATA-02 本机 MySQL 迁移与启动

本次在 Windows 的独立 MySQL 8.0.23 实例中创建两套库。数据目录位于项目下的 `.local-state/mysql02/data`，仅本机保留，不随 Git 分发。原有 MySQL 服务、SQLite 数据和原启动脚本未替换。

| 入口 | MySQL 库名 | SQLite 来源 | 账号 | 教学班 | 任务 |
|---|---|---|---:|---:|---:|
| 默认 | kuaiji_platform | db.sqlite3 | 1 | 0 | 0 |
| -Demo | kuaiji_demo | .demo-state/usage.sqlite3 | 6,054 | 168 | 229,824 |

两套库相互独立。管理员在默认库。演示库保留原教师、学生和 202,157 条动态提交，未新增管理员。迁移副本先补齐 Django 迁移，再逐字段核验 36 张表，含 JSON、金额、时间和密码哈希。原始备份为 `.local-state/mysql02/main-original.sqlite3` 和 `.local-state/mysql02/demo-original.sqlite3`。逐表计数在同目录的 main-verified.json 和 demo-verified.json。

## 本机启动

在项目根目录的 PowerShell 运行。需要本机原 MySQL 8.0.23 安装目录在 PATH 中，以及原共享虚拟环境和上述本地数据目录。先关闭正在写同一套数据的 SQLite 实例，确保备份后没有新写入。如有新增数据，应先重新核对并迁移，两个引擎之间无实时同步。

```powershell
.\start-mysql.ps1 -Check
.\start-mysql.ps1
```

演示库使用 `.\start-mysql.ps1 -Demo`。同一时刻仅启动其中一个。默认 HTTP 地址为 http://127.0.0.1:8000/ 。数据库仅监听本机 13326，和原 3306 服务分开。脚本启动独立实例、检查连接及待执行迁移，正常退出时关闭独立实例。应用账号只有数据读写权限，后续结构迁移需使用有建表和索引权限的维护账号。

当前执行环境的 TCP 回环连接返回 WinError 10013。已通过本地共享内存核验真实 MySQL 数据，并用测试专用连接适配器检查 Django 页面。常规 PyMySQL TCP 路径和校园网 HTTP 访问还需在允许回环连接的环境复核。脚本连接失败会停止，不会切换至 SQLite。

## 其他部署

`platform_config.settings_mysql` 使用 ACCOUNTING_MYSQL_DATABASE、ACCOUNTING_MYSQL_USER、ACCOUNTING_MYSQL_PASSWORD，另可设置 ACCOUNTING_MYSQL_HOST 和 ACCOUNTING_MYSQL_PORT。保持现有 ACCOUNTING_SECRET_KEY。使用 utf8mb4 和 utf8mb4_0900_bin，MySQL 8.0.23 已验证。四项条件唯一性由 0013_mysql_unique_indexes 添加的函数索引负责，Django 的条件索引提示仍可能出现。

切回原 SQLite 前先停止 MySQL 版。若 MySQL 已有新增或修改数据，先备份并对账，再决定如何回迁。直接切回只会看到旧数据。

## 联调检查

- 在项目目录执行 `.\start-mysql.ps1 -Check` 检查管理员库，执行 `.\start-mysql.ps1 -Demo -Check` 检查演示库。检查结束后该实例会关闭。
- 检查依次验证 MySQL 本机 TCP、Django 配置、迁移状态、四个唯一函数索引、临时账号登录、会话、管理员页面、教学班前两批、退出和事务回滚。临时账号和会话在同一事务内回滚，不使用原账号的密码。
- 最后在临时回环端口请求 HTTP 登录页。通过时输出 `HTTP login page OK.`，此项不覆盖其他校园网设备的访问。
- 遇到 WinError 10013 时，本机连接被执行环境拒绝。请在允许回环连接的本机 PowerShell 中执行上述命令，无需修改原 MySQL 服务。正常启动入口仍为 `.\start-mysql.ps1` 或 `.\start-mysql.ps1 -Demo`。
- 此次共享内存联调使用测试适配器检查了两套真实 MySQL 数据库，登录和会话通过 Django 测试客户端验证。正式启动使用 PyMySQL TCP，未将测试适配器接入日常启动。
