# Phase 7 — accuracy evaluation

An offline, domain-independent result evaluator is provided. It does not run models or query databases by itself. Create an independently reviewed, versioned case set using the original business database, frozen data snapshot or documented observation time, reviewed permissions and business metadata. Capture actual results from the same snapshot and permissions. Do not store real business rows, secrets or documents in this public repository.

Each case contains a unique id, category, optional ordered flag (default true), and expected object with route, status and, for data cases, columns and rows. Optional intent, error_code and exact answer are compared if supplied. Observations contain id, route, status and the corresponding observed values. Missing cases are counted as failures, not dropped; duplicates and unexpected IDs are rejected. Unordered comparison retains duplicate multiplicity. Cell types and values are exact; define reviewed canonical units and decimal representations before capture.

Run from the repository root after installing the package:

```bash
python -m enterprise_assistant.benchmark data/cases.json data/observations.json --mode real
```

The report separates coverage, exact-match accuracy, category results, failure reasons and reported successful execution status. Use --mode mock for deterministic fixtures; never mix mocked and real observations. Mode is operator-declared, not automatically authenticated. Passing a numeric threshold does not certify production readiness: provenance, representative coverage, independent review, security and performance gates still need evidence. Free-text answers currently require exact match or external human review. No real benchmark was run in this phase.

Minimum case design: simple counts, total versus active corrections, population and inherited filters, ambiguous requests, language switching, unseen schema, joins and duplicate counts, aggregates and date ranges, CTEs and windows, denied access, empty/zero results, provider failures and unsupported SQL. Use permanent regressions for every real failure. The acceptance target is 99% on the agreed representative benchmark, not a guarantee for arbitrary questions.


## Phase 17: live API runner

With a private development deployment running and CHAT_API_ENABLED=true, use a dedicated benchmark account:

```bash
python -m enterprise_assistant.live_benchmark data/cases.json data/openrouter-observations.json --username benchmark@example.test --provider-label openrouter/model-name
```

Each case now also requires question; optional conversation groups share conversation context in file order. Expected answers never enter requests. Every transport failure remains an observation. The runner reports end-to-end p50/p95/p99 latency (including conversation creation when applicable). It authenticates through the actual API and prompts for the password without echoing. HTTPS is mandatory for non-loopback. Observations contain private answers and must remain outside Git; POSIX mode 0600 is used, Windows requires appropriate filesystem ACLs.

Run the same reviewed cases against a separate Gemini-configured deployment, with fallback disabled for isolated provider comparisons. The provider label is operator-declared, not verified from the API. Actual provider attempts/tokens/cost are recorded in the server's operational telemetry, not exposed by this runner. Use the admin performance report for aggregate usage; per-case usage attribution and exact model provenance remain pending. The runner compares public API output (large integers are strings on this wire); choose expected representations accordingly. The public API does not expose the structured intent, so do not use expected.intent with this runner. Exact free-text matching is restrictive; separately review semantic correctness and citations. No live model calls are made by automated mocked tests. Real provider credentials and original database access are required for actual acceptance.
