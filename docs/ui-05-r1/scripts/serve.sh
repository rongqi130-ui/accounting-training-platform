#!/usr/bin/env bash
# serve.sh <tree> <state> <port>
# tree: fix | baseline | defect ; state: state-fix | state-baseline | state-defect
ROOT="E:/software/kuaiji/ui05r1-evidence"
PY="E:/software/kuaiji/accounting-training-platform/.venv/Scripts/python.exe"
TREE="$1"; STATE="$2"; PORT="$3"
case "$TREE" in
  fix) SRC="E:/software/kuaiji/v030-ui" ;;
  *) SRC="$ROOT/tree-$TREE" ;;
esac
export R1_ROOT="$ROOT"
export R1_STATE="$STATE"
export DJANGO_SETTINGS_MODULE=r1_settings
export PYTHONPATH="$ROOT/env;$SRC"
export PYTHONDONTWRITEBYTECODE=1
export ACCOUNTING_DEBUG=1
export MSYS_NO_PATHCONV=1
exec "$PY" "$SRC/manage.py" runserver "127.0.0.1:$PORT" --noreload
