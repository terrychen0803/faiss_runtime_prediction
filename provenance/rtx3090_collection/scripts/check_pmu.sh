#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ $(id -u) == 0 ]]; then echo 'Run as operator; only profiler commands use sudo.' >&2; exit 1; fi
exec 9>runs/.collector.lock
flock -n 9 || { echo 'Collector is active; do not compete for PMU.' >&2; exit 1; }
sudo -v
exec .venv/pre6g-faiss-3090/bin/python scripts/discover_pmu.py
