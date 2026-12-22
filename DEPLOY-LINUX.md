# V0.3.0 Linux 服务器部署说明（2026-12-22）

## 2026-12-22 · DATA-08-GIT 当前生产与待发布程序候选

**本文件下面的首次部署步骤和数据包说明为历史交付记录。** 已上线目录为 /home/ubuntu/accounting-v030，运行环境位于 /home/ubuntu/accounting-runtime，用户级 systemd 管理 MySQL 8.0.46（13326）、Kafka 4.1.2、消费者及单 Waitress。现场只读复核 388/388，当前 8444 的实际 owner 为 accounting-web.service（13:05 UTC），accounting-campus.service 为遗留 8443，另有遗留 127.0.0.1:8000。实际切换前再次确认归属，严禁停止遗留服务。

DATA-08-GIT 候选为仅程序源码、配置与部署说明的候选交付，不含数据库、账号清单或密钥。G3 核验已完成，当前尚未部署。现有历史教学库、账号、归档教学班及消费位点保留，不重复导入旧加密包或重置密码。维护窗口获批后，先依据 [新一致性备份计划](docs/DATA-08-R1-backup-plan.md) 与 [P4 回滚清单](docs/DATA-08-R2-NGINX-PROD-backup-rollback-checklist.md) 建立包含部署后教学数据的新恢复点并验证，再核对目标提交及程序包 SHA-256。原首次安装说明不适用于对已有生产库重复初始化。

按 [双 Waitress 条件及顺序](deploy/linux/prod/README.md) 核对 8001/8002 空闲、实际 8444 unit、Nginx、环境及迁移状态。现场再次核验后，明确指定实际旧 unit（本轮为 accounting-web.service），切换到 Nginx 8444 与双 loopback Waitress 8001/8002，保持已有 MySQL、Kafka 和消费者。回滚也须显式指定实际原 unit；已有 Nginx drop-in 时使用保存的恢复配置，不能误用脚本历史默认 unit。待审查版本没有生成或变动正式发布标签。

## 1. 本次交付

部署候选基于 release/v0.3.0-final 的 HEAD 7bd2efff6d8ab7cab7cadd5feaf9f5e8db5f7297 以及当前交付工作树，其中包含 A5/A6/A2 已验收成果、0017 最新迁移及登录框缩小调整。Linux 专用运行配置位于 deploy/linux/ 和 platform_config/settings_linux_mysql.py、serve_linux.py。本包使用 MySQL + Kafka + Waitress + Nginx。

- accounting-v030-linux.tar.gz：程序、迁移、模板、生产依赖、部署配置，包含 SOURCE-MANIFEST.json 与 SHA256SUMS。
- accounting-v030-private-data.tar.gz.gpg：AES-256 加密的数据和密钥。含 2026-12-21 一致性冷备的两套 MySQL SQL 导出、Kafka 318 文件、源账号及签名密钥，以及旧 SQLite 加密历史快照与对应密钥。
- PRIVATE-TRANSFER-KEY.txt：上述加密包的独立密码文件，通过单独的受控渠道传输并只由负责人保存。
- DATA-EXPORT-VERIFICATION.json、PRIVATE-ARCHIVE-VERIFICATION.json：源数据导出和加密解密核验记录。

最新历史库 kuaiji_demo 含 6054 个账号、168 个教学班，结构处于 teaching.0013。迁移状态仍待 0014～0017。默认 kuaiji_platform 是已经迁移到 0017 的业务库，含一个管理员，当前无历史教学班。SQL 文件来源是已验收冷备，在断网隔离的 MySQL 克隆导出并逐项对照原始逻辑 SHA-256。历史旧 SQLite 快照仅供归档，实际历史数据请使用 kuaiji_demo.sql。

本机阶段 S0/S1/S2 已关闭，S3 等待 Linux 服务器和多设备实际访问验收。登录框新调整在本机做定向验证。目标服务器部署、历史库目标迁移、Kafka 跨系统恢复、HTTPS 证书和外部网络均须在服务器复核。

## 2. 准备独立部署环境（Ubuntu，其他 systemd Linux 类似）

