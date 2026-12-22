# DATA-08-R1 正式环境一致性备份方案（R4 准备稿）

2026-12-22。依据现行 `DATA-evidence/DATA-08/FINAL-PREP/linux-operations.md`（SHA-256 `654578aa6740bc862314bd38b1515aea0a854d590d629c13fcc59f72ee98d968`）整理。**本轮未连接或操作校园网服务器，现场备份尚未执行；须在负责人批准的维护窗口实施。**

## 1. 备份对象与现状

- 目标机：Ubuntu 22.04.5，`192.168.25.252:8444` 校园 HTTP，用户 `ubuntu` 用户级服务（MySQL 8.0.46、Kafka 4.1.2、consumer、Waitress 3.0.2）。
- 目标库：`kuaiji_demo`（6055 账号：管理员 1、教师 6、学生 6048；168 教学班，2026-12-22 已全部归档至历史教学班），以及 `kuaiji_platform`。
- Kafka：目标业务组 `accounting.kuaiji_demo.practice.draft.v1.writer`，业务 LAG 应为 0；旧测试组存在历史 topic 告警，不纳入备份范围。
- 原 2026-12-21 冷备与交付加密包早于 Linux 密码重置、管理员创建及 168 教学班归档操作，**不能替代本次新恢复点**；原始备份与加密包继续保留，不覆盖。

## 2. 执行前检查（维护窗口内）

1. 负责人确认维护窗口及业务停写时间；记录开始时间、服务器版本、数据库名、Kafka 集群 ID/节点 ID、目标消费组位点。
2. 确认四项用户级服务当前为 active，记录业务组 LAG=0。
3. 创建私有备份目录（`umask 077`，权限 700），确认磁盘空间充足。

## 3. 一致性备份执行步骤

### 3.1 MySQL 逻辑备份（保持 MySQL 运行）

```bash
umask 077
export LD_LIBRARY_PATH="$HOME/accounting-runtime/compat/lib/x86_64-linux-gnu:$HOME/accounting-runtime/compat/usr/lib/x86_64-linux-gnu"
backup="$HOME/accounting-backups/final-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$backup"
chmod 700 "$backup"
~/accounting-runtime/mysql/bin/mysqldump \
  --defaults-file="$HOME/accounting-runtime/mysql-admin.cnf" \
  --single-transaction --hex-blob --set-gtid-purged=OFF --no-tablespaces \
  --databases kuaiji_platform kuaiji_demo > "$backup/target-mysql.sql"
```

### 3.2 停写与 Kafka 冷备份

1. 先停 `accounting-web`，确认无在途请求；单独确认业务组 LAG=0；再停 `accounting-consumer`。
2. 正常停止 Kafka，确认 9092/9093 无监听。
3. 复制 Kafka 数据目录及配置（与数据库导出处于同一业务恢复点）：

```bash
cp -a ~/accounting-runtime/kafka-data "$backup/kafka-data"
cp -p ~/accounting-runtime/kafka.properties ~/accounting-runtime/accounting.env ~/accounting-runtime/mysql-admin.cnf "$backup/"
(cd "$backup" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
chmod 700 "$backup"
```

4. 记录 Kafka 主题位点、消费组 LAG 与 MySQL 库表统计，随备份目录保存。

### 3.3 服务恢复与现场核验

按 MySQL → Kafka → 消费者 → 网页顺序启动；等待 HTTP 200 后检查四项服务 active、三角色可登录、业务组 LAG=0、账号与教学班数量与备份前一致。

## 4. 验证方案

- 备份目录 `SHA256SUMS` 自校验通过；文件数、大小记录归档。
- MySQL 逻辑备份在**独立隔离实例**恢复演练：表数量、关键表行数（用户、教学班、任务、提交）及校验摘要与源一致；禁止直接覆盖线上库。
- Kafka 备份核对文件数、哈希、`meta.properties` 中集群 ID/节点 ID，以及主题/消费组位点与停服记录一致。
- 验证记录仅保存脱敏统计与哈希；SQL、密钥、账号明文不进入证据仓库。
- 现有原备份、加密交付包、历史验收证据保持不变。

## 5. 恢复边界

- 恢复演练只在独立新目标环境执行；保留 Kafka 原集群 ID 与节点 ID，禁止误格式化已有数据目录。
- 现行应用账号仅具目标库 DML 权限；结构迁移须在批准窗口使用维护账号。
- 旧版 8443 与新版 8444 入口切换、正式发布及对外服务变更须负责人另行批准。
- 备份含敏感数据与密钥，仅由负责人加密私有保管。

## 6. 当前状态

| 项目 | 状态 |
| --- | --- |
| 方案与命令整理 | 完成（本文件） |
| 现行运维说明核对 | 完成，内容与 Linux 现场验收一致 |
| 现场新一致性备份 | **尚未执行**（未获维护窗口批准，本轮未访问服务器） |
| 备份验证与恢复演练 | 未执行，随现场备份一并安排 |
