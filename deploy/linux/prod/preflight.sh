#!/usr/bin/env bash
# Read-only preflight for the campus server before the approved maintenance window.
# It performs no writes, installs nothing, stops nothing and never prints secret values.
set -u

APP_DIR="${APP_DIR:-$HOME/accounting-v030}"
ENV_FILE="${ENV_FILE:-$HOME/accounting-runtime/accounting.env}"
# The public host/origin is read from ACCOUNTING_PUBLIC_ORIGIN in ENV_FILE;
# no campus IP is hardcoded. Probes target the loopback Nginx listener.
MYSQL_CNF="${MYSQL_CNF:-$HOME/accounting-runtime/mysql-admin.cnf}"

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ] && [ -S "$XDG_RUNTIME_DIR/bus" ]; then
    export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
fi

section() { printf '\n=== %s ===\n' "$1"; }
run() { printf '$ %s\n' "$*"; "$@" 2>&1 || true; }

section "HOST"
run hostname
run date -Is
run id
run uname -a

section "LISTENING PORTS (read-only)"
run ss -ltnp
for port in 8444 8001 8002 8443 8000 13326 9092 9093; do
    line=$(ss -ltnp 2>/dev/null | awk -v p=":$port" 'index($4,p)>0' || true)
    if [ -n "$line" ]; then
        printf 'PORT %s OCCUPIED: %s\n' "$port" "$line"
    else
        printf 'PORT %s FREE\n' "$port"
    fi
done

section "NGINX (read-only)"
if command -v nginx >/dev/null 2>&1; then
    run nginx -v
    run systemctl is-active nginx
    run systemctl is-enabled nginx
    run nginx -T
else
    echo "NGINX_NOT_INSTALLED"
    run dpkg -l nginx nginx-core nginx-common
fi

section "USER SERVICES"
run systemctl --user list-units --type=service --all --no-pager
for unit in accounting-campus.service accounting-web.service accounting-consumer.service accounting-kafka.service accounting-mysql.service; do
    printf -- '-- %s --\n' "$unit"
    systemctl --user show "$unit" -p Id -p LoadState -p ActiveState -p SubState -p MainPID \
        -p ExecMainStartTimestamp -p FragmentPath -p DropInPaths 2>&1 || true
done
run ls -la "$HOME/.config/systemd/user"
run systemctl --user cat accounting-campus.service
run systemctl --user cat accounting-web.service

section "LEGACY AND WEB PROCESSES"
ps -eo pid,ppid,user,lstart,cmd 2>/dev/null | grep -E 'deployment|serve_production|serve_campus|serve_linux|waitress|nginx' | grep -v grep || true
for pid in $(ps -eo pid,cmd 2>/dev/null | grep -E 'deployment/venv312|serve_campus|serve_linux' | grep -v grep | awk '{print $1}'); do
    echo "-- pid $pid --"
    echo -n "cwd: "; readlink "/proc/$pid/cwd" 2>/dev/null || true
    echo -n "exe: "; readlink "/proc/$pid/exe" 2>/dev/null || true
    echo -n "cmdline: "; tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true; echo
    grep -E '^(Name|Pid|PPid):' "/proc/$pid/status" 2>/dev/null || true
done

section "ENV KEYS (values redacted)"
if [ -r "$ENV_FILE" ]; then
    awk -F= '/^[A-Za-z_][A-Za-z0-9_]*=/{print $1}' "$ENV_FILE" | sort
    origin=$(awk -F= '$1=="ACCOUNTING_PUBLIC_ORIGIN"{print substr($0, index($0,"=")+1)}' "$ENV_FILE")
    printf 'ACCOUNTING_PUBLIC_ORIGIN=%s\n' "$origin"
    settings=$(awk -F= '$1=="DJANGO_SETTINGS_MODULE"{print substr($0, index($0,"=")+1)}' "$ENV_FILE")
    printf 'DJANGO_SETTINGS_MODULE=%s\n' "$settings"
    db=$(awk -F= '$1=="ACCOUNTING_MYSQL_DATABASE"{print substr($0, index($0,"=")+1)}' "$ENV_FILE")
    ns=$(awk -F= '$1=="ACCOUNTING_KAFKA_NAMESPACE"{print substr($0, index($0,"=")+1)}' "$ENV_FILE")
    printf 'DB=%s KAFKA_NAMESPACE=%s\n' "$db" "$ns"
    [ "$db" = "$ns" ] && echo "DB_NAMESPACE_MATCH=yes" || echo "DB_NAMESPACE_MATCH=no"
else
    echo "ENV_FILE_NOT_READABLE: $ENV_FILE"
fi

section "APP FILES AND HASHES (read-only)"
run ls -la "$APP_DIR"
for file in platform_config/serve_linux.py platform_config/settings_linux_mysql.py platform_config/settings.py \
            platform_config/db_errors.py platform_config/db_busy.py teaching/services.py teaching/book_api.py \
            deploy/linux/prod/accounting-web@.service deploy/linux/prod/nginx-campus.conf; do
    if [ -f "$APP_DIR/$file" ]; then
        sha256sum "$APP_DIR/$file"
    else
        echo "MISSING $file"
    fi
done
if [ -x "$APP_DIR/.venv/bin/python" ]; then
    if ! (
        set -a &&
        source "$ENV_FILE" &&
        set +a &&
        [ "${DJANGO_SETTINGS_MODULE:-}" = "platform_config.settings_linux_mysql" ] &&
        cd "$APP_DIR" &&
        "$APP_DIR/.venv/bin/python" manage.py check
    ); then
        echo "LINUX_MYSQL_CHECK_FAILED"
    fi
fi

section "DATABASE AND KAFKA (read-only)"
if [ -x "$HOME/accounting-runtime/mysql/bin/mysqladmin" ] && [ -r "$MYSQL_CNF" ]; then
    export LD_LIBRARY_PATH="$HOME/accounting-runtime/compat/lib/x86_64-linux-gnu:$HOME/accounting-runtime/compat/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    run "$HOME/accounting-runtime/mysql/bin/mysqladmin" --defaults-file="$MYSQL_CNF" ping
    run "$HOME/accounting-runtime/mysql/bin/mysql" --defaults-file="$MYSQL_CNF" -NBe \
        "SELECT VERSION(), @@global.innodb_lock_wait_timeout, @@transaction_isolation;"
fi
if [ -x "$HOME/accounting-runtime/kafka/bin/kafka-topics.sh" ]; then
    run "$HOME/accounting-runtime/kafka/bin/kafka-topics.sh" --bootstrap-server 127.0.0.1:9092 --list
    run "$HOME/accounting-runtime/kafka/bin/kafka-consumer-groups.sh" --bootstrap-server 127.0.0.1:9092 \
        --group "accounting.kuaiji_demo.practice.draft.v1.writer" --describe
fi

section "CURRENT HTTP ENTRY (read-only GET)"
if command -v curl >/dev/null 2>&1; then
    run curl -sS -m 8 -o /dev/null -w 'login_status=%{http_code} time=%{time_total}\n' \
        "http://127.0.0.1:8444/login/"
fi

section "RESOURCES"
run df -h "$HOME" "$APP_DIR"
run free -m
run nproc
run uptime

section "BACKUP SPACE"
run ls -ld "$HOME/accounting-backups"