建议使用专用非 root 账号。示例以 /opt/accounting-v030 为应用路径、/etc/accounting-v030 为配置路径、/var/lib/accounting-v030-kafka 为数据目录。若服务器已运行旧 SQLite 校园服务，先备份其数据库和配置并保留旧入口。新版本在空闲端口、独立数据目录测试后再切换。以下命令使用 sudo，实际地址、域名及端口需要替换。

将程序包、加密数据包与 DELIVERY-SHA256SUMS 上传到具有访问权限的私有目录，密码文件经独立渠道传输。登录服务器后检查已有服务及端口。

~~~bash
uname -a
python3.12 --version
java -version
sudo ss -lntp
sudo systemctl status mysql nginx --no-pager
df -h
~~~

Ubuntu 主机缺少相应软件时，按发行版的软件源安装 Python 3.12 + venv、MySQL 8、OpenJDK 17、Nginx、GnuPG 和 curl。MySQL 8.0.23 是此前实际验收版本，目标 Linux 版本以 mysql --version 为准并进行恢复和索引核验。

~~~bash
sudo apt update
sudo apt install python3.12 python3.12-venv mysql-server openjdk-17-jre-headless nginx gnupg curl ca-certificates
id accounting || sudo useradd --system --create-home --shell /usr/sbin/nologin accounting
sudo install -d -m 0755 /opt/accounting-v030
sudo install -d -m 0750 -o root -g accounting /etc/accounting-v030
sudo install -d -m 0700 -o accounting -g accounting /var/lib/accounting-v030-kafka
~~~

请确保 /opt/accounting-v030 为空的新部署目录，在上传目录执行：

~~~bash
sha256sum -c DELIVERY-SHA256SUMS
sudo tar -xzf accounting-v030-linux.tar.gz -C /opt/accounting-v030 --strip-components=1
cd /opt/accounting-v030
sha256sum -c SHA256SUMS
sudo chown -R root:accounting /opt/accounting-v030
sudo python3.12 -m venv /opt/accounting-v030/.venv
sudo /opt/accounting-v030/.venv/bin/python -m pip install -r requirements-linux.txt
sudo /opt/accounting-v030/.venv/bin/python -m pip check
~~~

Python 依赖从软件源获取，需目标机联网或配置校方批准的镜像。代码、图像及配置模板在包内，Python 和数据库/Kafka 安装包由目标 Linux 系统安装。

## 3. 恢复敏感数据（仅授权负责人）

在私有目录处理数据包，不把 SQL、密钥或加密包密码放到网站根目录。以下用当前管理员账号执行，并按实际上传路径修改 UPLOAD_DIR。密码文件独立传输。

~~~bash
umask 077
UPLOAD_DIR="$HOME/upload"
RESTORE_DIR="$HOME/accounting-private-restore"
mkdir -p "$RESTORE_DIR"
chmod 700 "$RESTORE_DIR"
chmod 600 "$UPLOAD_DIR/PRIVATE-TRANSFER-KEY.txt"
gpg --batch --pinentry-mode loopback \
  --passphrase-file "$UPLOAD_DIR/PRIVATE-TRANSFER-KEY.txt" \
  --output "$RESTORE_DIR/data.tar.gz" \
  --decrypt "$UPLOAD_DIR/accounting-v030-private-data.tar.gz.gpg"
tar -xzf "$RESTORE_DIR/data.tar.gz" -C "$RESTORE_DIR"
(cd "$RESTORE_DIR" && sha256sum -c SHA256SUMS)
~~~

数据目录 mysql/ 有 kuaiji_platform.sql、kuaiji_demo.sql 两个逻辑备份，kafka-recovery/ 保留一致性恢复点。keys/ 含源 MySQL 应用密码、源管理员密码、kuaiji_platform 签名密钥以及旧 SQLite 历史快照解密密钥。可用源签名密钥恢复原默认库签名配置；历史库没有本轮正式运行的唯一签名密钥，若从旧 Linux 服务继续使用该库可由负责人选择其原有签名密钥，否则生成新密钥，历史密码哈希不受影响。旧 SQLite 文档与密钥用于历史快照，历史 MySQL 库已是最新数据口径。

