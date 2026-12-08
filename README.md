# Enterprise AI Assistant

Domain-independent multi-tenant AI assistant — LangGraph, dynamic Text-to-SQL and RAG.

**Status: Phase 1 foundation, not production-ready.** Only the liveness API is exposed. The conditional graph and typed contracts are internal; no authentication, real LLM, SQL or document retrieval is implemented yet.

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

- Liveness: `GET /health/live`
- Tests: `python -m pytest`
- Architecture: [docs/architecture.md](docs/architecture.md)
- Requirements coverage: [docs/requirements-traceability.md](docs/requirements-traceability.md)

## Rules
Use original authorized business databases, keep application data separate, never commit credentials or private documents, preserve user intent, and do not hardcode business question mappings. The 99% accuracy goal is an acceptance target, not a measured result.
