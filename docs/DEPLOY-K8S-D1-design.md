# 会计实训平台：Nginx 反代双 Waitress 与 Kubernetes 化设计（D1）

- 状态：设计草案（待评审；本文件不含任何生产变更）。2026-12-23 进展：5.4 应用适配 A1／A2 已实施并通过本地验证（`platform_config/proxy_trust.py`、`serve_linux --host/--trusted-proxy`、`/healthz` `/readyz`、`tools/local_nginx_proxy_smoke.py` 10/10）；阶段一 P5 因生产服务器网络不可达未执行。
- 日期：2026-12-23
- 基线：`release/v0.3.0-final` 候选提交 `2210598b`（`D:/kuaiji/DATA-08-release-candidate`），R1 交付包 `D:/kuaiji/Linux-delivery-v0.3.0-20261222-R1/accounting-v030-linux.tar.gz`（sha256 `7f6fc2e0…a061a0998`）
- 关联：`deploy/linux/prod/README.md`、`docs/DATA-08-R2-NGINX-PROD-deployment-prep-report.md`、`docs/DATA-08-R2-NGINX-acceptance-report.md`

---

## 1. 背景与现状

### 1.1 当前生产（192.168.25.252）

| 组件 | 现状 | 备注 |
| --- | --- | --- |
| 公共入口 | `192.168.25.252:8444` → `accounting-web.service`（用户级 systemd）→ 单 Waitress | 无 Nginx，8444 由单 Waitress 独占 |
| 应用 | Django 5.2 单体（Python 3.12.14），`platform_config.serve_linux` | 代码目录 `/home/ubuntu/accounting-v030` |
| 数据库 | MySQL 8.0.46，`127.0.0.1:13326`（用户级 systemd） | 业务库 `kuaiji_platform`（已迁移到 0017）+ 历史库 `kuaiji_demo`（6054 账号、168 个已归档教学班） |
| 消息队列 | Kafka 4.1.2（KRaft 单 broker），`127.0.0.1:9092/9093` + `accounting-v030-consumer.service` | 单分区 topic，消费者组 `<namespace>.writer` |
| 遗留服务 | `accounting-campus.service :8443`、`127.0.0.1:8000` | 不动 |
| 会话 | 数据库表 `django_session`（DB-backed） | 天然支持多进程/多副本，无需 sticky session |
| 静态文件 | 无 static 目录、模板不用 `{% static %}`，登录计算器图由 Django 视图输出 | Nginx 无需托管静态文件 |

### 1.2 已具备的基础

- R2 并发一致性修复已合入候选提交 `dd8e872`：行锁 + 版本控制 + `CommandReceipt` 幂等；MySQL 1213 死锁整事务有限重试（最多 5 次，退避 0.025/0.05/0.1/0.2s）；1205 不重试；锁争用返回 503 + `Retry-After: 1`；Kafka 发布在数据库事务之外。
- 双 Waitress + Nginx 主机方案已准备（`deploy/linux/prod/`：`preflight.sh`、`deploy-nginx-dual-waitress.sh`、`rollback-to-single-waitress.sh`、`nginx-campus.conf`、`accounting-web@.service`、`README.md`），G3 已隔离验证（全量 1125、真实 MySQL 89/89、R2/P1 17/17、双拓扑冒烟 240/240 操作），**尚未部署（P5 待批准）**。
- `serve_linux` 已实现 SIGTERM 排空（`DrainGate`，最多 45s）、`--port/--threads` 参数；`settings_linux_mysql` 已做环境变量强校验（SECRET_KEY、PUBLIC_ORIGIN、Kafka namespace == DB name）。

---

## 2. 目标与非目标

**目标**

1. 阶段一：在现有 Ubuntu 主机落地「Nginx 8444 → 双 loopback Waitress 8001/8002」，提升并发与滚动升级能力，失败自动回滚。
2. 阶段二：给出 Kubernetes 化设计——镜像、清单、探针、迁移 Job、数据层、网络、安全、发布回滚——使应用可在 k3s/k8s 上以多副本运行，且与阶段一语义等价。

**非目标（本期不做）**

