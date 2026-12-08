# Requirements traceability (SRS v1.0)

Status: Phase 23 development release candidate; automated fixture CI passed, real acceptance pending. "Partial" means an interface or preliminary component exists, not acceptance.

| SRS sections | Workstream | Status |
|---|---|---|
| 1–2 | Universal architecture, authentication, tenancy and permissions | Partial: login, tenant registry, RBAC and revocable sessions; structured role grants and restricted relation helper; restricted AST compiler enforces grants; advanced restricted SQL added; full coverage and live verification pending |
| 3–6 | Categories, multilingual understanding, intent, orchestration | Partial: structured LLM intent, language and conditional dispatch; context review and durable history added; accuracy verification pending |
| 7–9 | Dynamic SQL, schema discovery, approved semantics | Partial: MySQL/MariaDB pool, authorized catalog and approved definitions; dynamic SQL, model semantic review and restricted compiler added; bounded CTEs/subqueries/windows added; correlated queries, other advanced operations and live tests pending |
| 10–11 | Persistent context and follow-ups | Partial: scoped ledger, PostgresSaver, bounded history, explicit changes and independent review; live persistence and real-model benchmarks pending |
| 12–14 | RAG, hybrid, analysis | Partial: operator ingestion, role ACL, local embeddings, Qdrant/lexical retrieval and grounded citations; independent/dependent hybrid retrieval and reviewed synthesis added; restricted database analysis and chart contracts added; spreadsheet analysis and live validation pending |
| 15 | Semantic and factual verification; benchmark | Partial: independent SQL review, policy compiler, result shape checks; offline exact-result benchmark evaluator added; real observations and full verification pending |
| 16–17 | LLM gateway, versioned generic prompts | Partial: OpenRouter/Gemini JSON adapters, explicit fallback, bounded calls, usage and versioned prompt; real-provider testing and cost controls pending |
| 18–20 | Security, responses and reliability | Partial: authentication, resource resolution and result contracts; opt-in authenticated chat API and fresh CSV export; full history replay and production gates pending |
| 21–22 | Performance and frontend | Partial: React build and unit tests passed; rate/concurrency controls, results and charts; browser E2E, latency targets, full transcript and uploads pending |
| 23–24 | Administration and observability | Partial: scoped admin, catalog, audit/usage summaries and request diagnostics; detailed traces, full management lifecycle and benchmark UI pending |
| 25–26 | Modular architecture, quality assurance | Partial: automated backend/frontend and disposable PostgreSQL, Redis, MySQL, MariaDB, Qdrant CI passed; real-model, adversarial and load acceptance pending |
| 27–28 | Deployment and required stack | Partial: native deployment guide, systemd/Caddy examples and verification CI; no live deployment, locks or restore drill |
| 29 | Original business database | Partial: private dump inspection and initial references prepared; native restore and real acceptance pending |
| 30 | Final acceptance | Pending |

Next: real acceptance and unresolved feature/security gates; see final-acceptance.md. No production release until security, real-model accuracy and performance tests pass.

Phase 11: responsive React/TypeScript/Vite login and chat UI, memory-only session, metadata history, Markdown, paginated returned rows, charts and fresh CSV requests. Full history replay, upload/admin APIs, SQL/workflow diagnostics, benchmark dashboard and live browser acceptance remain pending.

Phase 12: opt-in tenant admin API and React management interface for ordinary users/roles, company name, reviewed policies and document grants/revocation. Platform provisioning and secrets remain operator-only; audit, upload and live acceptance pending.

Phase 13: content-free chat usage and administrative mutation telemetry, tenant performance summary and Redis rate limits. Detailed node traces, SQL diagnostics, retention, denied-action audits and live integration remain pending.
