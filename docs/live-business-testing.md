# Phase 16: actual business engine validation

Verification run #2 passed: 136 backend tests, two skipped opt-in service tests, followed by two passing live PostgreSQL/Redis checks. Frontend tests and production build passed. Run: https://github.com/tayyab8315/enterprise-ai-assistant-8-dec-26/actions/runs/48030464815

The new CI matrix uses disposable MySQL 8.4 and MariaDB 11.4 plus PostgreSQL. Synthetic fixture tables are created and removed only in business_ci. The workflow uses actual connection pools, schema discovery, application role grants, row filtering, SQL compiler and execution. Its LLM gateway is mocked deliberately; it is not an accuracy benchmark. Native SELECT-only privileges and session read-only enforcement are exercised. The original company database is not copied into CI.

For private acceptance, restore the original dump into an isolated authorized environment, provision a read-only user, configure approved grants and business definitions, and compare actual model responses against independently reviewed answers. Do not upload private dumps, credentials or result records to the public repository. MySQL/MariaDB matrix results must be inspected before claiming dialect support. Real LLM, RAG and original-data acceptance remain outstanding.
