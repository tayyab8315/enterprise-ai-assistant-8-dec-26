# Private database acceptance

Restore the supplied original dump in an isolated MariaDB development instance using an operator-reviewed native import. Do not commit it or upload its records to public CI. Use an independent read-only account and explicitly approved table/column/row grants. Never grant authentication secrets or unrestricted personal information. The dump can include synthetic records: benchmark results describe that snapshot, not live operations.

Distinguish role membership from account status and employment status. An unqualified total must not acquire an active-only filter. Review actual code meanings with the business owner; column defaults are not evidence of business semantics. Reference answers should be obtained independently from the restored snapshot, with explicit population, date range and aliases. Keep reference cases private and use the authenticated live benchmark runner. The generic engine must not contain company-specific IDs or table mappings.

Positional GROUP BY is rejected rather than translated to a bound constant, which could silently change aggregate semantics. Use explicit grouping expressions. No live original-database or model acceptance is implied by this change.
