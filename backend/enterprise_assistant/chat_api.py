"""Opt-in authenticated chat API. No client-selected tenant, SQL or graph state."""
import csv
from time import monotonic
from .telemetry import chat_event
from .rate_limit import concurrency_slot
from io import StringIO
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, Query
from pydantic import Field
from sqlalchemy import select, func
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from .auth_api import current_context, get_db, get_token, get_tokens
from .contracts import Question, StrictModel, TenantContext, WorkflowResult
from .memory import DuplicateRequest, create_conversation, live_scope, owned_conversation
from .memory_models import Conversation, ConversationTurn
from .security import AuthenticationFailed, AuthorizationFailed, TokenService

router = APIRouter(prefix="/chat", tags=["chat"], dependencies=[Depends(get_token)])


class TurnRequest(StrictModel):
    request_id: UUID
    text: str = Field(min_length=1, max_length=20000)
    response_format: Literal["json", "csv"] = "json"


def denied():
    return HTTPException(403, "Access denied")


def ensure_session(db, service, token, tenant):
    if service.authenticate(db, token)[0] != tenant:
        raise AuthorizationFailed()


def current_boundary(db, tenant, conversation_id, scope):
    """Never restore pre-boundary history simply because a previous role is restored."""
    return db.scalar(select(func.max(ConversationTurn.sequence)).where(
        ConversationTurn.conversation_id == conversation_id,
        ConversationTurn.tenant_id == tenant.tenant_id,
        ConversationTurn.user_id == tenant.user_id,
        ConversationTurn.authorization_scope != scope)) or 0


def csv_cell(value):
    # Always prefix strings (including headers) with a literal apostrophe.
    # This intentionally changes CSV text representation to block spreadsheet formulas.
    if value is None:
        return ""
    if isinstance(value, str):
        return "'" + value
    return value


def browser_result(result: WorkflowResult):
    """Preserve integers outside JavaScript's exact integer range on the wire."""
    payload = result.model_dump(mode="json")
    payload["data_rows"] = [
        [str(v) if type(v) is int and abs(v) > 9007199254740991 else v for v in row]
        for row in result.data_rows
    ]
    return payload


def export_csv(result: WorkflowResult):
    if result.status not in {"ok", "partial"} or not result.data_columns:
        raise HTTPException(409, "No exportable result")
    out = StringIO(newline="")
    writer = csv.writer(out, quoting=csv.QUOTE_ALL)
    writer.writerow([csv_cell(v) for v in result.data_columns])
    writer.writerows([csv_cell(v) for v in row] for row in result.data_rows)
    return Response(content=out.getvalue(), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="query-result.csv"',
                 "Cache-Control": "no-store", "X-Result-Status": result.status.value})


@router.post("/conversations", status_code=201)
def new_conversation(db: Session = Depends(get_db), tenant: TenantContext = Depends(current_context)):
    try:
        cid = create_conversation(db, tenant)
        db.commit()
        return {"conversation_id": cid}
    except (AuthorizationFailed, AuthenticationFailed):
        db.rollback()
        raise denied() from None


@router.get("/conversations")
def conversations(db: Session = Depends(get_db), tenant: TenantContext = Depends(current_context)):
    try:
        live_scope(db, tenant)
        rows = db.scalars(select(Conversation).where(Conversation.tenant_id == tenant.tenant_id,
            Conversation.user_id == tenant.user_id).order_by(Conversation.created_at.desc(), Conversation.id)
            .limit(100)).all()
        return {"conversations": [{"conversation_id": row.id, "created_at": row.created_at}
                                   for row in rows]}
    except (AuthorizationFailed, AuthenticationFailed):
        raise denied() from None


@router.get("/conversations/{conversation_id}/turns")
def history(conversation_id: UUID, db: Session = Depends(get_db),
            tenant: TenantContext = Depends(current_context),
            before: int | None = Query(default=None, ge=1), limit: int = Query(default=50, ge=1, le=100)):
    try:
        scope = live_scope(db, tenant)
        owned_conversation(db, tenant, conversation_id)
        boundary = current_boundary(db, tenant, conversation_id, scope)
        statement = select(ConversationTurn).where(
            ConversationTurn.conversation_id == conversation_id,
            ConversationTurn.tenant_id == tenant.tenant_id,
            ConversationTurn.user_id == tenant.user_id,
            ConversationTurn.authorization_scope == scope,
            ConversationTurn.sequence > boundary
        )
        if before is not None:
            statement = statement.where(ConversationTurn.sequence < before)
        rows = db.scalars(statement.order_by(ConversationTurn.sequence.desc()).limit(limit + 1)).all()
        has_more = len(rows) > limit
        rows = rows[:limit]
        # Persisted results are historical snapshots. Current row ownership and
        # document content can change; do not serve them again from history.
        # User questions are also withheld here to avoid replay of sensitive
        # pasted data after business-record or document changes.
        turns = [{"request_id": row.request_id, "sequence": row.sequence,
                  "created_at": row.created_at, "status": row.result.get("status"),
                  "answer": None, "question": None, "historical_content_withheld": True}
                 for row in reversed(rows)]
        if live_scope(db, tenant) != scope:
            raise AuthorizationFailed()
        return {"conversation_id": conversation_id, "turns": turns,
                "next_before": rows[-1].sequence if has_more else None}
    except (AuthorizationFailed, AuthenticationFailed):
        raise denied() from None


@router.post("/conversations/{conversation_id}/turns")
def ask(conversation_id: UUID, body: TurnRequest, request: Request,
        db: Session = Depends(get_db), tenant: TenantContext = Depends(current_context),
        token: str = Depends(get_token), tokens: TokenService = Depends(get_tokens)):
    service = getattr(request.app.state, "conversation_service", None)
    if service is None:
        raise HTTPException(503, "Chat service unavailable")
    try:
        scope = live_scope(db, tenant)
        q = Question(request_id=body.request_id, conversation_id=conversation_id, text=body.text)
        started = monotonic()
        settings = request.app.state.rate_settings
        limiter = request.app.state.rate_limiter
        with concurrency_slot(limiter, "tenant", str(tenant.tenant_id),
                              settings.tenant_concurrent_turns, settings.concurrency_lease_seconds):
            with concurrency_slot(limiter, "user", str(tenant.user_id),
                                  settings.user_concurrent_turns, settings.concurrency_lease_seconds):
                outcome, _attempts = service.run(db, tenant, q)
        # Revalidate token/session and authorization immediately before publishing.
        ensure_session(db, tokens, token, tenant)
        if live_scope(db, tenant) != scope:
            raise AuthorizationFailed()
        result = outcome.result
        elapsed_ms = round((monotonic()-started)*1000)
        chat_event(db, tenant, outcome, _attempts, elapsed_ms)
        db.commit()
        if body.response_format == "csv":
            return export_csv(result)
        # No internal prompts, raw SQL, provider traces, checkpoint IDs or keys.
        return {"request_id": body.request_id, "conversation_id": conversation_id,
                "route": outcome.route, "language": outcome.intent.language if outcome.intent else None,
                "result": browser_result(result),
                "diagnostics": {"elapsed_ms": elapsed_ms, "model_calls": len(_attempts)} }
    except (AuthorizationFailed, AuthenticationFailed):
        db.rollback()
        raise denied() from None
    except DuplicateRequest:
        db.rollback()
        raise HTTPException(409, "Duplicate request ID") from None
    except OperationalError as exc:
        db.rollback()
        if getattr(exc.orig, "sqlstate", None) == "55P03":
            raise HTTPException(409, "Conversation busy") from None
        raise HTTPException(503, "Chat storage unavailable") from None
