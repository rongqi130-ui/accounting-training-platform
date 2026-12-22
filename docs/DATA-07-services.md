# DATA-07-A2 Windows 服务管理

## 统一入口

仍使用 HTTP + 校园网访问，MySQL 与 Kafka 仅监听本机。
运行前确保已有 MySQL 迁移实例、JDK、Kafka 发行包及 Python 依赖。
无需另外启动 Kafka 或 MySQL。若已有其他实例监听同一端口，
统一入口会报错退出，不接管外部进程。

演示库（默认选择此前核验的 Kafka 恢复目录）：

```powershell
.\start-campus.ps1 -Address 127.0.0.1:8000 -Demo
```

正式库（用实际校园网 IPv4 地址替换示例）：

```powershell
.\start-campus.ps1 -Address 192.168.10.2:8443 -Threads 4 -KafkaData Recovery
```

在另一个 PowerShell 中查看运行状态或请求停止：

```powershell
.\start-campus.ps1 -Action Status
.\start-campus.ps1 -Action Stop
```

启动窗口也可按 Ctrl+C 请求相同停止流程。
停止命令是异步请求，需再次检查状态，直至 `stopped`。
若状态为 `failed`，检查日志、剩余进程与端口后再处理。

`-KafkaData Original` 仅用于经核验应使用原 Kafka 存储的场景。
统一入口不会格式化数据目录，也不会自动切换存储。
默认 Recovery 对应 `.local-state/kafka/recovery-31829`。

## 启停和恢复

1. 独占运行锁、依赖与端口预检。
2. 启动 MySQL，验证共享内存管理连接和 TCP 端口。
3. 启动 Kafka，检查 Django 数据库配置、迁移状态和 Kafka 探测消息。
4. 启动消费者，等待分区分配和首次成功消费检查。
5. 启动 Waitress，验证 HTTP 登录页。
6. 周期核对进程、MySQL ping、Kafka 消费组偏移和 HTTP 响应。

正常停止流程为关闭 Web 请求准入，等待已接受的 WSGI 应用工作完成，
随后连续两次确认 Kafka 滞后为零，停止消费者，通知 Kafka JVM 执行
关闭钩子，最后通过 mysqladmin 正常关闭 MySQL。
HTTP 响应已生成并不保证客户端完整接收到最后字节。出现断线时，
仍应使用业务保存状态及既有幂等流程核对。

应用进程异常退出后，监督器先停止 Web 及仍在运行的消费者，
最多重新启动这一对应用进程一次，复用同一数据库和 Kafka 数据目录。
后端异常退出或连续探测失败会停止应用，并报告失败，供人工检查。
不自动重建数据库、格式化 Kafka 或强杀后端。
积压无法清空、停止超时或恢复失败时不报告成功，未提交消息留待恢复；
只有已拥有的应用子进程在停止超时后可能被强制终止。
Kafka 拒绝消息仍需要业务检查，滞后为零只表示偏移追平。

## 状态与日志

- `.local-state/campus-control/status.json` 保存阶段、时间、数据库、
  Kafka 目录选项、子进程 PID/退出码、滞后及应用重启次数。
- `.local-state/campus-control/logs/` 保存各进程及监督器日志，
  每个文件按 5 MiB 轮转，最多保留三个备份。
- 进程锁已释放时，旧状态和 PID 可能过期；禁止仅根据旧 PID 结束进程。
- 这是前台服务管理器，尚未注册为 Windows 开机自动启动服务。

## 验证范围

已使用独立合成数据库、独立 Kafka 元数据和专用回环端口执行真实启动验证。
两次四服务通过就绪检查，Web 停止完成后新的消费者进程启动。
真实联调两次均在等待恢复消费者完成分区分配期间被自动审批中断。
第二次已获得用户对本次潜在遥测外发的授权，审批仍因接收方和内容
无法明确而拒绝。完整恢复及零滞后有序退出尚未证实。
28 项定向回归、停止顺序模拟、真实 Waitress 停止和 Java 编译验证均通过。
两次中断后已核对隔离服务 PID 和监听端口，未发现残留。
正式教学数据目录未用于本次联调。
