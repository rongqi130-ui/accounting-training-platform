#!/usr/bin/env bash
# Maintenance-window switch: Nginx 8444 -> Waitress 127.0.0.1:8001 + 8002.
# Does nothing without --apply. Requires a verified P4 backup directory.
# Never stops or deletes the legacy 8443/8000 deployment; only the unit that
# currently owns 8444 (--old-unit) is stopped, and it is restored by rollback.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${APP_DIR:-$HOME/accounting-v030}"
ENV_FILE="${ENV_FILE:-$HOME/accounting-runtime/accounting.env}"
# Local probe target only. The public host/origin is taken from
# ACCOUNTING_PUBLIC_ORIGIN in ENV_FILE; no campus IP is hardcoded.
PROBE_HOST="${PROBE_HOST:-127.0.0.1}"
NGINX_CONF="${NGINX_CONF:-/etc/nginx/conf.d/accounting-v030.conf}"
USER_UNIT_DIR="${USER_UNIT_DIR:-$HOME/.config/systemd/user}"
OLD_UNIT=""
BACKUP_DIR=""
APPLY=0

usage() {
    cat <<'EOF'
Usage: deploy-nginx-dual-waitress.sh --apply --old-unit UNIT --backup-dir DIR
  --apply               Actually change the service topology (default is dry-run plan only).
  --old-unit UNIT       Existing user unit currently owning 8444 (e.g. accounting-campus.service).
  --backup-dir DIR      P4 backup directory containing the marker file BACKUP-VERIFIED.
Environment overrides: APP_DIR, ENV_FILE, PROBE_HOST, NGINX_CONF, USER_UNIT_DIR
The public host/origin is read from ACCOUNTING_PUBLIC_ORIGIN in ENV_FILE.
EOF
}
while [ $# -gt 0 ]; do
    case "$1" in
        --apply) APPLY=1; shift ;;
        --old-unit) OLD_UNIT="${2:-}"; shift 2 ;;
        --backup-dir) BACKUP_DIR="${2:-}"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown argument: $1" >&2; usage >&2; exit 2 ;;
    esac
done

if [ "$APPLY" -ne 1 ]; then
    cat <<EOF
DRY RUN ONLY (no changes):
  1. Verify preflight.sh: 8001/8002 free, 8444 owned by ${OLD_UNIT:-<--old-unit>}, nginx installed.
  2. Install $USER_UNIT_DIR/accounting-web@.service and start accounting-web@8001 + @8002.
  3. Check http://127.0.0.1:8001/login/ and :8002/login/ return 200.
  4. Disable and stop ${OLD_UNIT:-<--old-unit>} (only the 8444 owner).
  5. Install $NGINX_CONF and reload/start nginx; verify http://$PROBE_HOST:8444/login/ 200.
  6. On any failure call rollback-to-single-waitress.sh automatically.
EOF
    exit 0
fi

if [ -z "$OLD_UNIT" ] || [ -z "$BACKUP_DIR" ]; then
    echo "REFUSE: --old-unit and --backup-dir are required with --apply." >&2
    exit 2
fi
if [ ! -f "$BACKUP_DIR/BACKUP-VERIFIED" ]; then
    echo "REFUSE: $BACKUP_DIR/BACKUP-VERIFIED missing; complete the approved P4 backup first." >&2
    exit 3
fi
if [ ! -f "$SCRIPT_DIR/accounting-web@.service" ] || [ ! -f "$SCRIPT_DIR/nginx-campus.conf" ]; then
    echo "REFUSE: deployment templates missing next to this script." >&2
    exit 4
fi
if ! grep -Eq '^[[:space:]]*listen 8444;[[:space:]]*$' "$SCRIPT_DIR/nginx-campus.conf"; then
    echo "REFUSE: nginx-campus.conf must have an unbound 'listen 8444;' (all interfaces); edit the template first." >&2
    exit 4
fi
if ! command -v nginx >/dev/null 2>&1; then
    echo "REFUSE: nginx is not installed; install it only in the approved window." >&2
    exit 5
fi
for port in 8001 8002; do
    if ss -ltn 2>/dev/null | awk '{print $4}' | grep -Eq "[:.]$port\$"; then
        echo "REFUSE: loopback port $port is already in use." >&2
        exit 6
    fi
done
if ! systemctl --user is-active --quiet "$OLD_UNIT"; then
    echo "REFUSE: old unit $OLD_UNIT is not active." >&2
    exit 7
fi
# The explicitly selected unit must own the campus listener and must not
# also own either protected legacy listener.
OLD_PID=$(systemctl --user show "$OLD_UNIT" -p MainPID --value)
if ! [[ "$OLD_PID" =~ ^[1-9][0-9]*$ ]] ||
    ! ss -ltnp | awk -v pid="$OLD_PID" '
        $0 ~ ("pid=" pid "([,)]|$)") {
            if ($4 ~ /:8444$/) campus=1
            if ($4 ~ /:(8443|8000)$/) legacy=1
        }
        END { exit !(campus && !legacy) }
    '; then
    echo "REFUSE: selected unit does not exclusively own the campus listener (8444) relative to protected legacy ports." >&2
    exit 7
