# Enterprise AI Assistant

Domain-independent multi-tenant AI assistant — LangGraph, dynamic Text-to-SQL and RAG.

**Status: Phase 23 development release candidate; automated fixture CI passed, real acceptance and production deployment pending.** Login, logout and current identity are implemented; internal LLM adapters, intent routing and persistent conversation services are implemented; internal restricted SQL workflow is implemented; internal document ingestion and grounded RAG are implemented; opt-in authenticated chat API is implemented; no public upload API is exposed. See [identity setup](docs/identity.md) for PostgreSQL migrations and provisioning.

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

- Administration: [docs/administration.md](docs/administration.md)
- React frontend: [docs/frontend.md](docs/frontend.md)
- Enterprise workflows and chat API: [docs/enterprise-workflows.md](docs/enterprise-workflows.md)
- Hybrid intelligence: [docs/hybrid-intelligence.md](docs/hybrid-intelligence.md)
- Document intelligence: [docs/document-intelligence.md](docs/document-intelligence.md)
- Accuracy evaluation: [docs/accuracy-benchmark.md](docs/accuracy-benchmark.md)
- Text-to-SQL: [docs/text-to-sql.md](docs/text-to-sql.md)
- Conversation setup: [docs/conversation-memory.md](docs/conversation-memory.md)
- LLM configuration: [docs/llm-intelligence.md](docs/llm-intelligence.md)
- Business database setup: [docs/business-database.md](docs/business-database.md)
- Identity setup: [docs/identity.md](docs/identity.md)
- Liveness: `GET /health/live`
- Tests: `python -m pytest`
- Architecture: [docs/architecture.md](docs/architecture.md)
- Requirements coverage: [docs/requirements-traceability.md](docs/requirements-traceability.md)

## Rules
Use original authorized business databases, keep application data separate, never commit credentials or private documents, preserve user intent, and do not hardcode business question mappings. The 99% accuracy goal is an acceptance target, not a measured result.

- Operational telemetry and Redis limits: [docs/observability.md](docs/observability.md)

- CI and deployment gates: [docs/production-readiness.md](docs/production-readiness.md)

- Final acceptance and native deployment templates: [docs/final-acceptance.md](docs/final-acceptance.md)

- Private Codespaces setup and benchmark: [docs/codespaces.md](docs/codespaces.md)
