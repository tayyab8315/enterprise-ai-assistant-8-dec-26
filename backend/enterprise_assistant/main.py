from contextlib import asynccontextmanager

import httpx
from redis import Redis
from .rate_limit import RateLimiter
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .auth_api import router
from .chat_api import router as chat_router
from .admin_api import router as admin_router
from .business_pool import BusinessPools
from .catalog import CatalogService
from .intent_service import IntentService
from .llm_gateway import ModelGateway, new_budget
from .checkpoints import postgres_saver
from .memory import ConversationService
from .sql_workflow import SQLWorkflow
from .rag_workflow import DocumentWorkflow
from .hybrid_workflow import HybridWorkflow
from .enterprise_workflows import EnterpriseWorkflows
from .document_ingest import create_components
from .prompts import load_prompts
from .database import application_engine, session_factory
from .security import TokenService
from .settings import Settings


def create_app(settings: Settings | None = None, *, factory=None) -> FastAPI:
    settings = settings or Settings()
    engine = application_engine(settings) if factory is None else None
    if engine is not None:
        factory = session_factory(engine)
    secret = settings.jwt_secret.get_secret_value() if settings.jwt_secret else ""
    tokens = TokenService(secret, settings.jwt_ttl_minutes) if secret else None

    if settings.app_env == "production" and not settings.rate_limit_enabled:
        raise ValueError("Production requires rate limiting")
    redis_client = None
    if settings.rate_limit_enabled:
        if not settings.redis_url or not secret:
            raise ValueError("Rate limiting requires Redis and JWT secret")
        redis_client = Redis.from_url(settings.redis_url.get_secret_value(), socket_timeout=2, socket_connect_timeout=2)
    pools = BusinessPools()
    catalog = CatalogService(pools)

    prompts = load_prompts(settings.intent_prompt_file)

    @asynccontextmanager
    async def lifespan(app):
        index = None
        try:
            with httpx.Client(trust_env=False, follow_redirects=False,
                              limits=httpx.Limits(max_connections=20, max_keepalive_connections=10)) as client:
                app.state.intent_service = IntentService(ModelGateway.from_settings(settings, client),
                    prompts, repair_attempts=settings.max_repair_attempts)
                sql = SQLWorkflow(pools, catalog, app.state.intent_service.gateway, prompts,
                    max_rows=settings.sql_max_rows, max_repairs=settings.max_repair_attempts,
                    max_schema_chars=settings.sql_max_schema_chars, max_result_chars=settings.sql_max_result_chars)
                app.state.sql_workflow = sql
                embeddings = None
                if settings.rag_enable_external_context:
                    embeddings, index = create_components(settings)
                rag = DocumentWorkflow(embeddings, index, app.state.intent_service.gateway, prompts,
                    enabled=settings.rag_enable_external_context, max_chunks=settings.rag_max_chunks,
                    top_k=settings.rag_top_k)
                app.state.document_workflow = rag
                hybrid = HybridWorkflow(sql, rag, app.state.intent_service.gateway, prompts,
                    session_factory=factory, allow_cross_source=settings.hybrid_allow_cross_source)
                app.state.hybrid_workflow = hybrid
                enterprise = EnterpriseWorkflows(sql, rag, hybrid, catalog, app.state.intent_service.gateway,
                    prompts, writing_evidence=settings.writing_allow_external_evidence)
                app.state.enterprise_workflows = enterprise
                app.state.conversation_service = ConversationService(app.state.intent_service,
                    lambda: postgres_saver(settings), lambda: new_budget(settings),
                    history_turns=settings.memory_history_turns, history_chars=settings.memory_history_chars,
                    handler_factory=lambda db, budget: {**sql.handlers(db, budget), **rag.handlers(db, budget),
                                                        **hybrid.handlers(db, budget), **enterprise.handlers(db, budget)})
                yield
        finally:
            if index is not None:
                index.client.close()
            if redis_client is not None:
                redis_client.close()
            pools.close()
            if engine is not None:
                engine.dispose()

    app = FastAPI(title="Enterprise AI Assistant", version="0.13.0",
                  docs_url=None if settings.app_env == "production" else "/docs",
                  openapi_url=None if settings.app_env == "production" else "/openapi.json",
                  redoc_url=None, lifespan=lifespan)
    app.state.rate_limiter = RateLimiter(redis_client, secret) if redis_client is not None else None
    app.state.rate_settings = settings
    app.state.session_factory = factory
    app.state.token_service = tokens
    app.state.business_pools = pools
    app.state.catalog_service = catalog
    app.include_router(router)
    if settings.chat_api_enabled:
        app.include_router(chat_router)

    if settings.admin_api_enabled:
        app.include_router(admin_router)

    @app.middleware("http")
    async def no_chat_cache(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith(("/chat/", "/admin/", "/auth/")):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        # Do not return submitted values or exception context (may contain secrets).
        return JSONResponse(status_code=422, content={"detail": "Invalid request"})

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request, exc):
        return JSONResponse(status_code=503, content={"detail": "Application database unavailable"})

    @app.get("/health/live")
    def live():
        return {"status": "alive"}

    @app.get("/health/ready")
    def ready():
        # Readiness is for this phase only, not business retrieval readiness.
        if factory is None or tokens is None:
            return JSONResponse(status_code=503, content={"status": "not_ready"})
        try:
            with factory() as db:
                for table in ("tenants", "tenant_resources", "roles", "users", "login_sessions"):
                    db.execute(text(f"SELECT 1 FROM {table} WHERE 1=0"))
        except SQLAlchemyError:
            return JSONResponse(status_code=503, content={"status": "not_ready"})
        return {"status": "ready", "scope": "identity"}

    return app


app = create_app()