fi
origin=$(awk -F= '$1=="ACCOUNTING_PUBLIC_ORIGIN"{print substr($0, index($0,"=")+1)}' "$ENV_FILE")
# Any explicit http(s) origin on port 8444 is acceptable; no campus IP is fixed.
if ! [[ "$origin" =~ ^https?://[^/*]+:8444$ ]]; then
    echo "REFUSE: ACCOUNTING_PUBLIC_ORIGIN ($origin) must be http(s)://<host>:8444 without a wildcard or trailing slash." >&2
    exit 8
fi
# Use the same explicit Linux/MySQL profile as the user service, even when
# the operator's login shell has not loaded accounting.env.
if ! (
    set -a &&
    source "$ENV_FILE" &&
    set +a &&
    [ "${DJANGO_SETTINGS_MODULE:-}" = "platform_config.settings_linux_mysql" ] &&
    cd "$APP_DIR" &&
    "$APP_DIR/.venv/bin/python" manage.py migrate --check >/dev/null 2>&1
); then
    echo "REFUSE: Linux/MySQL manage.py migrate --check failed." >&2
    exit 9
fi

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ] && [ -S "$XDG_RUNTIME_DIR/bus" ]; then
    export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
fi

SNAPSHOT="$BACKUP_DIR/deploy-snapshot-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$SNAPSHOT"
chmod 700 "$SNAPSHOT"
{
    date -Is
    systemctl --user list-units --type=service --all --no-pager || true
    systemctl --user cat "$OLD_UNIT" || true
    systemctl --user cat accounting-web.service 2>/dev/null || true
    ss -ltnp || true
    ps -eo pid,ppid,user,cmd || true
} > "$SNAPSHOT/before.txt" 2>&1
sha256sum "$ENV_FILE" > "$SNAPSHOT/env.sha256" 2>/dev/null || true
if command -v nginx >/dev/null 2>&1; then
    nginx -T > "$SNAPSHOT/nginx-before.txt" 2>&1 || true
fi
if [ -f "$USER_UNIT_DIR/accounting-web@.service" ]; then
    cp -p "$USER_UNIT_DIR/accounting-web@.service" "$SNAPSHOT/accounting-web@.service.before"
fi
if [ -f "$NGINX_CONF" ]; then
    cp -p "$NGINX_CONF" "$SNAPSHOT/nginx-campus.conf.before"
fi
NGINX_WAS_ACTIVE=0
if systemctl is-active --quiet nginx 2>/dev/null; then NGINX_WAS_ACTIVE=1; fi
printf 'NGINX_WAS_ACTIVE=%s\n' "$NGINX_WAS_ACTIVE" > "$SNAPSHOT/state.txt"

SWITCHED=0
rollback() {
    echo "Deployment failed; invoking rollback..." >&2
    local args=(--apply --old-unit "$OLD_UNIT" --nginx-conf "$NGINX_CONF")
    if [ "$NGINX_WAS_ACTIVE" -eq 0 ]; then args+=(--stop-nginx); fi
    if [ -f "$SNAPSHOT/nginx-campus.conf.before" ]; then
        args+=(--restore-config "$SNAPSHOT/nginx-campus.conf.before")
    fi
    "$SCRIPT_DIR/rollback-to-single-waitress.sh" "${args[@]}" ||
        echo "ROLLBACK ALSO FAILED; use $SNAPSHOT" >&2
}
trap 'if [ "$SWITCHED" -eq 0 ]; then rollback; fi' ERR

health() {
    local port="$1" deadline=$(( $(date +%s) + 60 ))
    while [ "$(date +%s)" -lt "$deadline" ]; do
        code=$(curl -sS -m 3 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$port/login/" 2>/dev/null || true)
        [ "$code" = "200" ] && return 0
        sleep 1
    done
    return 1
}

echo "[1/5] Installing user template and starting two loopback Waitress instances"
install -m 0644 "$SCRIPT_DIR/accounting-web@.service" "$USER_UNIT_DIR/accounting-web@.service"
systemctl --user daemon-reload
systemctl --user enable --now accounting-web@8001.service accounting-web@8002.service
health 8001
health 8002
systemctl --user is-active --quiet accounting-web@8001.service
systemctl --user is-active --quiet accounting-web@8002.service

echo "[2/5] Stopping the single instance that owns 8444: $OLD_UNIT"
systemctl --user disable --now "$OLD_UNIT"
for _ in $(seq 1 30); do
    if ! ss -ltn 2>/dev/null | awk '{print $4}' | grep -Eq '[:.]8444$'; then break; fi
    sleep 1
done
if ss -ltn 2>/dev/null | awk '{print $4}' | grep -Eq '[:.]8444$'; then
    echo "Port 8444 still occupied after stopping $OLD_UNIT" >&2
    false
fi

echo "[3/5] Installing Nginx campus configuration"
sudo install -m 0644 "$SCRIPT_DIR/nginx-campus.conf" "$NGINX_CONF"
sudo nginx -t

echo "[4/5] Enabling/reloading Nginx on port 8444 (origin $origin)"
if [ "$NGINX_WAS_ACTIVE" -eq 1 ]; then
    sudo systemctl reload nginx
else
    sudo systemctl enable --now nginx
fi
deadline=$(( $(date +%s) + 30 ))
while [ "$(date +%s)" -lt "$deadline" ]; do
    code=$(curl -sS -m 3 -o /dev/null -w '%{http_code}' "http://$PROBE_HOST:8444/login/" 2>/dev/null || true)
    [ "$code" = "200" ] && break
    sleep 1
done
code=$(curl -sS -m 5 -o /dev/null -w '%{http_code}' "http://$PROBE_HOST:8444/login/")
[ "$code" = "200" ]
ss -ltnp | grep -E ':(8444|8001|8002)\b' || true

echo "[5/5] Verifying both backends are healthy and Nginx owns 8444"
systemctl --user is-active --quiet accounting-web@8001.service
systemctl --user is-active --quiet accounting-web@8002.service
SWITCHED=1
trap - ERR
echo "DEPLOYMENT OK. Snapshot: $SNAPSHOT"
echo "Run P6 campus acceptance before closing the window; keep $BACKUP_DIR for rollback."
