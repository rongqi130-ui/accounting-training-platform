#!/bin/bash
set -eu
umask 077
cd "$HOME/deployment/accounting"
py="$HOME/deployment/venv312/bin/python"
test -s "$HOME/accounting-data/accounting.sqlite3"
test -x "$py"
# The public host is configurable (set ACCOUNTING_PUBLIC_HOST in accounting.env
# or the environment); no campus IP is hardcoded. The listener binds to this
# host so only that address is reachable, while Django ALLOWED_HOSTS and
# CSRF_TRUSTED_ORIGINS are derived from it.
set -a
source "$HOME/private/accounting.env"
set +a
PUBLIC_HOST="${ACCOUNTING_PUBLIC_HOST:-}"
if [ -z "$PUBLIC_HOST" ]; then
    echo "ACCOUNTING_PUBLIC_HOST must be set (in accounting.env or environment)"; exit 1
fi
export ACCOUNTING_PUBLIC_HOST
if ss -H -lnt 'sport = :8443' | grep -q .; then
    echo "8443 busy: stop the old preview first"; exit 1
fi
set -a
export DJANGO_SETTINGS_MODULE=platform_config.settings_campus
set +a
test "$ACCOUNTING_DATA_DIR" = "$HOME/accounting-data"
tmp=$(mktemp)
trap 'rm -f -- "$tmp"' EXIT
cat > "$tmp" <<PY
from .settings_production import *

ALLOWED_HOSTS = ["${PUBLIC_HOST}"]
CSRF_TRUSTED_ORIGINS = ["http://${PUBLIC_HOST}:8443"]
SECURE_PROXY_SSL_HEADER = None
SECURE_SSL_REDIRECT = False
SECURE_HSTS_SECONDS = 0
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SESSION_COOKIE_NAME = "campus_sessionid"
CSRF_COOKIE_NAME = "campus_csrftoken"
PY
cfg=platform_config/settings_campus.py
if [ -e "$cfg" ]; then
    cmp "$tmp" "$cfg" || exit 1
else
    install -m 600 "$tmp" "$cfg"
fi
"$py" manage.py check
"$py" manage.py migrate --check
unit=accounting-campus.service
if systemctl --user show-environment >/dev/null 2>&1; then
    mkdir -p "$HOME/.config/systemd/user"
    dest="$HOME/.config/systemd/user/$unit"
    cat > "$tmp" <<UNIT
[Unit]
Description=Campus Accounting HTTP
ConditionFileNotEmpty=%h/accounting-data/accounting.sqlite3
[Service]
WorkingDirectory=%h/deployment/accounting
EnvironmentFile=%h/private/accounting.env
ExecStart=/usr/bin/env DJANGO_SETTINGS_MODULE=platform_config.settings_campus ACCOUNTING_PUBLIC_HOST=${PUBLIC_HOST} %h/deployment/venv312/bin/python -m waitress --listen=${PUBLIC_HOST}:8443 --max-request-body-size=3145728 platform_config.wsgi:application
Restart=on-failure
RestartSec=10
UMask=0077
[Install]
WantedBy=default.target
UNIT
    if [ -e "$dest" ]; then
        cmp "$tmp" "$dest" || exit 1
    else
        install -m 600 "$tmp" "$dest"
    fi
    systemctl --user daemon-reload
    systemctl --user start "$unit"
    mode=systemd
else
    nohup "$py" -m waitress --listen="${PUBLIC_HOST}:8443" --max-request-body-size=3145728 platform_config.wsgi:application >> "$HOME/deployment/campus.log" 2>&1 </dev/null &
    pid=$!
    echo "$pid" > "$HOME/deployment/campus.pid"
    mode=nohup
fi
echo "Mode: $mode"
url="http://${PUBLIC_HOST}:8443"
for i in {1..12}; do
    sleep 1
    if curl --noproxy '*' -fsS --max-time 4 "$url/login/" -o "$tmp" 2>/dev/null &&
       grep -q 'name="csrfmiddlewaretoken"' "$tmp" &&
       grep -q 'name="username"' "$tmp" &&
       ! grep -qi '<input disabled' "$tmp" &&
       [ "$(curl --noproxy '*' -sS --max-time 4 -o /dev/null -w '%{http_code}' "$url/")" = 302 ]; then
        if [ "$mode" = systemd ]; then
            systemctl --user is-active "$unit"
            systemctl --user enable "$unit"
            loginctl show-user "$(id -un)" -p Linger || true
        else
            kill -0 "$pid"
        fi
        echo "READY $url/login/"
        exit 0
    fi
done
if [ "$mode" = systemd ]; then
    systemctl --user stop "$unit"
    journalctl --user -u "$unit" -n 10 --no-pager || true
else
    kill "$pid" 2>/dev/null || true
    tail -10 "$HOME/deployment/campus.log"
fi
exit 1
