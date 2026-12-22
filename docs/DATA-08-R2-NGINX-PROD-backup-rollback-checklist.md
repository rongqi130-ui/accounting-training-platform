# DATA-08-R2-NGINX-PROD P4 正式环境备份与回滚准备清单

2026-12-22。**本轮仅完成准备：未连接或操作校园网服务器，未执行任何生产备份、停写、安装或重启。** 现场执行须在负责人批准的维护窗口内按本清单与 `docs/DATA-08-R1-backup-plan.md` 实施。

## 1. 依据与范围

- 沿用 `docs/DATA-08-R1-backup-plan.md` 的一致性备份与恢复边界（MySQL 逻辑备份保持运行、停写后冷备 Kafka 数据目录、`SHA256SUMS` 自校验、独立隔离实例恢复演练、禁止覆盖线上库）。
- 新增拓扑对象：Nginx `192.168.25.252:8444` → 两个 loopback Waitress（`127.0.0.1:8001`、`127.0.0.1:8002`），共享既有 MySQL 与 Kafka；Kafka 消费者数量不变；遗留 8443/8000 进程不纳入本次变更，也不得停止或删除。
- 部署脚本 `deploy/linux/prod/deploy-nginx-dual-waitress.sh --apply` 要求备份目录存在 `BACKUP-VERIFIED` 标记文件，否则拒绝执行。

## 2. 维护窗口顺序

1. `bash deploy/linux/prod/preflight.sh > preflight-$(date +%Y%m%d-%H%M%S).txt`（只读）。确认：8001/8002 空闲；8444 由哪个用户级 unit 持有（记为 `OLD_UNIT`，预期 `accounting-campus.service`）；nginx 是否已安装；`ACCOUNTING_PUBLIC_ORIGIN=http://192.168.25.252:8444`；应用源码哈希与交付一致；遗留 8443/8000 进程归属。
2. 执行第 3 节备份，完成第 4 节验证后写入 `BACKUP-VERIFIED`。
3. 执行 `deploy-nginx-dual-waitress.sh --apply --old-unit "$OLD_UNIT" --backup-dir "$backup"`。
4. 执行 P6 校园网现场验收；失败时执行第 5 节回滚。
5. 验收通过且观察期结束前保留备份目录与部署快照，不清理旧备份与加密交付包。

## 3. 备份对象与命令模板（仅批准窗口执行）

`backup="$HOME/accounting-backups/prod-$(date +%Y%m%d-%H%M%S)"`，`umask 077`，目录权限 700，确认 `df -h "$HOME"` 空间充足。

### 3.1 只读状态快照（停写前采集）

```bash
mkdir -p "$backup"/{state,config,source,units}
{
  date -Is; hostname; id; uname -a
  ss -ltnp
  ps -eo pid,ppid,user,lstart,cmd
  systemctl --user list-units --type=service --all --no-pager
  for u in accounting-campus.service accounting-web.service accounting-consumer.service \
           accounting-kafka.service accounting-mysql.service; do
    echo "-- $u --"; systemctl --user show "$u" \
      -p Id -p LoadState -p ActiveState -p SubState -p MainPID -p FragmentPath -p DropInPaths
  done
} > "$backup/state/runtime-before.txt" 2>&1
cp -a "$HOME/accounting-runtime/accounting.env" "$HOME/accounting-runtime/mysql-admin.cnf" \
      "$HOME/accounting-runtime/kafka.properties" "$backup/config/"
cp -a "$HOME/.config/systemd/user/"*.service "$backup/units/" 2>/dev/null || true
```

### 3.2 MySQL 逻辑备份（保持 MySQL 运行）

```bash
export LD_LIBRARY_PATH="$HOME/accounting-runtime/compat/lib/x86_64-linux-gnu:$HOME/accounting-runtime/compat/usr/lib/x86_64-linux-gnu"
~/accounting-runtime/mysql/bin/mysqldump \
  --defaults-file="$HOME/accounting-runtime/mysql-admin.cnf" \
  --single-transaction --hex-blob --set-gtid-purged=OFF --no-tablespaces \
  --databases kuaiji_platform kuaiji_demo > "$backup/target-mysql.sql"
~/accounting-runtime/mysql/bin/mysql --defaults-file="$HOME/accounting-runtime/mysql-admin.cnf" -NBe \
  "SELECT TABLE_SCHEMA, TABLE_NAME, TABLE_ROWS FROM information_schema.TABLES
   WHERE TABLE_SCHEMA IN ('kuaiji_demo','kuaiji_platform') ORDER BY 1,2" \
  > "$backup/state/table-counts.txt"
```

### 3.3 停写与 Kafka 冷备份

1. 停 8444 当前持有 unit（`OLD_UNIT`），等待其 drain（`serve_campus` 45 秒）并确认 8444 无监听。
2. 确认业务消费组 `accounting.kuaiji_demo.practice.draft.v1.writer` 的 LAG=0，再停 `accounting-consumer.service`。
3. 停止 Kafka，确认 9092/9093 无监听。
4. 复制数据目录与配置：

```bash
cp -a "$HOME/accounting-runtime/kafka-data" "$backup/kafka-data"
```

### 3.4 源码与部署配置快照

