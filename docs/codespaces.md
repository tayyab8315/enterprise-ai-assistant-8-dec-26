# Private Codespaces development and acceptance

Create a Codespace from main. The devcontainer installs Python/Node dependencies and native PostgreSQL, MariaDB and Redis services, initializes a separate application database and an empty business_local database, generates local credentials, and runs application migrations and checkpoint setup. Existing nonempty .env values are preserved; missing local database credentials and JWT secret are generated, even when the file already contains an OpenRouter key. Local initialization can recover partially created default databases without dropping data. The optional dedicated Yarn APT source is disabled because the project uses npm. Signature verification is not bypassed. This setup targets a dedicated development Codespace, not production. Existing nonempty database URLs must be correct; setup does not modify those database accounts. Qdrant and local embedding models are not installed automatically. Keep all forwarded ports private.

## Private database and model

Set OPENROUTER_API_KEY and OPENROUTER_MODEL directly in the repository-root local .env. Codespaces Secrets are not required. The local file takes precedence over process environment variables; missing keys can still fall back to the environment for deployment compatibility. Restart the backend after editing .env. Never commit the key or .env. See .env.example for all supported settings. Upload the original SQL file privately into data/ (ignored by Git). Review the dump for CREATE DATABASE, USE, DEFINER and other privileged statements before importing. The following command assumes it targets business_local and has no incompatible database directives:

```bash
sudo mariadb business_local < data/a_ashfaque.sql
```

If the dump selects another schema, stop and adjust the reviewed import and reader grants accordingly. Do not replace the original data with synthetic fixtures. Provision the development account:

```bash
source .venv/bin/activate
python -m enterprise_assistant.provision --slug local --name "Development company" --username tester@example.test --database-url-env BUSINESS_DB_LOCAL_URL --dialect mariadb --permission chat:use --permission database:read --permission metadata:read --permission admin:manage
```

Choose a password at the prompt. Apply independently reviewed grants using docs/business-database.md; no table access is granted by default. No automatic unrestricted grants or business-specific mappings are installed.

## Run and test

In separate terminals from the repository root:

```bash
.venv/bin/uvicorn enterprise_assistant.main:app --host 127.0.0.1 --port 8000
```

```bash
cd frontend
npm run dev -- --host 0.0.0.0
```

Open the private forwarded port 5173. The frontend proxies API calls locally. Run bash scripts/codespace-check.sh for regression/build checks. For the original-data benchmark, place independently reviewed cases under data/ and run:

```bash
.venv/bin/python -m enterprise_assistant.live_benchmark data/private_snapshot_cases.json data/observations.json --username tester@example.test --provider-label openrouter/approved-model
```

The password is prompted. Keep observations private; share only redacted reports. Check provider disclosure approval before transmitting private data. This configuration has not yet been executed in an actual Codespace and does not establish production acceptance or 99% accuracy.
