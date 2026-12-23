#!/usr/bin/env bash
# Roll back the campus topology to the original single Waitress entry on 8444.
# Does nothing without --apply. Does not stop or delete legacy 8443/8000 processes.
# Code rollback (if needed) is a separate step documented in the P4 backup plan;
# this script restores service units and the Nginx campus entry only.
set -euo pipefail

OLD_UNIT="accounting-campus.service"
NGINX_CONF="/etc/nginx/conf.d/accounting-v030.conf"
# Local probe target only; the public origin is read from ACCOUNTING_PUBLIC_ORIGIN.
PROBE_HOST="${PROBE_HOST:-127.0.0.1}"
STOP_NGINX=0
RESTORE_CONFIG=""
APPLY=0

usage() {
    cat <<'EOF'
Usage: rollback-to-single-waitress.sh --apply [--old-unit UNIT] [--nginx-conf PATH] [--restore-config PATH] [--stop-nginx]
  --apply            Perform the rollback (default is dry-run plan only).
  --old-unit UNIT    Original single Waitress user unit owning 8444 (default accounting-campus.service).
  --nginx-conf PATH  Installed Nginx drop-in (default /etc/nginx/conf.d/accounting-v030.conf).
  --restore-config PATH  Restore the saved pre-switch drop-in, when one existed.
  --stop-nginx       Stop and disable the system Nginx service after removing our drop-in
                     (use only when Nginx was installed solely for this deployment).
EOF
}
while [ $# -gt 0 ]; do
    case "$1" in
        --apply) APPLY=1; shift ;;
        --old-unit) OLD_UNIT="${2:-}"; shift 2 ;;
        --nginx-conf) NGINX_CONF="${2:-}"; shift 2 ;;
        --restore-config) RESTORE_CONFIG="${2:-}"; shift 2 ;;
        --stop-nginx) STOP_NGINX=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown argument: $1" >&2; usage >&2; exit 2 ;;
    esac
done

if [ "$APPLY" -ne 1 ]; then
    cat <<EOF
DRY RUN ONLY (no changes):
  1. systemctl --user disable --now accounting-web@8001.service accounting-web@8002.service
  2. Backup $NGINX_CONF; restore ${RESTORE_CONFIG:-<no previous drop-in>} or remove the new drop-in; sudo nginx -t; reload nginx (or stop it with --stop-nginx).
  3. systemctl --user enable --now $OLD_UNIT; verify http://$PROBE_HOST:8444/login/ returns 200.
  4. Leave legacy 8443/8000 processes untouched.
EOF
    exit 0
fi

if [ -n "$RESTORE_CONFIG" ] && [ ! -r "$RESTORE_CONFIG" ]; then
    echo "REFUSE: saved Nginx configuration is not readable." >&2
    exit 3
fi

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ] && [ -S "$XDG_RUNTIME_DIR/bus" ]; then
    export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
fi

ROLLBACK_DIR="$HOME/accounting-backups/rollback-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$ROLLBACK_DIR"
chmod 700 "$ROLLBACK_DIR"
{
    date -Is
    systemctl --user list-units --type=service --all --no-pager || true
    ss -ltnp || true
} > "$ROLLBACK_DIR/before.txt" 2>&1

echo "[1/4] Stopping dual Waitress instances"
for unit in accounting-web@8001.service accounting-web@8002.service; do
    systemctl --user disable --now "$unit" 2>/dev/null || true
done

echo "[2/4] Restoring Nginx campus configuration"
if [ -f "$NGINX_CONF" ]; then
    cp -p "$NGINX_CONF" "$ROLLBACK_DIR/$(basename "$NGINX_CONF").disabled"
fi
if [ -n "$RESTORE_CONFIG" ]; then
    sudo install -m 0644 "$RESTORE_CONFIG" "$NGINX_CONF"
elif [ -f "$NGINX_CONF" ]; then
    sudo rm -f "$NGINX_CONF"
fi
if command -v nginx >/dev/null 2>&1; then
    if sudo nginx -t; then
        if [ "$STOP_NGINX" -eq 1 ]; then
            sudo systemctl stop nginx 2>/dev/null || true
            sudo systemctl disable nginx 2>/dev/null || true
        elif systemctl is-active --quiet nginx 2>/dev/null; then
            sudo systemctl reload nginx
        fi
    else
        echo "WARNING: nginx -t failed after restoring $NGINX_CONF; inspect before continuing." >&2
        false
    fi
fi

echo "[3/4] Restoring original single Waitress unit: $OLD_UNIT"
systemctl --user enable --now "$OLD_UNIT"

echo "[4/4] Verifying campus HTTP entry"
deadline=$(( $(date +%s) + 60 ))
while [ "$(date +%s)" -lt "$deadline" ]; do
    code=$(curl -sS -m 3 -o /dev/null -w '%{http_code}' "http://$PROBE_HOST:8444/login/" 2>/dev/null || true)
    [ "$code" = "200" ] && break
    sleep 1
done
code=$(curl -sS -m 5 -o /dev/null -w '%{http_code}' "http://$PROBE_HOST:8444/login/")
[ "$code" = "200" ]
systemctl --user is-active --quiet "$OLD_UNIT"
ss -ltnp | grep -E ':(8444|8001|8002)\b' || true
echo "ROLLBACK OK. Snapshot: $ROLLBACK_DIR"
echo "Legacy 8443/8000 processes were not touched."