- 不改业务功能、不改评分/账套/报表逻辑；
- 不做 HTTPS 强制（校园 HTTP 入口保持不变，设计预留 TLS 终止位）；
- 不把历史库 `kuaiji_demo` 做结构变更；
- 不做多集群/跨可用区高可用。

---

## 3. 总体路线

```
阶段一（主机）  现网 8444 单 Waitress  ──P5 维护窗口──▶  Nginx 8444 → Waitress 8001/8002
阶段二（k8s）   容器镜像 + 清单  ──隔离演练──▶  k3s/k8s：Ingress → Service → 2×Waitress Pod + consumer Pod + 迁移 Job
```

- 阶段一**不需要新代码**，脚本与配置已随 R1 交付包发布，只差维护窗口批准（P5）。
- 阶段二需要 3 处小的、向后兼容的应用代码适配（见 5.4），默认行为不变，不影响阶段一。

---

## 4. 阶段一：Nginx 反代双 Waitress（主机方案）

### 4.1 拓扑

```
校园网浏览器 → 192.168.25.252:8444 (Nginx)
                   ├─ upstream 127.0.0.1:8001 (Waitress, 4 线程) ─┐
                   └─ upstream 127.0.0.1:8002 (Waitress, 4 线程) ─┴─▶ MySQL :13326 / Kafka :9092
遗留：accounting-campus.service :8443、127.0.0.1:8000 保持不动
```

### 4.2 配置要点（对应 `deploy/linux/prod/` 文件）

| 项 | 设计 | 对应文件 |
| --- | --- | --- |
| 入口监听 | `192.168.25.252:8444`，`server_name 192.168.25.252` | `nginx-campus.conf` |
| 上游 | `127.0.0.1:8001/8002`，`max_fails=1 fail_timeout=5s`，`keepalive 32` | `nginx-campus.conf` |
| 重试语义 | `proxy_next_upstream error timeout;` **故意不加 `non_idempotent`**——Nginx 绝不重放可能已到达后端的 POST/PATCH/DELETE | `nginx-campus.conf` |
| 超时/体积 | connect 5s、send/read 65s、`client_max_body_size 3m`（与 Waitress `max_request_body_size` 一致） | `nginx-campus.conf` |
| 透传头 | `Host $http_host`、`X-Forwarded-Proto $scheme`、清空 `X-Forwarded-For`、`Connection ""` | `nginx-campus.conf` |
| Waitress 实例 | 用户级 systemd 模板 `accounting-web@8001/8002`，`serve_linux --port %i --threads 4`，启动前 `migrate --check`，`TimeoutStopSec=65` | `accounting-web@.service` |
| 健康/依赖 | `After/Requires=accounting-consumer.service`；consumer 不变（消费者数量不变） | `accounting-web@.service` |
| 切换门槛 | `preflight.sh` 只读预检：8001/8002 空闲、确认 8444 实际 owner（当前 `accounting-web.service`）、nginx 已装、`ACCOUNTING_PUBLIC_ORIGIN=http://192.168.25.252:8444`、文件哈希；备份目录须有 `BACKUP-VERIFIED` 标记 | `preflight.sh` / `deploy-nginx-dual-waitress.sh` |
| 自动回滚 | 部署脚本快照 unit/env 哈希/nginx 配置；启动 8001+8002 → 校验旧 unit 的 MainPID 独占 8444 且不占 8443/8000 → 停旧 unit → 装 drop-in → reload/start nginx → 验证 `/login/` 200；任一步失败自动调回滚 | `deploy-nginx-dual-waitress.sh` / `rollback-to-single-waitress.sh` |

### 4.3 维护窗口顺序（P5）

1. `bash preflight.sh > preflight-<时间>.txt`，确认 8001/8002 空闲、8444 实际 owner、nginx、环境变量、文件哈希、MySQL/Kafka 只读探针；
2. 按 `docs/DATA-08-R1-backup-plan.md` + P4 清单完成备份并校验后写入 `BACKUP-VERIFIED`；
3. `bash deploy-nginx-dual-waitress.sh --apply --old-unit accounting-web.service --backup-dir ~/accounting-backups/<备份目录>`；
4. P6 校园网现场验收（登录、凭证、autosave、提交、报表）。

