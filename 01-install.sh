#!/bin/sh
# User-scoped POSIX setup. Run with sh, including from an extracted ZIP.
set -eu
umask 077
unset PYTHONHOME PYTHONPATH PIP_USER PIP_TARGET PIP_PREFIX
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8 PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
export PIP_REQUIRE_VIRTUALENV=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_INPUT=1
src=$(CDPATH='' cd -P -- "$(dirname -- "$0")" && pwd)
data=${XDG_DATA_HOME:-"$HOME/.local/share"}/psasp-powerflow
work=${PSASP_WORKSPACE:-"$HOME/PSASP-Work"}
for dir in "$HOME" "$work" "$data"; do
    case "$dir" in
        /|//*|*/../*|*/..) echo "Invalid local directory: $dir" >&2; exit 2 ;;
        /*) ;;
        *) echo "Expected an absolute directory: $dir" >&2; exit 2 ;;
    esac
done
for required in install.py tools/clients.py tools/auto_install.py selfcheck.py requirements.txt requirements-powsybl.txt 04-update.sh skills/psasp-powerflow/SKILL.md skills/psasp-powerflow/scripts/pf.py skills/psasp-powerflow/scripts/mcp_once.py skills/psasp-powerflow/scripts/mcp_server.py; do
    test -f "$src/$required" || { echo "Missing $required" >&2; exit 2; }
done
venv=$data/venv
py=$venv/bin/python
valid_python() {
    "$1" -I -X utf8 -c 'import sys, venv, ensurepip; sys.exit(not ((3, 11) <= sys.version_info < (3, 14)))'
}
if [ -L "$data" ] || [ -L "$venv" ]; then
    echo 'Check the data and virtual environment directories. Refusing links.' >&2
    exit 2
fi
if [ ! -e "$venv" ]; then
    selected=''
    for cmd in python3.12 python3.13 python3.11 python3; do
        resolved=$(command -v "$cmd" 2>/dev/null || true)
        case "$resolved" in
            /*)
                case "$resolved" in
                    "$PWD"/*|"$src"/*|"$work"/*) continue ;;
                esac
                if valid_python "$resolved" 2>/dev/null; then
                    selected=$resolved
                    break
                fi
                ;;
        esac
    done
    test -n "$selected" || { echo "Install Python 3.11–3.13 with venv and ensurepip." >&2; exit 2; }
    "$selected" -I -X utf8 -m venv "$venv"
fi
if [ ! -f "$venv/pyvenv.cfg" ] || ! valid_python "$py" ||
    ! "$py" -I -c 'import os,sys; sys.exit(not(sys.base_prefix != sys.prefix and os.path.samefile(sys.prefix,sys.argv[1])))' "$venv"; then
    echo "Invalid virtual environment. Check $venv before continuing." >&2
    exit 2
fi
"$py" -I -X utf8 -m pip install --no-cache-dir -r "$src/requirements.txt"
if [ "${PSASP_WITH_POWSYBL:-0}" = 1 ]; then
    "$py" -I -X utf8 -m pip install --no-cache-dir --only-binary=:all: -r "$src/requirements-powsybl.txt"
fi
"$py" -I -m pip check
"$py" "$src/selfcheck.py" --root "$work"
set -- "$src/install.py" --workspace "$work" --client all --upgrade --verify-installed
if [ "${PSASP_RUNTIME_ONLY:-0}" = 1 ]; then
    set -- "$@" --runtime-only
    echo 'Runtime only. Manage skill updates and registration through CC Switch.'
elif [ "${PSASP_REGISTER_MCP:-0}" = 1 ]; then
    set -- "$@" --auto-register
else
    echo 'MCP client settings unchanged. Set PSASP_REGISTER_MCP=1 to register.'
fi
"$py" "$@"
test -f "$data/install-check.json"
printf 'Deployment check: %s\n' "$data/install-check.json"
printf 'Python: %s\nWorkspace: %s\n' "$py" "$work"
