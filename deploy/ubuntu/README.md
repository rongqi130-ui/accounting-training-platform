# Ubuntu 首次部署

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
