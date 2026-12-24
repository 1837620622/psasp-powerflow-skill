#!/bin/sh
# Uses the original interpreter. No service, scheduled task or system install.
set -eu
src=$(CDPATH='' cd -P -- "$(dirname -- "$0")" && pwd)
py=${XDG_DATA_HOME:-"$HOME/.local/share"}/psasp-powerflow/venv/bin/python
[ -x "$py" ] || { echo 'Run 01-install.sh first.' >&2; exit 3; }
case "${1:-}" in
    --check|--check-update) action=--check-update ;;
    ""|--update) action=--update ;;
    *) echo "Usage: sh 04-update.sh [--check]" >&2; exit 2 ;;
esac
[ "$#" -le 1 ] || exit 2
exec "$py" -I -B -X utf8 "$src/tools/auto_install.py" "$action"