### 4.4 回滚

`rollback-to-single-waitress.sh --apply --old-unit accounting-web.service --nginx-conf /etc/nginx/conf.d/accounting-v030.conf [--stop-nginx]`：只恢复服务拓扑，不动 8443/8000 遗留进程；代码回滚是独立步骤（P4 清单）。

### 4.5 验收标准

- `curl http://192.168.25.252:8444/login/` 200；登录、凭证编辑、autosave、提交、报表各一次通过；
- `ss -ltnp` 显示 8444 属 nginx，8001/8002 属两个 Waitress；8443/8000 仍在；
- 停掉一个 Waitress 后页面仍可用（Nginx failover），恢复后自动回池；
- 回滚脚本 dry-run 与 `--apply` 演练（在隔离环境）均通过。

---

## 5. 阶段二：Kubernetes 化设计

### 5.1 目标拓扑

```
                 ┌─────────────── k3s / k8s 集群 ───────────────┐
浏览器 ──▶ Ingress (nginx 类, :8444) ──▶ Service accounting-web (ClusterIP)
                                              ├─▶ Pod web-1  Waitress 4 线程 (:8001)
                                              └─▶ Pod web-2  Waitress 4 线程 (:8001)
             迁移 Job (migrate --noinput) ──▶ MySQL
             Pod consumer (kafka_consumer, 1 副本) ──▶ Kafka ◀──▶ MySQL
                 └─────────────── 数据层：方案 A 外部主机 / 方案 B 集群内 StatefulSet ───────────────┘
```

与阶段一语义对照：Nginx 主机 = Ingress；两个 systemd 模板实例 = 2 个 web Pod；`accounting-v030-consumer.service` = consumer Pod；`ExecStartPre migrate --check` = initContainer；`TimeoutStopSec=65` = `terminationGracePeriodSeconds` + preStop。

### 5.2 集群选型

| 方案 | 适用 | 说明 |
| --- | --- | --- |
| **k3s 单节点（推荐先做）** | 校园单机 192.168.25.252 或独立测试机 | 轻量、内置 traefik/ServiceLB/metrics-server/local-path；可改用 ingress-nginx；`--disable traefik` 按需 |
| kubeadm 多节点 | 后续扩容 | 多节点需解决 MySQL/Kafka 归属（见 5.9）与共享存储 |

### 5.3 镜像设计

- 基础镜像 `python:3.12-slim`（与主机 Python 3.12.14 对齐）；`pip install -r requirements-linux.txt`（Django 5.2.20、waitress 3.0.2、PyMySQL[rsa] 1.2.3、confluent-kafka 2.16.2、Pillow、pypdf、openpyxl）；
- 构建上下文 = R1 交付包解包目录（408 文件），`.dockerignore` 排除 `tests/`、`docs/`、`deploy/`、`__pycache__`；
- 非 root 用户 UID 10001；`ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1`；只读根文件系统 + `emptyDir` 挂 `/tmp`；
- 同一镜像两种入口：web `python -m platform_config.serve_linux …`；consumer `python manage.py kafka_consumer --ready-file /tmp/ready`；迁移 Job `python manage.py migrate --noinput`；
- 离线构建：`pip download -r requirements-linux.txt -d wheels` 后 `pip install --no-index --find-links wheels`；镜像推送内网 registry，标签用 `20261223-<commit>`，禁用 `latest`。

### 5.4 应用代码适配清单（3 处，均为向后兼容的小改动）

| # | 改动 | 原因 | 默认值/兼容性 |
| --- | --- | --- | --- |
| A1 | `platform_config/serve_linux.py` 增加 `--host`（默认 `127.0.0.1`）与 `--trusted-proxy`（默认 `127.0.0.1`，支持 CIDR） | 容器内需监听 `0.0.0.0`；Ingress 控制器源 IP 不是 127.0.0.1，而 Waitress 当前 `clear_untrusted_proxy_headers=True` 会剥离 `X-Forwarded-Proto`（TLS 终止时 Django 需要它判断 `is_secure()`） | 默认值不变，主机 P5 脚本零影响 |
| A2 | 新增 `/healthz`（存活，无 DB）与 `/readyz`（就绪，`SELECT 1` 探活 DB，异常返回 503） | K8s 探针需要；登录页做探针会引入会话/模板开销且无法区分 DB 故障 | 新路由，无鉴权、无副作用；不放业务数据 |
| A3 | 日志输出到 stdout（确认 Django/Waitress 默认 stderr 即可，不写文件）；consumer 的 ready 文件路径改由参数控制（已有 `--ready-file`） | 容器日志采集与就绪探针 | 现状已满足，仅需在清单中约定路径 `/tmp/ready` |

