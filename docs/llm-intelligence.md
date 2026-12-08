# Phase 4 — model gateway and intent intelligence

Internal service only; no public chat endpoint yet. Configure one approved primary provider and optionally explicitly authorize fallback to another provider. Only send authorized, appropriately minimized data to approved external providers. A provider key is never included in a prompt, URL query, error response or attempt record.

## Configuration
OPENROUTER_API_KEY / OPENROUTER_MODEL, GEMINI_API_KEY / GEMINI_MODEL (bare Gemini identifier), LLM_PRIMARY_PROVIDER, LLM_ALLOW_FALLBACK (false by default), LLM_MAX_INPUT_CHARS, LLM_MAX_OUTPUT_TOKENS, LLM_MAX_REPORTED_TOKENS, MAX_LLM_CALLS, MAX_REPAIR_ATTEMPTS, REQUEST_TIMEOUT_SECONDS and INTENT_PROMPT_FILE.

The HTTPX client should be reused and closed by its owning service. The adapters use provider JSON mode plus local typed validation, not guaranteed provider-enforced schemas. Model compatibility must be tested with chosen real models. No automatic cross-provider fallback without explicit configuration; OpenRouter may still route within the approved model according to its own service. Content refusals and truncated answers do not trigger fallback. Invalid JSON receives bounded repair attempts; billing, timeout and availability failures may advance to the configured fallback. No raw provider response is returned to a user.

## Workflow
Authenticated server context -> authorized company context/history -> single structured multilingual decision -> existing conditional LangGraph -> direct conversation/clarification/scope response or selected handler. Missing retrieval handlers return not_implemented. The original question remains separately immutable. The model never chooses a tenant/database or permission. Coarse permissions are independent; specialized handlers must enforce fine-grained ACLs.

Versioned default prompt is generic. Trusted operators may provide a JSON file with version and intent fields; a SHA-256 fingerprint identifies the actual prompt. Overrides must preserve scope, injection defenses and required contracts; they are privileged configuration. Future prompt management and per-task model selection belong in administration.

## Limits
Every attempted HTTP call counts against the request budget, including failures. Input character caps and per-call output token limits are enforced; total reported tokens are checked after responses. Missing usage remains unknown, not zero in telemetry. Character limits are not exact input token limits. HTTPX phase timeouts plus deadline checks are not a hard wall-clock cancellation guarantee. Monetary cost enforcement, token preflight, durable usage/audit storage and concurrency-aware rate limiting remain pending. Model output semantics and language correctness require real benchmark verification, and direct replies need additional safety/grounding review before public exposure. History is currently an authorized input contract only; durable memory and follow-up validation are next. Request-local graph compilation is a deliberate isolation choice for now.
