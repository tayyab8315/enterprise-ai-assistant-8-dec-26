# Phase 7 — accuracy evaluation

An offline, domain-independent result evaluator is provided. It does not run models or query databases by itself. Create an independently reviewed, versioned case set using the original business database, frozen data snapshot or documented observation time, reviewed permissions and business metadata. Capture actual results from the same snapshot and permissions. Do not store real business rows, secrets or documents in this public repository.

Each case contains a unique id, category, optional ordered flag (default true), and expected object with route, status and, for data cases, columns and rows. Optional intent, error_code and exact answer are compared if supplied. Observations contain id, route, status and the corresponding observed values. Missing cases are counted as failures, not dropped; duplicates and unexpected IDs are rejected. Unordered comparison retains duplicate multiplicity. Cell types and values are exact; define reviewed canonical units and decimal representations before capture.

Run from the repository root after installing the package:

```bash
python -m enterprise_assistant.benchmark data/cases.json data/observations.json --mode real
```

The report separates coverage, exact-match accuracy, category results, failure reasons and reported successful execution status. Use --mode mock for deterministic fixtures; never mix mocked and real observations. Mode is operator-declared, not automatically authenticated. Passing a numeric threshold does not certify production readiness: provenance, representative coverage, independent review, security and performance gates still need evidence. Free-text answers currently require exact match or external human review. No real benchmark was run in this phase.

Minimum case design: simple counts, total versus active corrections, population and inherited filters, ambiguous requests, language switching, unseen schema, joins and duplicate counts, aggregates and date ranges, CTEs and windows, denied access, empty/zero results, provider failures and unsupported SQL. Use permanent regressions for every real failure. The acceptance target is 99% on the agreed representative benchmark, not a guarantee for arbitrary questions.