**不需要改的**：会话（DB 表共享）、CSRF/ALLOWED_HOSTS（由 `ACCOUNTING_PUBLIC_ORIGIN` 派生，设为对外入口即匹配）、静态文件（无）、媒体文件（附件存库）、Kafka 幂等/重试/503 中间件（R2 已就绪）。

### 5.5 K8s 资源清单（清单级设计）

| 资源 | 名称 | 要点 |
| --- | --- | --- |
| Namespace | `accounting` | 与 ingress-nginx 分开 |
| ConfigMap | `accounting-env` | 非敏感环境变量（见 5.6） |
| Secret | `accounting-secret` | `ACCOUNTING_SECRET_KEY`、`ACCOUNTING_MYSQL_PASSWORD`（生产用 sealed-secrets/外部密钥注入，不入 Git） |
| Deployment | `accounting-web` | replicas 2；RollingUpdate `maxUnavailable: 0, maxSurge: 1`；initContainer `migrate --check`；`/readyz` 就绪、`/healthz` 存活、startupProbe；preStop `sleep 5`；`terminationGracePeriodSeconds: 75`；`runAsNonRoot`、`readOnlyRootFilesystem`、`drop: ALL`；`emptyDir /tmp`；`topologySpreadConstraints`/软反亲和（单节点可满足）；resources 见 5.11 |
| Deployment | `accounting-consumer` | replicas **1**，`strategy: Recreate`；command `manage.py kafka_consumer --ready-file /tmp/ready`；就绪探针 `exec: test -f /tmp/ready`；`terminationGracePeriodSeconds: 120` |
| Service | `accounting-web` | ClusterIP，port 80 → targetPort 8001 |
| Ingress | `accounting` | `ingressClassName: nginx`；注解映射见 5.12；host `192.168.25.252`（或校园域名）；入口端口 8444（hostPort/hostNetwork DaemonSet 或 NodePort+转发） |
| Job | `accounting-migrate-<rev>` | `migrate --noinput`，`backoffLimit: 1`，先等 MySQL 就绪（initContainer 重试 `SELECT 1`）；发布流水线先跑 Job 再 rollout |
| PDB | `accounting-web` | `minAvailable: 1` |
| NetworkPolicy | `accounting` | 入站仅允许 ingress-nginx 命名空间到 8001；出站仅允许 MySQL/Kafka/DNS；默认拒绝 |
| HPA（可选） | `accounting-web` | CPU 70%，min 2 / max 4；依赖 metrics-server（k3s 自带） |

关键 YAML 片段（web）：

```yaml
spec:
  replicas: 2
  strategy: {type: RollingUpdate, rollingUpdate: {maxUnavailable: 0, maxSurge: 1}}
  template:
    spec:
      terminationGracePeriodSeconds: 75
      initContainers:
        - name: migrate-check
          image: registry.local/accounting-v030:20261223-2210598
          command: ["python", "manage.py", "migrate", "--check"]
          envFrom: [{configMapRef: {name: accounting-env}}, {secretRef: {name: accounting-secret}}]
      containers:
        - name: web
          image: registry.local/accounting-v030:20261223-2210598
          command: ["python", "-m", "platform_config.serve_linux",
                    "--host", "0.0.0.0", "--port", "8001", "--threads", "4",
                    "--trusted-proxy", "10.42.0.0/16"]
          ports: [{containerPort: 8001, name: http}]
          envFrom: [{configMapRef: {name: accounting-env}}, {secretRef: {name: accounting-secret}}]
          startupProbe: {httpGet: {path: /healthz, port: http}, periodSeconds: 2, failureThreshold: 30}
          readinessProbe: {httpGet: {path: /readyz, port: http}, periodSeconds: 5, timeoutSeconds: 2}
          livenessProbe: {httpGet: {path: /healthz, port: http}, periodSeconds: 10, timeoutSeconds: 2, failureThreshold: 3}
          lifecycle: {preStop: {exec: {command: ["sleep", "5"]}}}
          securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: ["ALL"]}}
          resources: {requests: {cpu: 200m, memory: 256Mi}, limits: {cpu: "1", memory: 512Mi}}
          volumeMounts: [{name: tmp, mountPath: /tmp}]
      volumes: [{name: tmp, emptyDir: {}}]
```