## 4. MySQL：恢复目标库并核验

MySQL 与 Web 在同一台 Linux 时，数据库应只监听回环地址。确认正在操作目标服务器新实例，禁止直接导入非空原有库。以下假定本机管理员使用 sudo mysql（若使用密码认证，改成 mysql -u root -p）。

~~~bash
sudo mysql -e "SELECT @@hostname,@@port,@@version,@@datadir; SHOW DATABASES;"
sudo mysql -NBe "SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME IN ('kuaiji_platform','kuaiji_demo');"
~~~

上一条查询应没有这两套名称；如果已经存在，请先备份并在独立新实例恢复，SQL 文件含建表和重建表定义。

~~~bash
sudo mysql < "$RESTORE_DIR/mysql/kuaiji_platform.sql"
sudo mysql < "$RESTORE_DIR/mysql/kuaiji_demo.sql"
sudo mysql -e "SELECT COUNT(*) AS default_users FROM kuaiji_platform.auth_user; SELECT COUNT(*) AS history_users FROM kuaiji_demo.auth_user; SELECT COUNT(*) AS history_classes FROM kuaiji_demo.teaching_classroom;"
~~~

预期默认用户 1，历史用户 6054，历史班 168。建议以 kuaiji_demo 作为展示历史教学数据的目标数据库，先核验迁移与数据；如只需空白入口则选择 kuaiji_platform。一次仅启用一个应用数据库，Kafka namespace 与库名严格一致。

使用 MySQL 管理端交互创建目标数据库应用账号，以实际随机密码替换示例占位符。以下以 kuaiji_demo 为例，另一个库时把 schema 换成 kuaiji_platform。仅给日常应用所需 DML 权限，结构迁移时单独使用临时维护账号。

~~~sql
CREATE USER 'kuaiji_linux'@'127.0.0.1' IDENTIFIED BY 'REPLACE_WITH_TARGET_PASSWORD';
GRANT SELECT, INSERT, UPDATE, DELETE ON kuaiji_demo.* TO 'kuaiji_linux'@'127.0.0.1';
CREATE USER 'kuaiji_migrate'@'127.0.0.1' IDENTIFIED BY 'REPLACE_WITH_TEMP_MAINTENANCE_PASSWORD';
GRANT ALL PRIVILEGES ON kuaiji_demo.* TO 'kuaiji_migrate'@'127.0.0.1';
~~~

使用交互 mysql 管理端时不要将真实密码写进公共日志或命令参数。清理交互历史按服务器运维规范处理。原始 SQL 逻辑备份不包含 MySQL 系统用户，目标数据库账号由此独立建立。

## 5. Kafka：恢复同一备份点

安装 Kafka 4.1.2，Java 17 或以上；保持 Kafka 9092/9093、MySQL 3306 和内部 Web 18001/18002 不对校园网开放。确认无其他 Kafka 使用相同端口、目录及服务名。从 Apache 官方档案下载并校验发行文件。

~~~bash
cd "$HOME"
curl -fLO https://archive.apache.org/dist/kafka/4.1.2/kafka_2.13-4.1.2.tgz
curl -fLO https://archive.apache.org/dist/kafka/4.1.2/kafka_2.13-4.1.2.tgz.sha512
expected=$(grep -Eo '[0-9a-fA-F]{128}' kafka_2.13-4.1.2.tgz.sha512 | head -n1)
actual=$(sha512sum kafka_2.13-4.1.2.tgz | cut -d' ' -f1)
test -n "$expected" && test "${expected,,}" = "$actual"
sudo test ! -e /opt/kafka-4.1.2
sudo tar -xzf kafka_2.13-4.1.2.tgz -C /opt
sudo mv /opt/kafka_2.13-4.1.2 /opt/kafka-4.1.2
sudo install -m 0640 -o root -g accounting /opt/accounting-v030/deploy/linux/kafka.properties /etc/accounting-v030/kafka.properties
sudo test -z "$(sudo ls -A /var/lib/accounting-v030-kafka)"
sudo cp -a "$RESTORE_DIR/kafka-recovery/." /var/lib/accounting-v030-kafka/
sudo chown -R accounting:accounting /var/lib/accounting-v030-kafka
sudo grep -E '^node.id=|^cluster.id=' /var/lib/accounting-v030-kafka/meta.properties
~~~

