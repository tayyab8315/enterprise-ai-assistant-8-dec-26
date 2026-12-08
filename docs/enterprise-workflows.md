# Phase 10 — Analytics, writing, metadata and opt-in chat API

The internal analysis route requests an independently reviewed database subtask and optionally a deterministic calculation or chart. SQL handles large-population aggregation and date/group analysis using the existing authorized compiler. Python Decimal implements sum, mean, min, max, median, ratio, percentage, difference and percent change with six decimal places for ordinary magnitudes. Binary metrics require one row with reviewed operand aliases. Invalid numeric values, zero denominators, negative percent-change baselines and incomplete datasets are rejected. Model plan review is not mathematical proof that the retrieved population is complete. No arbitrary Python execution. Charts return bar/line data from actual rows, not rendered images; the frontend must render decimal strings with appropriate precision. Line order is inherited from reviewed query ordering. Spreadsheet-specific numeric analysis and arbitrary statistical models remain pending.

Writing plans select user-provided facts, approved database/document/hybrid evidence, or clarification. Source-backed drafts require WRITING_ALLOW_EXTERNAL_EVIDENCE=true plus source permissions and any RAG/hybrid approval. Only complete model-reviewed evidence is used; generated text is independently reviewed and source answer appended separately. Drafts are never sent. Metadata plans select authorized tables and detail; server formats catalog data without guessing hidden columns or relationships.

## Chat API

CHAT_API_ENABLED=false by default. Enable locally after migrations and checkpoint setup. Do not deploy to untrusted traffic until rate limits, audit, TLS, secure frontend rendering and production security gates are in place.

- POST /chat/conversations creates a conversation for the logged-in user.
- GET /chat/conversations lists the latest 100 conversation IDs and dates.
- POST /chat/conversations/{id}/turns accepts request_id, text and optional response_format json/csv. Tenant, role, database and checkpoint state are server-owned. Auth and scope are rechecked before commit; duplicate request IDs and lock conflicts return 409.
- GET /chat/conversations/{id}/turns returns up to 100 historical turn metadata records from the current authorization boundary. Prior questions and answers are intentionally withheld because current record-level authorization cannot be reconstructed for historical snapshots. Full secure history replay, pagination and retention are pending.
- CSV response exports only fresh authorized query rows from the current request, not prior stored results. All strings are apostrophe-prefixed to prevent spreadsheet formula injection; null becomes empty. X-Result-Status indicates partial or complete. If no result table exists, CSV returns 409 after the turn is committed. No unrestricted historical export.

All chat responses use Cache-Control: no-store. The API does not expose internal traces or SQL. Business drafts and other generated text are untrusted; frontend must render as text or sanitized Markdown, disable raw HTML and unsafe link schemes. This is a development foundation; no production or live model/database acceptance is claimed.