### 5.6 配置与密钥映射

| 环境变量 | 来源 | 说明 |
| --- | --- | --- |
| `DJANGO_SETTINGS_MODULE=platform_config.settings_linux_mysql` | ConfigMap | 固定 |
| `ACCOUNTING_PUBLIC_ORIGIN` | ConfigMap | 与浏览器访问的 scheme://host:port 完全一致（如 `http://192.168.25.252:8444`），决定 ALLOWED_HOSTS/CSRF_TRUSTED_ORIGINS/是否强制 HTTPS |
| `ACCOUNTING_MYSQL_HOST/PORT/DATABASE/USER` | ConfigMap | 方案 A：`10.42.0.1` 或主机 IP；方案 B：Service 名 `mysql.accounting.svc` |
| `ACCOUNTING_MYSQL_PASSWORD` | Secret | — |
| `ACCOUNTING_SECRET_KEY` | Secret | 必须 ≥50 字符、≥5 种字符，持久不变（换值会使会话/签名失效） |
| `ACCOUNTING_DRAFT_KAFKA=1`、`ACCOUNTING_KAFKA_SERVERS`、`ACCOUNTING_KAFKA_NAMESPACE` | ConfigMap | namespace 必须等于 DB name（settings 强校验） |
| `ACCOUNTING_DB_CONN_MAX_AGE=0` | ConfigMap | 保持每次请求短连接；若后续调大需同步核算 MySQL `max_connections` |

### 5.7 探针与优雅终止时序

```
kubectl rollout / 节点驱逐
  → Pod 标记 Terminating，从 Endpoints 摘除（与 preStop 并行）
  → preStop: sleep 5（等 Ingress/Service 摘除传播）
  → SIGTERM → DrainGate 停止接收新请求，等待在途请求完成（≤45s）
  → Waitress task_dispatcher.shutdown(timeout=5) → 进程退出
terminationGracePeriodSeconds=75 > 5 + 45 + 5
```

- 存活探针 `/healthz` 不查 DB：MySQL 短暂抖动不应引发 Pod 重启风暴；
- 就绪探针 `/readyz` 查 DB：DB 不可用时摘除流量，返回 503；恢复后自动回池；
- consumer：进程退出即由 kubelet 重启，不设 liveness；就绪以 `/tmp/ready` 文件为准。

### 5.8 发布、迁移与回滚

1. **镜像**：CI 构建并推送新标签；
2. **迁移**：先执行 `accounting-migrate-<rev>` Job（`migrate --noinput`）。迁移纪律：**expand/contract**——先加列/加索引/新表（兼容旧代码），下一版本再收紧；禁止在同一版本做「删列 + 新代码读新列」；
3. **滚动**：`kubectl set image deployment/accounting-web …`；`maxUnavailable: 0` 保证容量不降；initContainer `migrate --check` 作为「schema 落后即拒绝启动」的硬门；
4. **consumer**：`Recreate` 重建（单分区单消费者，重建窗口内消息积压由 Kafka 保留，无丢失风险）；
5. **回滚**：`kubectl rollout undo deployment/accounting-web`（镜像回退）；数据回滚走备份恢复（见 5.9 备份 CronJob）；迁移为兼容式，一般无需回滚 schema；
6. **备份点**：发布前 `mysqldump` 全量 + Kafka 位点记录（沿用 P4 清单）。

### 5.9 数据层方案

