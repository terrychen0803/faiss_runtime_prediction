#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $(id -u) != 0 ]] || { echo 'Use an unprivileged account.' >&2; exit 1; }
"${PYTHON:-python3.12}" -m venv .venv/collector
.venv/collector/bin/python -m pip install -r environment.lock
.venv/collector/bin/python -m pip check
