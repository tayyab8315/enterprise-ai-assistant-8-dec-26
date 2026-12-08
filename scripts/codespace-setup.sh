#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
sudo apt-get update
sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y postgresql mariadb-server redis-server
bash scripts/codespace-services.sh
python -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
(cd frontend && npm install --no-audit --no-fund)
# Only initialize a fresh local development environment; never overwrite .env.
if [[ ! -e .env ]]; then
  umask 077
  .venv/bin/python - <<'PY'
from pathlib import Path
import secrets
import subprocess
password = secrets.token_hex(24)
reader = secrets.token_hex(24)
# Random hex only; fixed identifiers; no user-supplied SQL.
subprocess.run(["sudo","-u","postgres","psql","-v","ON_ERROR_STOP=1"],input=f"CREATE ROLE assistant_local LOGIN PASSWORD '{password}';\nCREATE DATABASE assistant_local OWNER assistant_local;\n",text=True,check=True)
subprocess.run(["sudo","mariadb"],input=f"CREATE DATABASE business_local;\nCREATE USER 'assistant_reader'@'127.0.0.1' IDENTIFIED BY '{reader}';\nGRANT SELECT ON business_local.* TO 'assistant_reader'@'127.0.0.1';\n",text=True,check=True)
Path(".env").write_text(f"APP_ENV=development\nAPPLICATION_DATABASE_URL=postgresql+psycopg://assistant_local:{password}@127.0.0.1:5432/assistant_local\nBUSINESS_DB_LOCAL_URL=mysql+pymysql://assistant_reader:{reader}@127.0.0.1:3306/business_local\nJWT_SECRET={secrets.token_urlsafe(48)}\nREDIS_URL=redis://127.0.0.1:6379/0\nRATE_LIMIT_ENABLED=true\nCHAT_API_ENABLED=true\nADMIN_API_ENABLED=true\nLLM_PRIMARY_PROVIDER=openrouter\nOPENROUTER_API_KEY=\nOPENROUTER_MODEL=\nGEMINI_API_KEY=\nGEMINI_MODEL=\nLLM_ALLOW_FALLBACK=false\n",encoding="utf-8")
PY
fi
.venv/bin/alembic upgrade head
.venv/bin/python -m enterprise_assistant.checkpoints
printf '%s\n' 'Setup finished. Follow docs/codespaces.md for private database import, permissions and model configuration.'
