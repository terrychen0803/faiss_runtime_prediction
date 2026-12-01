#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $(id -u) != 0 ]] || { echo 'Only the profiler uses sudo.' >&2; exit 1; }
mkdir -p runs logs
exec 9>runs/.collector.lock
flock -n 9 || { echo 'Collector is active.' >&2; exit 1; }
sudo -v
.venv/collector/bin/python node.py guard --workspace . --without-capabilities
exec .venv/collector/bin/python scripts/discover_pmu.py
