from contextlib import contextmanager
from threading import Barrier, Lock
from uuid import uuid4

import pytest

from enterprise_assistant import hybrid_workflow as mod
from enterprise_assistant.contracts import Intent, Question, TenantContext, WorkflowResult
from enterprise_assistant.llm_gateway import Attempt, ModelFailure, RequestBudget
from enterprise_assistant.prompts import load_prompts


def task(kind, text):
    return Intent(kind=kind, language="roman-urdu", resolved_question=text, context_action="new")


def plan(mode="independent", requires_synthesis=False):
    return mod.HybridPlan(mode=mode, requires_synthesis=requires_synthesis,
        database=task("database", "Count authorized records"),
        documents=task("documents", "Find authorized policy"),
        database_label="Database records", document_label="Document policy",
        unavailable_label="Source unavailable", partial_label="Incomplete answer",
        synthesis_label="Combined explanation")


def db_result():
    return WorkflowResult(status="ok", answer="Total: 7", data_columns=("total",),
                          data_rows=((7,),), semantic_review="model_approved")


def doc_result():
    return WorkflowResult(status="ok", answer="Policy evidence [1]", evidence_refs=("chunk-1",),
                          semantic_review="model_approved")


def unavailable():
    return WorkflowResult(status="unavailable", error_code="source_unavailable")


def budget(calls=12):
    return RequestBudget(calls, 30, 50000, 2000, 24000)


def context():
    return TenantContext(tenant_id=uuid4(), user_id=uuid4(), database_id=uuid4(),
        document_index_id=uuid4(), permissions=("chat:use", "database:read", "documents:read"))


def question():
    return Question(request_id=uuid4(), conversation_id=uuid4(), text="Records aur policy?")


def test_combine_keeps_authoritative_values_and_citations():
    result = mod.combine(plan(), db_result(), doc_result())
    assert result.status == "ok"
    assert result.data_rows == ((7,),) and result.evidence_refs == ("chunk-1",)
    assert result.answer.index("Database records") < result.answer.index("Document policy")


def test_partial_and_denied_are_distinct():
    result = mod.combine(plan(), db_result(), unavailable())
    assert result.status == "partial" and result.data_rows == ((7,),)
    assert "Incomplete answer" in result.answer
    denied = mod.combine(plan(), db_result(), WorkflowResult(status="access_denied", error_code="denied"))
    assert denied.status == "access_denied" and denied.answer is None and not denied.data_rows


def test_branch_budget_caps_and_deadline():
    parent = budget()
    parent.attempts.append(Attempt("openrouter", "m", "m", "ok", 10, 10, 20, 30))
    a, b = mod.split_budget(parent, reserve=2)
    assert a.max_calls + b.max_calls + len(parent.attempts) + 2 == parent.max_calls
    assert a.max_reported_tokens + b.max_reported_tokens <= parent.max_reported_tokens - 30
    assert a.started == b.started == parent.started
    assert a.attempts is not b.attempts
    with pytest.raises(ModelFailure):
        mod.split_budget(budget(3))


class Gateway:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []
    def structured(self, **kwargs):
        self.calls.append(kwargs["schema"])
        response = self.outputs.pop(0)
        assert isinstance(response, kwargs["schema"])
        return response


class Agent:
    def __init__(self, result):
        self.result = result
        self.calls = []
    def run(self, db, budget, q, i, tenant):
        self.calls.append((db, q, i))
        return self.result


