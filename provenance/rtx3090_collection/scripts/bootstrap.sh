#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $(id -u) != 0 ]] || { echo 'Run as operator.' >&2; exit 1; }
python3.12 -m venv .venv/pre6g-faiss-3090
.venv/pre6g-faiss-3090/bin/python -m pip install -r environment.lock
.venv/pre6g-faiss-3090/bin/python -m pip check
