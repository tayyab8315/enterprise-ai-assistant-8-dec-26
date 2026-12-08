# Architecture baseline — SRS v1.0

The generic engine and approved tenant-specific semantic metadata are separate. The original company database remains authoritative and read-only. Application records belong in PostgreSQL; document indexes in Qdrant; cache in Redis.

## Request flow
```mermaid
flowchart TD
    A[Authenticated request] --> B[Server resolves tenant and permissions]
    B --> C[Load relevant authorized history and metadata]
    C --> D[Understand language and intent]
    D --> E[Validate context and intent]
    E --> F{Conditional route}
    F --> G[Database]
    F --> H[Documents]
    F --> I[Hybrid]
    F --> J[Analysis / writing / company / metadata]
    F --> K[Conversation / clarification / out of scope]
    G --> L[Verify evidence and results]
    H --> L
    I --> L
    J --> L
    K --> M[Generate response]
    L --> M
    M --> N[Verify response and persist]
```

## Implementation boundaries
- The current graph is an injectable dispatch skeleton, not an authenticated service. Only liveness is exposed.
- Intent classification and handlers are interfaces. Missing handlers explicitly report not implemented.
- Trusted tenant context is runtime-only. Future authentication must resolve it on the server; no client or model may choose it.
- Persistent context must be scoped by tenant, user and conversation; current request fields must not leak between turns.
- Follow-up resolution must occur before routing and preserve relevant filters, populations and corrections. Do not rely solely on a follow-up classifier.
- Future SQL execution requires independent authorization, read-only credentials, dialect-specific parsing, schema and semantic validation, limits, and bounded repair.
- Future RAG must enforce document access at retrieval and response time and cite actual source locations.
- Never infer business status meanings from generic prompt keywords. Use approved versioned metadata.
- Model and request budgets in settings are configuration only until the gateway implements enforcement.
- Avoid exposing private data to unapproved model providers or logs.

## Acceptance and delivery
See requirements-traceability.md. The 99% target requires a representative independently reviewed benchmark using real providers and the original database. Mocked tests are not evidence of model accuracy.
