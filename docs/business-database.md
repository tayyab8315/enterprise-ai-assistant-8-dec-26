# Phase 3 — dynamic database intelligence foundation

The business database remains unchanged. Run Alembic only against the separate PostgreSQL application database. Supply the original MySQL/MariaDB database and an independently provisioned **read-only** account through the tenant's registered environment variable. The current adapter uses PyMySQL; other dialects are not yet supported.

## Internal components

- BusinessPools: bounded, tenant/database-keyed SQLAlchemy pools, URL rotation and default read-only transactions. Database privileges are the actual write-protection boundary; a session setting is not a substitute. No model or client receives a connection.
- TableGrant: explicit per-role table/column allowlists, no wildcard, deny by default, structured row restrictions. Restricted row conditions are ANDed equality predicates against reviewed literals or authenticated user ID. The all-rows mode must be explicitly approved. Other predicates and business identity mappings are not yet implemented. String equality follows the database collation; verify policy values against the actual schema and collation before production.
- authorized_source: trusted SQLAlchemy Core helper exposing only approved columns from a row-filtered derived relation. Future arbitrary SQL must be parsed, rewritten against authorized sources and independently verified; do not execute raw model SQL.
- CatalogService: on-demand reflection of granted tables, column names/types/nullability, complete visible primary and foreign keys; no row sampling. Unknown or changed schema fails closed for affected tables. Bounded per-user/tenant/database cache with current grants and definitions in its key, connection configuration fingerprint, TTL, explicit refresh and invalidation. Live policy is reloaded on each request; already executing requests are not atomically revoked. Redis and full constraint discovery are later work.
- ApprovedDefinition: reviewed tenant/database metadata with name, description, required visible columns and version. No automatic approval of guessed meanings. Descriptions must be reviewed for confidentiality; required_columns must accurately declare dependencies.

## Operator setup

Run alembic upgrade head from the repository root. Create a trusted local JSON policy bundle (do not commit real metadata), then import:

```bash
python -m enterprise_assistant.policy_admin data/policy.json
```

Bundle fields: tenant_id, database_id, role_id (UUIDs from the application registry), grants (list), and optional definitions. Every grant has table_name, columns (explicit identifiers), row_policy (mode all or restricted, conditions). Each condition has column, source literal or user_id, and value only for literal. Definitions have table_name, name, description, required_columns and version. Fixture identifiers in tests are not business mappings.

The import replaces grants for the selected role atomically. Definitions are tenant-wide; replacing them requires --replace-definitions, and all roles see only definitions whose declared dependencies are authorized. Imports are for trusted administrators only. Validate grants against the actual database before production use; missing schema is excluded from catalog. No HTTP query endpoint is enabled.

## Verification limits

Fixture tests exercise restricted relations and catalog projection on disposable SQLite, not MySQL/MariaDB compatibility. Live original database access, native grants, dialect-specific tests, SQLGlot AST enforcement, joins and aggregates under row policies, Redis cache, audit/admin APIs and production security verification remain pending.
