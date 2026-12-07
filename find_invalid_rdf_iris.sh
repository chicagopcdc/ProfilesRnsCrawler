#!/bin/bash
# filepath: /Users/jooholee/Github/itm_julian/ProfilesRnsCrawler/find_invalid_rdf_iris.sh
#
# Wrapper script to run find_invalid_rdf_iris.py against the rdf/ subfolders
# (rush, uchicago, archieved). Defaults to dry-run mode.
#
# Usage:
#   ./find_invalid_rdf_iris.sh                 # dry-run, all rdf/* subfolders
#   ./find_invalid_rdf_iris.sh uchicago         # dry-run, rdf/uchicago only
#   ./find_invalid_rdf_iris.sh uchicago --delete  # actually delete invalid files
#   ./find_invalid_rdf_iris.sh --delete         # actually delete across all rdf/* subfolders

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RDF_ROOT="${SCRIPT_DIR}/rdf"
if [[ -x "${SCRIPT_DIR}/.venv/bin/python" ]]; then
    python="${SCRIPT_DIR}/.venv/bin/python"
elif [[ -x "${SCRIPT_DIR}/venv/bin/python" ]]; then
    python="${SCRIPT_DIR}/venv/bin/python"
else
    python="python3"
fi

TARGET_SUBFOLDER=""
DELETE_FLAG=""

for arg in "$@"; do
    if [ "$arg" == "--delete" ]; then
        DELETE_FLAG="--delete"
    else
        TARGET_SUBFOLDER="$arg"
    fi
done

if [ -n "$TARGET_SUBFOLDER" ]; then
    DIRS=("${RDF_ROOT}/${TARGET_SUBFOLDER}")
else
    DIRS=()
    for d in "${RDF_ROOT}"/*/; do
        DIRS+=("${d%/}")
    done
fi

for dir in "${DIRS[@]}"; do
    if [ ! -d "$dir" ]; then
        echo "Skipping missing directory: $dir"
        continue
    fi
    echo "=== Processing: $dir ==="
    "$python" "${SCRIPT_DIR}/find_invalid_rdf_iris.py" --dir "$dir" ${DELETE_FLAG:+"$DELETE_FLAG"}
    echo ""
done