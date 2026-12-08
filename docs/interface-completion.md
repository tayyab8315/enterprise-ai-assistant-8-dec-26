# Phase 21 — interface extensions

The admin catalog endpoint requires admin:manage, database:read and metadata:read, and only reflects the caller's authorized schema. Refresh uses the existing live grant checks. No credentials or sample rows are returned. The dashboard displays columns, types and visible relationships.

Chat history supports bounded sequence pagination via before and limit; historical payloads remain withheld because historical row-level authorization cannot be reconstructed. Chat responses include request-level elapsed time and model call count, not raw SQL, prompts, or internal node traces.

Public uploads remain disabled: parsing untrusted binary files requires an isolated worker, quotas and malware controls. Trusted CLI ingestion remains supported. Benchmark results remain private operator files; dashboard import is pending. Full browser and API acceptance are required before deployment.
