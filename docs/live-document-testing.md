# Phase 20 — live document service checks

CI adds disposable Qdrant and PostgreSQL services. Tests exercise actual vector upsert/search, document ingestion, role and tenant isolation, exact citation checks, reviewer rejection, revocation, and parallel hybrid orchestration with a real document branch. Embeddings, model decisions and the hybrid SQL branch are deterministic fixtures; they do not measure semantic retrieval or real provider accuracy. MySQL and MariaDB have separate live-engine tests. The new job also installs optional PDF/DOCX/XLSX parsers without installing a large embedding model.

Empty first-pass retrieval now retries once with the original question. No evidence is fabricated when both passes fail. A real multilingual embedding model, representative private documents, actual providers and combined original database testing are still required. Only synthetic documents enter public CI. Do not enable external context disclosure without operator approval.
