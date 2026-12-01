#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ $(id -u) == 0 ]]; then echo 'Run as operator. Only profilers use sudo.' >&2; exit 1; fi
exec 8>runs/.workflow.lock
flock -n 8 || { echo 'Another collection workflow is active.' >&2; exit 1; }
sudo -v
flock -n runs/.collector.lock .venv/pre6g-faiss-3090/bin/python scripts/discover_pmu.py
.venv/pre6g-faiss-3090/bin/python scripts/collector.py "$@" 2>&1 | tee -a logs/collection.log
.venv/pre6g-faiss-3090/bin/python scripts/summarize.py
.venv/pre6g-faiss-3090/bin/python scripts/package.py
