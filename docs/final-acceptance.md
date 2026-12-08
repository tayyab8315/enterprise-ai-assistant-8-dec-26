# Phase 23 — release candidate and acceptance gates

## Verified baseline

Commit 280fcd24672912828c8a105322a6ec9eacecd22e, CI run 48035166506: all five jobs passed. Backend 146 passed, six service-dependent skips; dedicated PostgreSQL/Redis job step three passed; document job seven passed; frontend four passed and Vite build passed; MySQL and MariaDB matrix jobs both passed. Document/SQL integration uses synthetic fixtures, mocked model outputs and deterministic embeddings where applicable. These are not evidence of real-model answer accuracy.

## Native deployment template (Linux)

1. Install Python 3.11+, Node 22.12+, PostgreSQL, Redis, and the appropriate MySQL/MariaDB engine. Qdrant and a pinned local embedding model are required for RAG. Restore the original private business snapshot into an isolated environment, not public CI.
2. Install the Python package in a virtual environment and build the frontend with npm install followed by npm run build. Review dependency versions, generate lockfiles and run vulnerability checks before a production release.
3. Create a dedicated unprivileged service user, install the code under /srv/enterprise-assistant, and grant it read access only to code and approved model assets. Keep secrets in /etc/enterprise-assistant/runtime.env (restricted to root; systemd reads it) using systemd-compatible KEY=value syntax. Do not copy secrets into frontend assets.
4. Configure APP_ENV=production, RATE_LIMIT_ENABLED=true, JWT_SECRET, APPLICATION_DATABASE_URL, REDIS_URL, approved provider and business credentials. Enable CHAT_API_ENABLED and ADMIN_API_ENABLED only after review. RAG and cross-source external disclosure require separate explicit approval. Use least-privilege business reader accounts.
5. In a trusted maintenance session with equivalent configuration, apply alembic upgrade head and python -m enterprise_assistant.checkpoints; provision tenant and user via documented CLI and apply reviewed grants. Never automatically migrate or downgrade on service startup.
6. Review deploy/enterprise-assistant.service.example and deploy/Caddyfile.example, customize paths, service account and DNS, validate with systemd-analyze verify and caddy validate. Install using your privileged deployment procedure. Keep API port 8000 and storage services private. Caddy serves the frontend and strips /api for backend calls. Test CSP against the built frontend. One worker is a conservative initial choice, not a measured capacity recommendation.
7. Verify /api/health/live and /api/health/ready, then authenticate and perform approved smoke tests. Readiness currently checks identity only; check checkpoints, Redis, Qdrant, business database and provider separately. Do not expose to untrusted traffic until all release gates pass.

## Backups and recovery

Use native PostgreSQL pg_dump custom-format encrypted backups (including identity, conversation ledger, document chunks, telemetry and checkpoint tables). Use native MySQL/MariaDB backup tooling for the authoritative business snapshot, and Qdrant snapshots or reproducible reindexing from original approved files. Preserve embedding model version, reviewed policies, deployment configuration and secret references. Never store credentials in command-line history or commit backup archives. Test pg_restore in a separate empty database and test business restore and vector reindexing independently. Restore compatible application and vector state together; orphan vectors must not become authoritative. Define retention, RPO/RTO and access controls with the operator. Roll back to reviewed compatible code and restored data; no unattended destructive downgrade.

## Release gates (not waived by CI)

- Original database native import, independently checked reference SQL and approved business definitions.
- Real OpenRouter/Gemini benchmark, language/follow-up tests, real multilingual embeddings and document/hybrid evidence review; representative independently reviewed cases, target >=99%, no known critical authorization failure.
- Adversarial security review, real workload latency and concurrency tests, hard timeout/lease limitations, data retention and backup restoration exercises.
- Browser end-to-end tests, dependency locks, security scans, environment-specific TLS and deployment validation.
- Explicit acceptance of missing features: safe full historical transcript, browser document upload, generated SQL and detailed graph traces, spreadsheet numerical analysis, benchmark dashboard, additional SQL dialects and unsupported advanced SQL forms, complete admin lifecycle and distributed schema cache.

Release state: development candidate with automated fixture verification, not production accepted. No deployment or real LLM calls are performed by this phase. Templates require local validation and adaptation.
