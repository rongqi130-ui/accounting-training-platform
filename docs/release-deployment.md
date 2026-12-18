# V0.3.0 部署准备

V0.3.0 的动态账套、账簿和 K0 服务使用 SQLite 特定的读取和事务机制。生产形态为单主机应用、同机反向代理、持久化本地 SQLite。将数据库置于应用服务账号私有目录，所在文件系统须支持 SQLite 锁。正式服务器、域名、证书、服务账号及课堂并发容量由发布审批确认。

## 运行环境

| 组件 | 验收环境 |
| --- | --- |
| Python | CPython 3.12.14 |
| SQLite | 3.53.1 |
| Django | 5.2.20 |
| Pillow | 12.3.0 |
| pypdf | 7.3.0 |
| Waitress | 3.0.2 |

在目标主机创建独立虚拟环境并安装 [生产依赖](../requirements-production.txt)。Python 3.10 已结束上游支持，生产运行使用仍维护的 Python 3.12。待升级的依赖版本需要在授权窗口以实际候选复测。[Python 版本维护状态](https://devguide.python.org/versions/)

```console
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-production.txt
.venv/bin/python -m pip check
```

在 Windows 上，虚拟环境解释器为 `.venv\Scripts\python.exe`。生产、验收和本地演示使用不同服务账号或数据目录、数据库路径和密钥。生产启动使用 `platform_config.settings_production`，其 `DEBUG` 固定关闭。服务进程和管理命令的环境变量由运维通过密钥托管或权限受限的服务配置传入。

| 环境变量 | 部署值 |
| --- | --- |
| `DJANGO_SETTINGS_MODULE` | `platform_config.settings_production` |
| `ACCOUNTING_SECRET_KEY` | 独立的随机密钥，至少 50 字符。保留密钥的受控备份 |
| `ACCOUNTING_PUBLIC_HOST` | 单一 HTTPS 教学域名，填写不带协议及端口的完整域名 |
| `ACCOUNTING_DATA_DIR` | 已存在的私有绝对路径，数据库为此目录下的 `accounting.sqlite3` |
| `ACCOUNTING_STATIC_ROOT` | 独立的静态输出绝对路径，供代理读取 |

允许的 Host 及 HTTPS CSRF Origin 由同一个正式域名派生。生产启用安全 Cookie、HTTPS 跳转及主域 HSTS。发布前检查真实域名行为。HSTS 子域和 preload 需对整域做额外确认，本候选保留 Django 的 `security.W005` 与 `security.W021` 可选提示。[Django 部署清单](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/)

## 启动与静态资源

先在隔离目录完成 [数据库升级与恢复演练](release-upgrade-restore.md)，再核对输出的迁移链及生产警告。正式迁移命令在批准窗口使用批准的数据路径执行。

```console
python manage.py check --deploy --fail-level ERROR
python manage.py makemigrations --check --dry-run
python manage.py collectstatic --noinput
python -m platform_config.serve_production --port 8000
```

静态收集在本候选成功退出并输出 0 个文件。当前正式页面的主要样式和脚本由模板提供。反向代理只映射 `/static/` 到静态目录，教学原始凭证通过带权限校验的业务路由读取。附件的原始字节在 SQLite 的 `teaching_casedocumentattachment` 表中，不能把数据目录映射为静态或媒体文件目录。

WSGI 入口是 `platform_config.wsgi:application`，提供 Waitress 启动器并绑定 `127.0.0.1`。ASGI 入口是 `platform_config.asgi:application`，本轮验证了载入，生产服务验收采用 Waitress。可将 WSGI 启动器配置为受服务管理器监管的非管理员进程。[Django WSGI 部署](https://docs.djangoproject.com/en/5.2/howto/deployment/wsgi/)

## HTTPS 与反向代理

- 证书和密钥由反向代理管理。外部 HTTP 转向正式 HTTPS 域名。默认虚拟主机拒绝未配置的 Host。
- 反向代理连到 `127.0.0.1:8000`，传递已校验的 Host，并覆盖来自客户端的 `X-Forwarded-Proto`。上游保持回环绑定。
- 上传请求限制可设为 3 MiB。应用内单份原始凭证附件上限仍为 2 MiB。按校方隐私要求保留访问日志，避免记录 Cookie、请求体、教学作答及凭证内容。
- 应用警告和错误写入标准错误，交由服务管理器收集和轮转。代理记录状态码、延迟和有限的请求标识。观察 SQLite 锁争用以及提交耗时，再确定课堂并发容量。

以下为 HTTPS 虚拟主机内的 Nginx 片段。域名、证书路径和静态路径需由目标环境替换。

```nginx
server_name accounting.example.edu;
client_max_body_size 3m;

location /static/ {
    alias /var/lib/accounting/static/;
}

location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

发布窗口应验证代理后的 HTTPS、CSRF、安全 Cookie、错误日志、附件下载和备份计划。回环 Waitress 演练验证了 HTTP 跳转、代理格式请求下的登录页、未知 Host 拒绝和跨源 POST 拒绝。公开域名的 TLS、证书链、代理及课堂负载仍需现场核验。[SQLite 并发说明](https://docs.djangoproject.com/en/5.2/ref/databases/#sqlite-notes)

## 演示资源与生产隔离

- `start-demo.ps1` 与 `platform_config.settings_demo` 仅用于本地隔离运行：数据库固定在独立状态目录（默认 `.demo-state\usage.sqlite3`），不读取仓库根目录 `db.sqlite3`，也不依赖其他开发仓库的运行数据库。
- `seed_teaching_demo` 仅用于隔离演示环境，要求显式 `--confirm-isolated-demo`；在 `platform_config.settings_production` 下会直接拒绝执行。正式生产环境不得初始化演示账号、演示班级、演示任务或演示成绩，部署流程中不要调用该命令。
- 演示密码仅通过交互输入或环境变量 `TEACHING_DEMO_PASSWORD` 传入，仅对新建演示账号生效；密码、`.demo-state/`、`db.sqlite3` 与运行产物均不纳入版本控制。
- 生产部署继续使用 `platform_config.settings_production`、Waitress 启动器与反向代理；生产数据目录必须与任何本地演示状态目录分离。
- 最终版本说明与验收记录见 [V0.3.0 最终版本说明](release-v0.3.0-final.md) 与 [RELEASE-FINAL-INT 最终验收报告](release-final-acceptance.md)。