```bash
tar -C "$HOME" -czf "$backup/source/accounting-v030-src.tar.gz" \
    --exclude='accounting-v030/.venv' --exclude='accounting-v030/.local-state' accounting-v030
(cd "$HOME/accounting-v030" && sha256sum \
    platform_config/serve_linux.py platform_config/settings_linux_mysql.py platform_config/settings.py \
    platform_config/db_errors.py platform_config/db_busy.py teaching/services.py teaching/book_api.py \
    deploy/linux/prod/accounting-web@.service deploy/linux/prod/nginx-campus.conf \
    deploy/linux/prod/preflight.sh deploy/linux/prod/deploy-nginx-dual-waitress.sh \
    deploy/linux/prod/rollback-to-single-waitress.sh) > "$backup/source/source-sha256.txt"
[ -d /etc/nginx ] && sudo tar -C /etc -czf "$backup/config/nginx-etc.tar.gz" nginx 2>/dev/null || true
```

### 3.5 校验与标记

```bash
(cd "$backup" && find . -type f ! -name SHA256SUMS ! -name BACKUP-VERIFIED -print0 \
  | sort -z | xargs -0 sha256sum > SHA256SUMS)
(cd "$backup" && sha256sum -c SHA256SUMS) && echo VERIFIED > "$backup/BACKUP-VERIFIED"
```

## 4. 验证要求

- `SHA256SUMS` 全部 OK；记录文件数与总大小。
- MySQL 逻辑备份在**独立隔离实例**恢复演练：表数量（38 表）、关键表行数（用户/教学班/任务/提交/账套/凭证/回执）与 `state/table-counts.txt` 一致；禁止直接导入线上库。
- Kafka 备份核对 `meta.properties` 的集群 ID/节点 ID、主题与消费组位点与停服记录一致。
- 恢复原服务后确认 8444 HTTP 200、服务 active、三角色可登录、业务组 LAG=0。
- 证据仓库只保存脱敏统计与哈希，SQL、密钥、账号明文不进入证据目录。

## 5. 回滚方案

### 5.1 拓扑回滚（首选，脚本自动/人工）

```bash
bash deploy/linux/prod/rollback-to-single-waitress.sh --apply \
  --old-unit "$OLD_UNIT" --nginx-conf /etc/nginx/conf.d/accounting-v030.conf [--stop-nginx]
```

- 停并 disable `accounting-web@8001.service`、`accounting-web@8002.service`；
- 备份并删除 `/etc/nginx/conf.d/accounting-v030.conf`，`nginx -t` 通过后 reload（部署前 nginx 未激活时加 `--stop-nginx`）；
- 启用原 `$OLD_UNIT`，轮询 `http://192.168.25.252:8444/login/` 返回 200；
- 不触碰遗留 8443/8000 进程。
- 部署脚本在任一步失败时通过 `ERR` trap 自动调用同一回滚脚本，并把快照（`before.txt`、`state.txt`、`nginx-before.txt`、配置副本）保存在 `$backup/deploy-snapshot-<ts>/`。

### 5.2 手工兜底（脚本不可用时）

1. `systemctl --user disable --now accounting-web@8001.service accounting-web@8002.service`
2. `sudo rm -f /etc/nginx/conf.d/accounting-v030.conf && sudo nginx -t`，随后 `sudo systemctl reload nginx` 或 `sudo systemctl disable --now nginx`（仅当部署前 nginx 未运行）
3. `systemctl --user enable --now "$OLD_UNIT"`；验证 8444 返回 200 且仅原进程监听

### 5.3 代码回滚

- 本轮未修改生产应用代码路径中的运行逻辑（R2 已合入的锁/503/Kafka 修复随交付源码一致）；如切换后发现源码异常，按 `source/accounting-v030-src.tar.gz` 对比并恢复 `~/accounting-v030`（保留 `.venv` 与运行目录），随后重启 `$OLD_UNIT`。生产源码替换须经负责人批准。

### 5.4 数据回滚

- 仅当确认数据损坏且经负责人批准：停止 `$OLD_UNIT` → 停消费者 → 停 Kafka → 使用维护账号在空库恢复 `target-mysql.sql` → 用 `kafka-data` 覆盖 `~/accounting-runtime/kafka-data`（保留原集群 ID/节点 ID，禁止重新格式化）→ 按 MySQL → Kafka → 消费者 → 网页顺序启动 → 核对表行数、LAG=0、三角色登录。
- 该步骤为全量恢复点回退，会丢失备份点之后的业务写入，须负责人确认 RPO 后执行。

## 6. 禁止事项

- 未获明确批准不执行任何生产备份、停写、安装、配置修改、服务停止/重启。
- 不停止、不删除、不修改遗留 8443/8000 进程。
- 不覆盖 2026-12-21 冷备与加密交付包。
- 不将 `target-mysql.sql`、`accounting.env`、`mysql-admin.cnf` 等敏感文件复制进 `DATA-evidence`。

## 7. 当前状态

| 项目 | 状态 |
| --- | --- |
| 备份方案与命令清单（R1 沿用 + 新拓扑补充） | 已完成（本文件） |
| 回滚脚本与部署快照机制 | 已完成（`deploy/linux/prod/*.sh`，dry-run 校验通过） |
| 现场备份执行 | **未执行**（等待维护窗口批准；服务器当时 SSH 不可达） |
| 备份验证与恢复演练 | 未执行，随现场备份一并安排 |
| 生产安装/切换/停服 | **未执行** |
