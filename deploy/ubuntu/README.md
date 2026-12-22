# Ubuntu 首次部署

## 校园网部署与单点登录申请

已部署主机的校园网首页为 [教学平台](http://192.168.25.252:8443/)，未登录时由应用跳转到登录页。PC 和移动端共用首页。[SWUT 申请材料](../../docs/swut/)含 Word、PDF 和网中网[官网原图](https://netinnet.cn/cdn/static/images/new/logo.png)。首页地址用于门户入口，单点登录协议和回调地址仍需另行对接。

[campus-http.sh](campus-http.sh) 适用于已配置的校内 Ubuntu 主机，依赖 ~/deployment/accounting、~/deployment/venv312、~/private/accounting.env 和 ~/accounting-data/accounting.sqlite3。脚本单独生成 settings_campus.py，保留原生产配置。HTTP 传输未加密，仅限经批准的受控网络。现有实例用 systemctl --user status accounting-campus.service 查看状态，已占用 8443 时不要重复启动。

**下文的首次恢复步骤仅适用于仓库原有的 84 班历史快照。** 校内现用库含 168 个班，其数据库、备份、密钥和账号清单均不随本次更新提交。维护已有实例请使用该实例的受控备份，不要重新执行首次恢复。

## 原有快照的首次恢复

在代码根目录执行，使用独立的非 root 服务账号。目标机须有 Python 3.12、venv 和 GnuPG 2.2 以上版本。先确认主机、域名和 HTTPS 反代配置。将单独保管的 history.pass 通过受控文件传输放入服务账号的私有目录，权限设为 600。数据库含教学成绩，仅供授权人员恢复。

以下示例使用服务账号的主目录。将域名改为实际教学域名。为服务生成独立密钥并将其持久存入主机的服务环境配置，重启沿用同一密钥。

```bash
set -eu
umask 077
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-production.txt
python -m pip check
export DJANGO_SETTINGS_MODULE=platform_config.settings_production
export ACCOUNTING_PUBLIC_HOST=training.example.org
export ACCOUNTING_DATA_DIR="$HOME/accounting-data"
export ACCOUNTING_STATIC_ROOT="$HOME/accounting-static"
export HISTORY_KEY_FILE="$HOME/private/history.pass"
mkdir -p "$ACCOUNTING_DATA_DIR" "$ACCOUNTING_STATIC_ROOT"
test -s "$HISTORY_KEY_FILE"
test -n "${ACCOUNTING_SECRET_KEY:?请先通过服务环境设置生产密钥}"
python deploy/ubuntu/restore.py
unset HISTORY_KEY_FILE
python manage.py check --deploy --fail-level ERROR
python manage.py migrate --check
python manage.py collectstatic --noinput
python manage.py changepassword real-T01
python -m platform_config.serve_production --port 8000
```

恢复程序会拒绝覆盖已有库。只在首次安装时恢复。3,030 个账号已清除密码和最近登录时间，原登录会话为零。上述命令只为第一名教师交互设置密码，其余账号在启用前逐一设置独立密码。启动后通过 HTTPS 验证教师和学生页面、班级与成绩，再接入常驻服务。代理需能读取静态目录，数据和密钥目录始终私有。

详见[生产配置和反向代理](../../docs/release-deployment.md)及[备份与恢复](../../docs/release-upgrade-restore.md)。
