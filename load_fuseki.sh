#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ -x "${SCRIPT_DIR}/.venv/bin/python" ]]; then
    python="${SCRIPT_DIR}/.venv/bin/python"
elif [[ -x "${SCRIPT_DIR}/venv/bin/python" ]]; then
    python="${SCRIPT_DIR}/venv/bin/python"
else
    python="python3"
fi

cd "$SCRIPT_DIR"
exec "$python" "${SCRIPT_DIR}/LoadToFuseki.py" "$@"