| 维度 | 方案 A：外部主机 MySQL/Kafka（现有实例） | 方案 B：集群内 StatefulSet（推荐目标形态） |
| --- | --- | --- |
| 数据迁移 | 无 | 需导入 `kuaiji_platform` + `kuaiji_demo`（约 143MB）SQL，恢复后核对行数与账号数 |
| 需要的主机改动 | MySQL 需监听 `10.42.0.1`（k3s cni 网关）或主机 IP 并放行 Pod 网段；Kafka `advertised.listeners` 增加 Pod 可达地址；均需维护窗口重启 | 不动主机实例，原库保留作回退 |
| 运维 | 主机 systemd 与 k8s 双份 | 全在集群内：PVC（local-path）、备份 CronJob |
| 风险 | 改 bind 地址/重启生产 MySQL/Kafka | 新库初始导入与校验工作量大 |
| 适用 | 先验证应用编排的过渡方案 | k8s 正式方案 |

**建议**：先用方案 A 完成应用编排验证（不动数据），验收通过后按方案 B 做数据层搬迁（`mysqldump` → 导入 StatefulSet PVC → 切换 `ACCOUNTING_MYSQL_HOST`/KAFKA 地址 → 回归）。Kafka 单分区 `replication_factor=1` 与现有 `ensure_topic` 逻辑一致，单 broker StatefulSet 即可（KRaft 模式，PVC 1Gi）。

### 5.10 Kafka 消费者

- topic 单分区（`ensure_topic` 建 `num_partitions=1, replication_factor=1`）→ **consumer 只能 1 副本**，`Recreate` 策略避免滚动期双消费者 rebalance 造成就绪探针抖动；
- 消费者组 `<namespace>.writer`，`enable.auto.commit=False`，业务事务内提交 offset（现状不变）；
- 发布在 DB 事务之外：Broker 不可用时 autosave 最多等待约 6.5–8s 返回 503 `unconfirmed`，属已知边界（R2/P1 已验证），k8s 不改变此语义。

### 5.11 会话、并发与容量

- 会话表共享 + 无进程内状态 → **无需 sticky session**，Service 轮询即可；
- 每 Pod Waitress 4 线程；2 副本 → 8 线程并发（与主机方案一致）；
- DB 连接：`CONN_MAX_AGE=0` 时峰值连接 ≈ 线程数 + consumer（约 9–12），远低于 MySQL 默认 151；若后续启用连接复用需重新核算；
- 资源规格（估）：web requests `200m/256Mi`、limits `1/512Mi`（Django 常驻约 150–250MiB）；consumer `100m/256Mi`、`500m/512Mi`；HPA 可选。

### 5.12 网络与安全

**Ingress 注解与主机 `nginx-campus.conf` 对照**

| 主机 nginx | ingress-nginx 注解/配置 |
| --- | --- |
| `client_max_body_size 3m` | `nginx.ingress.kubernetes.io/proxy-body-size: "3m"` |
| `proxy_connect_timeout 5s` | `…/proxy-connect-timeout: "5"` |
| `proxy_send_timeout 65s` / `proxy_read_timeout 65s` | `…/proxy-send-timeout: "65"` / `…/proxy-read-timeout: "65"` |
| `proxy_next_upstream error timeout` | `…/proxy-next-upstream: "error timeout"`；`…/proxy-next-upstream-tries: "1"`（不重放非幂等请求） |
| `keepalive 32`、`max_fails=1 fail_timeout=5s` | 控制器 ConfigMap `upstream-keepalive-connections` 等；保持默认亦可 |
| `X-Forwarded-Proto $scheme` | 控制器 ConfigMap `use-forwarded-headers: "true"`；应用侧 `--trusted-proxy` 信任控制器网段 |

- TLS：可选在 Ingress 终止（`tls.secretName`），此时 `ACCOUNTING_PUBLIC_ORIGIN` 改为 `https://…`，应用自动启用安全 Cookie/HSTS/跳转；校园 HTTP 部署保持明文；
- 安全上下文：`runAsNonRoot`（UID 10001）、只读根文件系统、`drop ALL`、`/tmp` emptyDir；
- Secret 不进 Git（sealed-secrets 或部署时注入）；
- NetworkPolicy：默认拒绝，仅允许 ingress-nginx → web:8001、web/consumer → MySQL/Kafka、Pod → DNS；
- 镜像来源仅内网 registry，固定 digest。

