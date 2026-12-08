#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
.venv/bin/python -m pip check
.venv/bin/python -m pytest -q
(cd frontend && npm run test && npm run build)