须显示 node.id=1、cluster.id=2nin_tKl7km36Lf5N8QTKA。上述恢复是已有 KRaft 集群数据，直接启动；不要执行 kafka-storage.sh format。目标机如果使用完全新库、新消息集群，则只能在空目录初始化新集群，命令参照 Kafka 官方 4.1 Quick Start，具体恢复流程使用本次冷备。

~~~bash
sudo install -m 0644 /opt/accounting-v030/deploy/linux/accounting-v030-kafka.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start accounting-v030-kafka
sudo systemctl status accounting-v030-kafka --no-pager
/opt/kafka-4.1.2/bin/kafka-topics.sh --bootstrap-server 127.0.0.1:9092 --list
/opt/kafka-4.1.2/bin/kafka-consumer-groups.sh --bootstrap-server 127.0.0.1:9092 --all-groups --describe
~~~

如 Kafka 跨平台恢复启动异常，保留原始包和日志，停止目标独立实例并检查磁盘权限、meta.properties、log.dirs、node.id 与版本；现场验收前不要重置消费位点或清空消息。

## 6. 配置应用、核对迁移并启动

~~~bash
sudo install -m 0640 -o root -g accounting \
  /opt/accounting-v030/deploy/linux/accounting.env.example \
  /etc/accounting-v030/accounting.env
sudoedit /etc/accounting-v030/accounting.env
~~~

填写实际公网或校园入口的完整 origin（例如受控校园 HTTP 入口 http://192.168.25.252:8444 或 HTTPS 域名 https://training.example.edu），不加尾部斜线。设置 ACCOUNTING_MYSQL_DATABASE 与 ACCOUNTING_KAFKA_NAMESPACE 为同一个库名，填目标账号及密码。首次使用新签名密钥可由 Python secrets.token_urlsafe(64) 生成，安全保存；恢复默认库时可使用数据包中的 source-kuaiji_platform-campus-secret。保持同一实例的密钥持久化。不要将原 MySQL root 密码放入应用环境。

以下命令以独立服务账号加载私有环境：

~~~bash
sudo -u accounting bash -c 'set -a; source /etc/accounting-v030/accounting.env; set +a; cd /opt/accounting-v030; .venv/bin/python manage.py check; .venv/bin/python manage.py showmigrations teaching; .venv/bin/python manage.py migrate --plan'
~~~

kuaiji_demo 的预期待执行迁移为 0014_command_receipt、0015_rejected_message、0016_statistics_indexes、0017_command_receipt_fingerprint。默认库应无待迁移。迁移仅在新恢复的目标库执行，先对该库再做逻辑备份，确认计划中的目标、迁移范围与现场授权一致。使用维护账号运行迁移后恢复应用账号：

~~~bash
sudo -u accounting bash
set -a
source /etc/accounting-v030/accounting.env
set +a
cd /opt/accounting-v030
export ACCOUNTING_MYSQL_USER=kuaiji_migrate
read -rsp '目标维护账号密码: ' ACCOUNTING_MYSQL_PASSWORD; echo
export ACCOUNTING_MYSQL_PASSWORD
.venv/bin/python manage.py migrate --plan
.venv/bin/python manage.py migrate
.venv/bin/python manage.py migrate --check
unset ACCOUNTING_MYSQL_PASSWORD
exit
~~~

核验完成后在 MySQL 管理端撤销临时维护账号。登录需要负责人已授权的历史账号；若新目标库没有可用管理员，使用交互式 createsuperuser 创建管理员。旧数据迁移后重新核对账号、班级、任务、业务表及 0016/0017 结构。

