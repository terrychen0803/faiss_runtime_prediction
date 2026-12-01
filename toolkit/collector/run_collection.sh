#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p runs logs exports analysis features
[[ $(id -u) != 0 ]] || { echo 'Only the profiler uses sudo.' >&2; exit 1; }
exec 8>runs/.workflow.lock
flock -n 8 || { echo 'Another workflow is active.' >&2; exit 1; }
sudo -v
.venv/collector/bin/python node.py guard --workspace .
.venv/collector/bin/python scripts/collector.py "$@"
