# Phase 2 — identity and tenant registry

This phase adds application-only PostgreSQL models, initial Alembic migration, operator provisioning, Argon2 password hashing, short-lived signed JWTs backed by revocable database sessions, and live tenant/role authorization on each request.

## Setup (no Docker required)

1. Install the project with development dependencies: python -m pip install -e '.[dev]'.
2. Create a separate PostgreSQL application database and least-privilege application account; never use the business database for application migrations.
3. Set APPLICATION_DATABASE_URL to a postgresql+psycopg URL in .env or process environment. Set JWT_SECRET to a cryptographically random secret (for example generate with python -c "import secrets; print(secrets.token_urlsafe(48))"). Do not commit the output.
4. Run alembic upgrade head from the repository root.
5. Provision a tenant/user using the trusted operator CLI (password prompted, not placed on the command line):

```bash
python -m enterprise_assistant.provision --slug example --name "Example" --username admin@example.test --database-url-env BUSINESS_DB_EXAMPLE_URL --dialect mysql --permission chat:use --permission database:read
```

The CLI creates the tenant, role, resource mapping and initial user atomically. Usernames are globally unique and normalized. This phase supports one tenant per user account. A future membership model is needed if a single account must select multiple authorized companies.

6. Set the registered BUSINESS_DB_*_URL in the server process environment or local .env file (process environment takes precedence). The resolver accepts only registered MySQL/MariaDB driver URLs; no connection or query execution occurs yet. Business accounts must be provisioned read-only independently.
7. Run uvicorn enterprise_assistant.main:app --reload.

## API

POST /auth/login accepts username/password only. GET /auth/me and POST /auth/logout require Authorization: Bearer <token>. No tenant ID or database ID is accepted from clients during login. The server re-resolves active user, tenant, role and resources per authenticated request. Logout revokes the current server-side session. No public signup, tenant mutation or chat endpoint exists. /health/ready describes identity readiness only.

## Security boundary and remaining work

The application DB enforces same-tenant role references. The internal resource resolver checks tenant and database IDs plus explicit database:read permission. These are foundations, not complete data security. Table/column/row-level SQL enforcement, document ACLs, connection pooling for business adapters, admin management, session cleanup, brute-force/rate limiting, HTTPS deployment and audit logging remain pending. Do not expose this phase to untrusted production traffic. Tokens must not be logged or persisted in browser local storage. Use secret management and TLS in deployment. Test fixtures are disposable SQLite databases; production migrations must be separately tested on PostgreSQL.
