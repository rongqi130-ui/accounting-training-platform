# DATA-07 正式部署与性能优化

> A2 已更新统一管理入口。当前启动、状态、停止操作见
> [DATA-07-services.md](DATA-07-services.md)；下方保留 A1 的开发与验证记录。

## A1 Windows 校园网 HTTP 入口

新入口 `start-campus.ps1` 采用 Waitress 3.0.2，默认四个工作线程，
复用现有 MySQL 持久化实例、数据库账号、Kafka topic 和消费者。
校园网 IP 由部署时明确提供；本地试运行使用 127.0.0.1。
原 SQLite 演示入口、MySQL 开发入口及 HTTPS 部署入口保持原状。

### 启动前准备

1. 在项目使用的 Python 虚拟环境中准备 `requirements-production.txt`
   与 `requirements-kafka.txt` 中的依赖。
2. 选定经过核验的 Kafka 数据目录并启动 Kafka。当前已知 DATA-06
   使用 `start-kafka.ps1 -Recovery`，不能随意切换到旧数据目录。
3. 确认 MySQL 13326 未被其他实例占用，数据库迁移已完成，
   明确演示库或正式库。
4. 确定本机校园网 IPv4 地址与端口，现场只需开放 Web 访问端口。

本地演示库试运行示例：

```powershell
.\start-campus.ps1 -Address 127.0.0.1:8000 -Demo
```

正式库示例（将 IP 改为服务器上实际校园网地址）：

```powershell
.\start-campus.ps1 -Address 192.168.10.2:8443 -Threads 4
```

启动脚本依次启动 MySQL、检查连接和迁移、检查 Kafka 并启动消费者，
最后运行 Waitress。Kafka 检查会向独立探测 topic 写入测试消息。
启动失败不会回退到 SQLite，也不会自动执行迁移。
每个数据库生成独立持久化 Django 密钥，保存在
`.local-state/mysql02/<数据库名>-campus-secret`，重启复用。
HTTP 和 Kafka 的原有业务协议保持不变。

目前复用既有进程退出处理，统一的优雅停止、积压清空、日志轮转与
异常恢复策略属于 A2/A6。不得把本地入口测试当作全链路上线验收。

### DATA-06 部署清单修正

- `start-mysql.ps1 -Demo -Kafka -Check` 是会写探测消息、
  可能创建测试库和账号的验收操作。原验收清单第 3 节的只读描述失效。
- 校园网 Web 使用 `settings_campus_mysql`，显式设置访问 IP；
  原 HTTPS 部署配置与 MySQL 开发配置不需要修改。
- 一致性备份时先停止新写入，等待在途请求和 Kafka 消费完成并核验拒绝消息，
  停止消费者，再趁目标 MySQL 仍运行时执行 `mysqldump`，
  显式指定目标主机、端口、数据库。完成后正常关闭 MySQL 与 Kafka，
  备份对应 Kafka 数据目录与配置、持久化密钥及恢复所需信息。
  冷备份应在数据库正常退出后进行。恢复演练属于 A6。
- 50/100 人只读压力测试的既有 P95 分别约 6.89/12.62 秒。
  工作线程数可配置，默认四线程，性能参数须经 A4/A5 实测决定。

## 验证边界

A1 使用合成配置、独立临时目录、真实 Waitress 回环请求验证
部署入口、配置校验、持久密钥及登录页/图片访问。
没有启动真实 MySQL 或 Kafka，没有修改教学数据。
现场校园网访问、真实业务链路、统一服务管理依然待验收。
