"""Authorized history and transactionally ordered conversation turns."""
from collections.abc import Mapping
from hashlib import sha256
import json
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from .business_policy import load_definitions, load_grants
from .context_resolution import HistoryTurn
from .document_access import document_scope
from .contracts import Intent, IntentKind, Question, TenantContext
from .identity import Tenant, User
from .intent_service import IntentOutcome, IntentService, RouterContext
from .memory_models import Conversation, ConversationTurn
from .security import AuthorizationFailed, require_permission, resolve_context

CONTEXT_STATUSES = {"ok", "partial", "clarification", "not_implemented"}
NON_TASK = {IntentKind.CONVERSATION, IntentKind.OUT_OF_SCOPE}


class DuplicateRequest(Exception):
    pass


def live_scope(db: Session, tenant: TenantContext) -> str:
    if resolve_context(db, tenant.user_id) != tenant:
        raise AuthorizationFailed()
    require_permission(tenant, "chat:use")
    user = db.get(User, tenant.user_id, populate_existing=True)
    grants = load_grants(db, tenant) if "database:read" in tenant.permissions else {}
    definitions = load_definitions(db, tenant, grants) if "database:read" in tenant.permissions else ()
    data = {"tenant": tenant.model_dump(mode="json"), "role": str(user.role_id),
            "grants": [g.model_dump(mode="json") for _, g in sorted(grants.items())],
            "definitions": [d.model_dump(mode="json") for d in definitions],
            "documents": document_scope(db, tenant) if "documents:read" in tenant.permissions else ()}
    return sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def create_conversation(db: Session, tenant: TenantContext) -> UUID:
    live_scope(db, tenant)
    row = Conversation(tenant_id=tenant.tenant_id, user_id=tenant.user_id)
    db.add(row)
    db.flush()
    return row.id


def owned_conversation(db: Session, tenant: TenantContext, conversation_id: UUID, *, lock=False):
    statement = select(Conversation).where(Conversation.id == conversation_id,
        Conversation.tenant_id == tenant.tenant_id, Conversation.user_id == tenant.user_id)
    if lock:
        statement = statement.with_for_update(nowait=True)
    row = db.scalar(statement.execution_options(populate_existing=True))
    if row is None:
        raise AuthorizationFailed()
    return row


def relevant_history(db: Session, tenant: TenantContext, conversation_id: UUID, scope: str,
                     *, max_turns=8, max_chars=12000) -> tuple[HistoryTurn, ...]:
    owned_conversation(db, tenant, conversation_id)
    if scope != live_scope(db, tenant):
        raise AuthorizationFailed()
    # Stop at the most recent authorization boundary. Do not revive old history
    # just because an earlier role/policy configuration is restored.
    rows = db.scalars(select(ConversationTurn).where(
        ConversationTurn.conversation_id == conversation_id,
        ConversationTurn.tenant_id == tenant.tenant_id,
        ConversationTurn.user_id == tenant.user_id).order_by(ConversationTurn.sequence.desc()).limit(40)).all()
    candidates = []
    for row in rows:
        if row.authorization_scope != scope:
            break
        status = row.result.get("status")
        if row.intent is None or status not in CONTEXT_STATUSES:
            continue
        intent = Intent.model_validate(row.intent)
        # The scope includes current visible document versions.
        # Prior retrieved answers are never provided to the model for any source.
        candidates.append(HistoryTurn(turn_id=row.id, question=row.question, intent=intent,
                          status=status, clarification=(intent.clarification or row.result.get("answer")) if status == "clarification" else None))
    # Keep recent turns and one task anchor per kind; small talk must not evict
    # every business topic. This is bounded recency/topic selection, not vector search.
    priority = candidates[:min(4, max_turns)]
    seen = {h.intent.kind for h in priority if h.intent.kind not in NON_TASK}
    for h in candidates:
        if h.intent.kind not in NON_TASK and h.intent.kind not in seen:
            priority.append(h)
            seen.add(h.intent.kind)
    chosen = set()
    used = 0
    for h in priority + candidates:
        if h.turn_id in chosen or len(chosen) >= max_turns:
            continue
        size = len(h.model_dump_json())
        if used + size > max_chars:
            continue
        used += size
        chosen.add(h.turn_id)
    return tuple(h for h in reversed(candidates) if h.turn_id in chosen)


class ConversationService:
    """Internal entry point; call in a fresh application Session transaction."""
    def __init__(self, intent_service: IntentService, saver_factory, budget_factory,
                 *, history_turns=8, history_chars=12000, handler_factory=None):
        self.intent_service = intent_service
        self.saver_factory = saver_factory
        self.budget_factory = budget_factory
        self.history_turns = history_turns
        self.history_chars = history_chars
        self.handler_factory = handler_factory

    def run(self, db: Session, tenant: TenantContext, question: Question, *, handlers: Mapping | None = None):
        from .checkpoints import thread_id
        scope = live_scope(db, tenant)
        conversation = owned_conversation(db, tenant, question.conversation_id, lock=True)
        if db.scalar(select(ConversationTurn.id).where(
            ConversationTurn.conversation_id == conversation.id,
            ConversationTurn.request_id == question.request_id)) is not None:
            raise DuplicateRequest()
        company = db.get(Tenant, tenant.tenant_id, populate_existing=True)
        history = relevant_history(db, tenant, conversation.id, scope,
                                   max_turns=self.history_turns, max_chars=self.history_chars)
        grants = load_grants(db, tenant) if "database:read" in tenant.permissions else {}
        defs = load_definitions(db, tenant, grants) if "database:read" in tenant.permissions else ()
        # Bound metadata included at routing time; the retrieval agent can load the full catalog.
        terms = tuple((d.name + ": " + d.description[:300]) for d in defs[:20])
        context = RouterContext(company_name=company.name, approved_terms=terms, history=history)
        budget = self.budget_factory()
        if handlers is None and self.handler_factory is not None:
            handlers = self.handler_factory(db, budget)
        execution_thread = thread_id(tenant, conversation.id)
        with self.saver_factory() as saver:
            outcome = self.intent_service.run(question, tenant, context, budget, handlers,
                                              checkpointer=saver, checkpoint_thread=execution_thread)
        if live_scope(db, tenant) != scope:
            raise AuthorizationFailed()
        db.add(ConversationTurn(conversation_id=conversation.id, tenant_id=tenant.tenant_id,
            user_id=tenant.user_id, request_id=question.request_id, sequence=conversation.next_sequence,
            authorization_scope=scope, question=question.text,
            intent=outcome.intent.model_dump(mode="json") if outcome.intent else None,
            result=outcome.result.model_dump(mode="json"), prompt_version=outcome.prompt_version,
            prompt_fingerprint=outcome.prompt_fingerprint, checkpoint_thread=execution_thread))
        conversation.next_sequence += 1
        db.flush()
        # Caller commits before returning to user. A failed DB transaction does not
        # make a checkpoint authoritative and it is never used as history.
        return outcome, tuple(budget.attempts)