def test_parallel_separate_sessions_and_budget_telemetry(monkeypatch):
    monkeypatch.setattr(mod, "live_scope", lambda db, tenant: "scope")
    barrier, lock = Barrier(2), Lock()
    sessions = []
    @contextmanager
    def factory():
        session = object()
        with lock:
            sessions.append(session)
        yield session

    class ParallelAgent(Agent):
        def run(self, db, budget, q, i, tenant):
            barrier.wait(timeout=3)
            budget.attempts.append(Attempt("openrouter", "m", "m", "ok", 1, 1, 1, 2))
            return super().run(db, budget, q, i, tenant)

    sql, rag = ParallelAgent(db_result()), ParallelAgent(doc_result())
    gateway = Gateway([plan(), mod.HybridReview(approved=True)])
    workflow = mod.HybridWorkflow(sql, rag, gateway, load_prompts(), session_factory=factory)
    b = budget()
    result = workflow.run(object(), b, question(), task("hybrid", "Records and policy"), context())
    assert result.status == "ok"
    assert len(sessions) == 2 and sql.calls[0][0] is not rag.calls[0][0]
    assert len(b.attempts) == 2
    assert sql.calls[0][1].text == "Count authorized records"


def test_dependent_never_sends_first_result_without_approval(monkeypatch):
    monkeypatch.setattr(mod, "live_scope", lambda db, tenant: "scope")
    sql, rag = Agent(db_result()), Agent(doc_result())
    gateway = Gateway([plan("database_first", True), mod.HybridReview(approved=True)])
    workflow = mod.HybridWorkflow(sql, rag, gateway, load_prompts())
    result = workflow.run(object(), budget(), question(), task("hybrid", "Records and policy"), context())
    assert result.status == "partial" and result.data_rows == ((7,),)
    assert not rag.calls and gateway.calls == [mod.HybridPlan, mod.HybridReview]


def test_dependent_review_and_synthesis_rejection(monkeypatch):
    monkeypatch.setattr(mod, "live_scope", lambda db, tenant: "scope")
    sql, rag = Agent(db_result()), Agent(doc_result())
    refined = task("documents", "Find policy for verified first result")
    candidate = mod.Synthesis(text="Unsupported conclusion", sources=("database", "documents"))
    gateway = Gateway([plan("database_first", True), mod.HybridReview(approved=True),
        refined, mod.HybridReview(approved=True), candidate, mod.HybridReview(approved=False)])
    workflow = mod.HybridWorkflow(sql, rag, gateway, load_prompts(), allow_cross_source=True)
    result = workflow.run(object(), budget(), question(), task("hybrid", "Records and policy"), context())
    assert rag.calls[0][2] == refined
    assert result.status == "partial" and "Unsupported conclusion" not in result.answer
    assert result.evidence_refs == ("chunk-1",)


def test_rejected_plan_never_invokes_sources(monkeypatch):
    monkeypatch.setattr(mod, "live_scope", lambda db, tenant: "scope")
    sql, rag = Agent(db_result()), Agent(doc_result())
    gateway = Gateway([plan(), mod.HybridReview(approved=False)])
    workflow = mod.HybridWorkflow(sql, rag, gateway, load_prompts())
    result = workflow.run(object(), budget(), question(), task("hybrid", "Records and policy"), context())
    assert result.error_code == "hybrid_plan_unverified" and not sql.calls and not rag.calls


def test_required_synthesis_without_approval_is_partial(monkeypatch):
    monkeypatch.setattr(mod, "live_scope", lambda db, tenant: "scope")
    gateway = Gateway([plan(requires_synthesis=True), mod.HybridReview(approved=True)])
    workflow = mod.HybridWorkflow(Agent(db_result()), Agent(doc_result()), gateway, load_prompts())
    result = workflow.run(object(), budget(), question(), task("hybrid", "Compare records and policy"), context())
    assert result.status == "partial" and result.data_rows == ((7,),)


def test_scope_change_discards_results(monkeypatch):
    states = iter(["scope", "scope", "changed"])
    monkeypatch.setattr(mod, "live_scope", lambda db, tenant: next(states))
    gateway = Gateway([plan(), mod.HybridReview(approved=True)])
    workflow = mod.HybridWorkflow(Agent(db_result()), Agent(doc_result()), gateway, load_prompts())
    result = workflow.run(object(), budget(), question(), task("hybrid", "Records and policy"), context())
    assert result.status == "access_denied" and not result.data_rows