### 5.13 可观测性

- 日志：Django/Waitress 输出到 stderr/stdout，由容器运行时采集（`kubectl logs` / 集群日志组件）；
- 事件：`kubectl describe pod` 查看探针失败、OOM、驱逐；
- 指标（可选后续）：`/metrics` 或 ingress-nginx 指标；本期不新增。

### 5.14 风险与缓解

| 风险 | 缓解 |
| --- | --- |
| 迁移不兼容导致滚动期旧 Pod 报错 | expand/contract 纪律；`migrate --check` 门禁；发布前备份 |
| `X-Forwarded-Proto` 被 Waitress 剥离导致 TLS 模式下重定向循环 | A1 `--trusted-proxy` 指向控制器网段；HTTP 模式无影响 |
| 单节点 k3s 节点故障 | 与现状单机相同，不新增风险；数据备份 CronJob + 恢复演练 |
| MySQL 连接数/内存超限 | 保持 `CONN_MAX_AGE=0`，按副本数核算；设置资源 limits |
| Kafka 单分区无法横向扩消费者 | 接受（与现状一致）；如需扩容再评估分区数（需改 `ensure_topic`） |
| 镜像离线环境拉取失败 | 离线 wheelhouse + 内网 registry；预拉镜像 |

---

## 6. 实施阶段

| 阶段 | 内容 | 产出 | 前置 |
| --- | --- | --- | --- |
| S0 | 本设计评审，确认 8 节决策点 | 评审结论 | — |
| S1 | 应用适配 A1/A2（+单测），回写候选包 | 新提交 + 回归 | S0 |
| S2 | 镜像构建、离线 wheelhouse、本地隔离验证 | 镜像 + 构建脚本 | S1 |
| S3 | K8s 清单 + k3s/kind 隔离演练（滚动、回滚、迁移 Job、探针、排空） | 清单 + 演练证据 | S2 |
| S4 | **阶段一 P5**：主机 Nginx + 双 Waitress 切换（可与 S1–S3 并行，独立批准） | 切换记录 + P6 验收 | 维护窗口 |
| S5 | 阶段二上线：k3s 部署、数据层接入（A 或 B）、校园网验收 | 上线记录 + 回滚预案 | S3、S4 |

## 7. 验收清单

**阶段一（主机）**：见 4.5。

**阶段二（k8s）**

- [ ] `kubectl get pods`：2 web Running/Ready、1 consumer Ready；`rollout status` 成功；
- [ ] `/healthz` 200、`/readyz` 200；停 MySQL 后 `/readyz` 503 且 Pod 不被杀；恢复后自动 Ready；
- [ ] 滚动更新期间无 5xx（`maxUnavailable: 0`），新 Pod 通过 initContainer 校验；
- [ ] 终止一个 web Pod：在途请求完成（drain），无 502（Ingress 摘除 + preStop 生效）；
- [ ] 登录/凭证/autosave/提交/报表全链路通过（含双副本跨 Pod 会话）；
- [ ] 迁移 Job 幂等重跑无副作用；`rollout undo` 可回退；
- [ ] 备份 CronJob 产物可恢复（在隔离库验证）。

## 8. 待确认决策点

1. **集群形态**：k3s 单节点（同机或独立测试机）还是 kubeadm 多节点？
2. **数据层**：先用方案 A（外部现有 MySQL/Kafka）过渡，还是一步到位方案 B（集群内 StatefulSet）？
3. **Ingress 控制器**：k3s 默认 traefik，还是 `--disable traefik` 换 ingress-nginx（与现有 nginx 语义更一致，推荐后者）？
4. **入口与 TLS**：保持 `http://192.168.25.252:8444` 明文，还是本期顺带做域名 + HTTPS？
5. **镜像仓库**：内网 registry 地址与命名空间？
6. **阶段一 P5**：是否与阶段二并行，在下一个维护窗口先执行？