~~~bash
sudo -u accounting bash -c 'set -a; source /etc/accounting-v030/accounting.env; set +a; cd /opt/accounting-v030; .venv/bin/python manage.py check --deploy --fail-level ERROR; .venv/bin/python manage.py migrate --check; .venv/bin/python manage.py kafka_consumer --check'
sudo install -m 0644 /opt/accounting-v030/deploy/linux/accounting-v030-consumer.service /etc/systemd/system/
sudo install -m 0644 /opt/accounting-v030/deploy/linux/accounting-v030-web@.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start accounting-v030-consumer
sudo systemctl start accounting-v030-web@18001 accounting-v030-web@18002
sudo systemctl status accounting-v030-consumer accounting-v030-web@18001 accounting-v030-web@18002 --no-pager
~~~

探测在独立 probe topic 产生验证消息。若目标数据库迁移未完成，Web/消费者的服务启动检查会失败。HTTP 配置下 Django 部署检查会报告未使用 TLS 的相关提示，HTTPS 正式域名应采用 HTTPS 模板与安全 Cookie。

## 7. Nginx 校园入口及 HTTPS

在当前 Nginx 设置中选择一个模板，将其实际 bind 地址、端口、域名、证书路径替换为服务器值。校园 HTTP 模板仅用于受控网络现场验收，正式公网与账号登录使用 HTTPS。既有 Nginx 虚拟主机和旧端口必须保留到切换批准；如果 8443 已有服务，示例使用 8444。两个模板选择其一，禁止同时复制相同 upstream 名。HTTPS 模板如需 80 重定向，按目标机现有监听规则另行配置。

~~~bash
sudo cp /opt/accounting-v030/deploy/linux/nginx-campus.conf.example /etc/nginx/conf.d/accounting-v030.conf
sudoedit /etc/nginx/conf.d/accounting-v030.conf
sudo nginx -t
sudo systemctl reload nginx
~~~

只按校方授权开放真正需要的 Nginx 端口（例如 TCP 8444 或 443），限制来源校园网段；内部 Waitress、Kafka 和 MySQL 端口保持回环。云安全组、校内 ACL 与系统防火墙均须核验。不要覆盖现有 SSH、Nginx 及其他服务策略。

## 8. 上线核验和正常停止

先本机请求真实配置的 URL（HTTPS 使用实际证书校验），再用手机与另一台电脑从校园网访问，分别记录登录、角色工作台、班级/任务等授权业务操作。确认本地服务状态，检查没有 500、异常重启，Kafka 业务组 lag=0。记录数据库备份恢复、历史行数和消费位点。通过后才启用开机启动并按校方部署方案切换入口。

~~~bash
sudo ss -lntp
sudo journalctl -u accounting-v030-consumer -u accounting-v030-web@18001 -u accounting-v030-web@18002 -n 100 --no-pager
/opt/kafka-4.1.2/bin/kafka-consumer-groups.sh --bootstrap-server 127.0.0.1:9092 --all-groups --describe
sudo systemctl enable accounting-v030-kafka accounting-v030-consumer accounting-v030-web@18001 accounting-v030-web@18002
~~~

需要停服备份时先从 Nginx 拒绝新业务请求并等待页面保存。依次停止两个 Web（SIGTERM 优雅排空请求），保持消费者继续工作直到 lag=0，再停消费者和 Kafka，按目标 MySQL 自身维护窗口正常停止数据库或进行批准的逻辑备份。Kafka 必须正常退出再复制数据目录。

~~~bash
sudo systemctl stop accounting-v030-web@18001 accounting-v030-web@18002
/opt/kafka-4.1.2/bin/kafka-consumer-groups.sh --bootstrap-server 127.0.0.1:9092 --all-groups --describe
# 核对 lag=0 后：
sudo systemctl stop accounting-v030-consumer
sudo systemctl stop accounting-v030-kafka
~~~

备份与回退以新旧应用配置、MySQL 逻辑备份及同一 Kafka 冷备为整体恢复点。不得把混合恢复点拼接为同一版本。旧服务保留，可在批准切换前回到原入口。若新服务已经产生真实业务写入，则先停写并对账，再决定如何回退。

官方参考：
- Kafka 4.1 快速开始：https://kafka.apache.org/41/getting-started/quickstart/
- Waitress 3.0.2 代理参数：https://docs.pylonsproject.org/projects/waitress/en/stable/arguments.html
- Django 5.2 部署核对：https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/
