#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
# This project uses npm, not Yarn's optional APT repository.
# Disable only a dedicated Yarn source; never bypass signature checks.
if [[ -f /etc/apt/sources.list.d/yarn.list ]]; then
  sudo mv /etc/apt/sources.list.d/yarn.list /etc/apt/sources.list.d/yarn.list.disabled
fi
sudo apt-get update
sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y postgresql mariadb-server redis-server
bash scripts/codespace-services.sh
python -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
(cd frontend && npm install --no-audit --no-fund)
# Merge missing local credentials without overwriting configured values.
umask 077
.venv/bin/python scripts/codespace-init.py
.venv/bin/alembic upgrade head
.venv/bin/python -m enterprise_assistant.checkpoints
printf '%s\n' 'Setup finished. Follow docs/codespaces.md for private database import, permissions and model configuration.'
