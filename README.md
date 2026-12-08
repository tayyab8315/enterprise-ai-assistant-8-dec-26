# Enterprise AI Assistant

Domain-independent multi-tenant AI assistant — LangGraph, dynamic Text-to-SQL and RAG.

**Status: Phase 3 database intelligence foundation, not production-ready.** Login, logout and current identity are implemented; no chat, real LLM, SQL or document retrieval is exposed. See [identity setup](docs/identity.md) for PostgreSQL migrations and provisioning.

## Local setup (no Docker)

Python 3.11 or newer:
```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
cp .env.example .env
uvicorn enterprise_assistant.main:app --reload
```

On Windows, activate with `.venv\Scripts\activate` and use `copy .env.example .env`.

- Business database setup: [docs/business-database.md](docs/business-database.md)
- Identity setup: [docs/identity.md](docs/identity.md)
- Liveness: `GET /health/live`
- Tests: `python -m pytest`
- Architecture: [docs/architecture.md](docs/architecture.md)
- Requirements coverage: [docs/requirements-traceability.md](docs/requirements-traceability.md)

## Rules
Use original authorized business databases, keep application data separate, never commit credentials or private documents, preserve user intent, and do not hardcode business question mappings. The 99% accuracy goal is an acceptance target, not a measured result.
