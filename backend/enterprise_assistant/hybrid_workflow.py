"""Hybrid retrieval: separate source execution, scoped dependency and verified synthesis."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
from typing import Literal

from pydantic import Field, model_validator
from sqlalchemy.exc import SQLAlchemyError

from .contracts import Intent, IntentKind, Question, StrictModel, WorkflowResult
from .llm_gateway import ModelFailure, RequestBudget
from .memory import live_scope
from .security import AuthorizationFailed, AuthenticationFailed, require_permission
from .sql_workflow import md


class HybridPlan(StrictModel):
    mode: Literal["independent", "database_first", "documents_first"]
    database: Intent
    documents: Intent
    database_label: str = Field(min_length=1, max_length=120)
    document_label: str = Field(min_length=1, max_length=120)
    unavailable_label: str = Field(min_length=1, max_length=200)
    partial_label: str = Field(min_length=1, max_length=200)
    synthesis_label: str = Field(min_length=1, max_length=120)

    @model_validator(mode="after")
    def validate_sources(self):
        if self.database.kind != IntentKind.DATABASE or self.documents.kind != IntentKind.DOCUMENTS:
            raise ValueError("Hybrid requires exactly one database and document task")
        if any(i.context_action != "new" for i in (self.database, self.documents)):
            raise ValueError("Subtasks must be self-contained")
        return self


class HybridReview(StrictModel):
    approved: bool


class Synthesis(StrictModel):
    text: str = Field(min_length=1, max_length=2500)
    sources: tuple[Literal["database", "documents"], ...] = Field(min_length=2, max_length=2)

    @model_validator(mode="after")
    def both_sources(self):
        if set(self.sources) != {"database", "documents"}:
            raise ValueError("Synthesis must identify both sources")
        return self


def encode(value):
    return json.dumps(value, ensure_ascii=False)


def usable(result):
    return result.status in {"ok", "partial"} and result.semantic_review == "model_approved" and bool(result.answer)


def source_payload(result):
    # No secrets, raw SQL, permissions or internal error details. Called only
    # after explicit authorization to disclose both sources to approved LLMs.
    return {"answer": result.answer, "columns": result.data_columns,
            "rows": result.data_rows, "status": result.status,
            "evidence_refs": result.evidence_refs}


def split_budget(parent, reserve=0):
    """Reserve fixed per-branch caps before concurrency, never share mutable attempts."""
    calls = parent.max_calls - len(parent.attempts) - reserve
    tokens = parent.max_reported_tokens - parent.reported_tokens
    # Reserve some reported token capacity for optional synthesis/review.
    if reserve:
        tokens -= min(tokens // 3, parent.max_output_tokens * reserve)
    if calls < 4 or tokens < 2 or parent.remaining <= 0:
        raise ModelFailure("hybrid_budget_insufficient")
    def child(c, t):
        return RequestBudget(c, parent.timeout_seconds, parent.max_input_chars,
                             parent.max_output_tokens, t, started=parent.started)
    return child(calls // 2, tokens // 2), child(calls - calls // 2, tokens - tokens // 2)


def combine(plan, database, documents, synthesis=None):
    if any(r.status == "access_denied" for r in (database, documents)):
        return WorkflowResult(status="access_denied", error_code="hybrid_source_access_denied")
    db_ok, doc_ok = usable(database), usable(documents)
    if not db_ok and not doc_ok:
        return WorkflowResult(status="unavailable", error_code="hybrid_sources_unavailable")
    complete = db_ok and doc_ok and database.status == documents.status == "ok"
    parts = []
    if synthesis is not None and complete:
        parts.extend([f"**{md(plan.synthesis_label)}**", md(synthesis.text)])
    for label, result, ok in ((plan.database_label, database, db_ok),
                              (plan.document_label, documents, doc_ok)):
        parts.extend([f"**{md(label)}**", result.answer if ok else md(plan.unavailable_label)])
    if not complete:
        parts.append(md(plan.partial_label))
    return WorkflowResult(status="ok" if complete else "partial", answer="\n\n".join(parts),
        evidence_refs=documents.evidence_refs if doc_ok else (),
        data_columns=database.data_columns if db_ok else (),
        data_rows=database.data_rows if db_ok else (),
        # A combined answer is not independently model-approved unless reviewed.
        semantic_review="model_approved" if synthesis is not None and complete else None)


class HybridWorkflow:
    def __init__(self, sql, rag, gateway, prompts, *, session_factory=None, allow_cross_source=False):
        self.sql, self.rag, self.gateway, self.prompts = sql, rag, gateway, prompts
        self.session_factory = session_factory
        self.allow_cross_source = allow_cross_source

    def handlers(self, db, budget):
        return {IntentKind.HYBRID: lambda q, i, t: self.run(db, budget, q, i, t),
                IntentKind.COMPANY: lambda q, i, t: self.company(db, budget, q, i, t)}

    def company(self, db, budget, question, intent, tenant):
        # Company knowledge is evidence-based, not a free-form model answer.
        if "documents:read" not in tenant.permissions:
            return WorkflowResult(status="access_denied", error_code="source_permission_required")
        return self.rag.run(db, budget, question, intent.model_copy(update={"kind": IntentKind.DOCUMENTS}), tenant)

    def invoke_source(self, db, budget, question, intent, tenant, scope):
        if live_scope(db, tenant) != scope:
            raise AuthorizationFailed()
        agent = self.sql if intent.kind == IntentKind.DATABASE else self.rag
        subquestion = question.model_copy(update={"text": intent.resolved_question})
        try:
            result = agent.run(db, budget, subquestion, intent, tenant)
        except ModelFailure as exc:
            result = WorkflowResult(status="error", error_code=exc.code)
        if live_scope(db, tenant) != scope:
            raise AuthorizationFailed()
        return result

    def parallel(self, db, budget, question, plan, tenant, scope):
        reserve = 2 if self.allow_cross_source else 0
        left, right = split_budget(budget, reserve=reserve)
        def worker(child, intent):
            # SQLAlchemy sessions are not thread-safe. Each branch owns a fresh one.
            with self.session_factory() as local:
                return self.invoke_source(local, child, question, intent, tenant, scope)
        try:
            if self.session_factory is None:
                return (self.invoke_source(db, left, question, plan.database, tenant, scope),
                        self.invoke_source(db, right, question, plan.documents, tenant, scope))
            with ThreadPoolExecutor(max_workers=2, thread_name_prefix="hybrid") as pool:
                a = pool.submit(worker, left, plan.database)
                b = pool.submit(worker, right, plan.documents)
                return a.result(), b.result()
        finally:
            # Parent is not used concurrently; deterministic telemetry order.
            budget.attempts.extend(left.attempts)
            budget.attempts.extend(right.attempts)

    def dependent(self, db, budget, question, intent, plan, tenant, scope):
        db_first = plan.mode == "database_first"
        first_intent, second_intent = (plan.database, plan.documents) if db_first else (plan.documents, plan.database)
        first = self.invoke_source(db, budget, question, first_intent, tenant, scope)
        second = WorkflowResult(status="unavailable", error_code="hybrid_dependency_unavailable")
        if usable(first) and first.status == "ok":
            # Never use incomplete evidence as a prerequisite. Explicit external
            # disclosure approval required, independently of source permissions.
            payload = {"question": question.text, "intent": intent.model_dump(mode="json"),
                       "second_task": second_intent.model_dump(mode="json"),
                       "first_source": first_intent.kind.value, "first_result": source_payload(first)}
            try:
                refined = self.gateway.structured(system=self.prompts.hybrid_dependency,
                    user=encode(payload), schema=Intent, budget=budget)
                if (refined.kind != second_intent.kind or refined.language != intent.language
                        or refined.context_action != "new"):
                    raise ModelFailure("hybrid_invalid_dependency")
                if live_scope(db, tenant) != scope:
                    raise AuthorizationFailed()
                review = self.gateway.structured(system=self.prompts.hybrid_dependency_review,
                    user=encode({**payload, "refined": refined.model_dump(mode="json")}),
                    schema=HybridReview, budget=budget)
                if not review.approved:
                    raise ModelFailure("hybrid_dependency_unverified")
                second = self.invoke_source(db, budget, question, refined, tenant, scope)
            except ModelFailure as exc:
                second = WorkflowResult(status="error", error_code=exc.code)
        return (first, second) if db_first else (second, first)

    def run(self, db, budget, question: Question, intent: Intent, tenant):
        try:
            require_permission(tenant, "database:read")
            require_permission(tenant, "documents:read")
            scope = live_scope(db, tenant)
            payload = {"question": question.text, "intent": intent.model_dump(mode="json")}
            plan = self.gateway.structured(system=self.prompts.hybrid_plan, user=encode(payload),
                                           schema=HybridPlan, budget=budget)
            if any(i.language != intent.language for i in (plan.database, plan.documents)):
                raise ModelFailure("hybrid_language_mismatch")
            review = self.gateway.structured(system=self.prompts.hybrid_plan_review,
                user=encode({**payload, "plan": plan.model_dump(mode="json")}),
                schema=HybridReview, budget=budget)
            if not review.approved:
                raise ModelFailure("hybrid_plan_unverified")
            if plan.mode != "independent" and not self.allow_cross_source:
                return WorkflowResult(status="unavailable", error_code="hybrid_dependency_disclosure_not_approved")
            if plan.mode == "independent":
                database, documents = self.parallel(db, budget, question, plan, tenant, scope)
            else:
                database, documents = self.dependent(db, budget, question, intent, plan, tenant, scope)
            if live_scope(db, tenant) != scope:
                raise AuthorizationFailed()
            if any(r.status == "access_denied" for r in (database, documents)):
                return combine(plan, database, documents)
            synthesis = None
            if self.allow_cross_source and all(usable(r) and r.status == "ok" for r in (database, documents)):
                evidence = {**payload, "database": source_payload(database), "documents": source_payload(documents)}
                try:
                    candidate = self.gateway.structured(system=self.prompts.hybrid_synthesis,
                        user=encode(evidence), schema=Synthesis, budget=budget)
                    if live_scope(db, tenant) != scope:
                        raise AuthorizationFailed()
                    checked = self.gateway.structured(system=self.prompts.hybrid_synthesis_review,
                        user=encode({**evidence, "candidate": candidate.model_dump(mode="json")}),
                        schema=HybridReview, budget=budget)
                    if checked.approved:
                        synthesis = candidate
                except ModelFailure:
                    # Verified source results remain available; no unsupported synthesis.
                    pass
            if live_scope(db, tenant) != scope:
                raise AuthorizationFailed()
            result = combine(plan, database, documents, synthesis)
            # If an approved cross-source synthesis was attempted but not verified,
            # preserve individual evidence and explicitly mark the response partial.
            if self.allow_cross_source and synthesis is None and result.status == "ok":
                result = result.model_copy(update={"status": "partial",
                    "answer": result.answer + "\n\n" + md(plan.partial_label)})
            return result
        except (AuthorizationFailed, AuthenticationFailed):
            return WorkflowResult(status="access_denied", error_code="hybrid_authorization_failed")
        except ModelFailure as exc:
            return WorkflowResult(status="error", error_code=exc.code)
        except SQLAlchemyError:
            return WorkflowResult(status="unavailable", error_code="hybrid_storage_unavailable")
