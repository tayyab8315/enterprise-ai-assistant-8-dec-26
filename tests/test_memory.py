from contextlib import nullcontext
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from enterprise_assistant import business_models, memory_models
from enterprise_assistant.context_resolution import ContextReview
from enterprise_assistant.contracts import Constraint, Intent, Question, WorkflowResult
from enterprise_assistant.identity import Base, Role
from enterprise_assistant.intent_service import Decision, IntentService
from enterprise_assistant.llm_gateway import RequestBudget
from enterprise_assistant.memory import ConversationService, DuplicateRequest, create_conversation, live_scope, relevant_history
from enterprise_assistant.memory_models import ConversationTurn
from enterprise_assistant.prompts import load_prompts
from enterprise_assistant.provision import provision
from enterprise_assistant.security import AuthorizationFailed, resolve_context


class Gateway:
    def __init__(self):
        self.outputs = []
        self.calls = []
    def structured(self, **kwargs):
        self.calls.append(kwargs["schema"])
        return self.outputs.pop(0)


@pytest.fixture
def system():
    engine = create_engine("sqlite://")
    @event.listens_for(engine, "connect")
    def enable_fk(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        _, au = provision(db, "alpha", "Alpha", "alpha@example.test", "test-password-123",
                          "BUSINESS_DB_ALPHA_URL", "mysql", ["chat:use", "database:read"])
        _, bu = provision(db, "beta", "Beta", "beta@example.test", "test-password-123",
                          "BUSINESS_DB_BETA_URL", "mysql", ["chat:use", "database:read"])
        alpha, beta = resolve_context(db, au), resolve_context(db, bu)
        cid = create_conversation(db, alpha)
        db.commit()
    gateway, saver = Gateway(), InMemorySaver()
    def service():
        return ConversationService(IntentService(gateway, load_prompts()), lambda: nullcontext(saver),
                                   lambda: RequestBudget(6, 30, 50000, 2000, 24000))
    yield engine, alpha, beta, cid, gateway, saver, service
    engine.dispose()


def initial():
    return Intent(kind="database", language="en", resolved_question="Count active staff",
                  context_action="new", entities=("staff",), population="staff", operation="count",
                  filters=(Constraint(field="status", operator="eq", values=("active",)),),
                  measures=("count",))


def ask(db, service, tenant, cid, text, **kwargs):
    q = Question(request_id=uuid4(), conversation_id=cid, text=text)
    outcome, _ = service.run(db, tenant, q, **kwargs)
    db.commit()
    return q, outcome


def test_persistent_followup_across_service_instances(system):
    engine, alpha, _, cid, gateway, saver, service = system
    gateway.outputs = [Decision(intent=initial())]
    with Session(engine) as db:
        _, first = ask(db, service(), alpha, cid, "How many active staff?")
        assert first.result.status == "not_implemented"
        turn = db.scalar(select(ConversationTurn))
        base_id = turn.id
        first_thread = turn.checkpoint_thread
    next_intent = initial().model_copy(update={"context_action": "correction", "language": "roman-urdu",
        "filters": (), "resolved_question": "Count all staff"})
    gateway.outputs = [Decision(intent=next_intent, patch={"base_turn_id": base_id,
                       "changed_fields": ["filters"]}), ContextReview(approved=True)]
    with Session(engine) as db:
        _, result = ask(db, service(), alpha, cid, "Maine total pooche")
        assert result.intent == next_intent
        rows = db.scalars(select(ConversationTurn).order_by(ConversationTurn.sequence)).all()
        assert [r.sequence for r in rows] == [1, 2]
        assert rows[1].checkpoint_thread != first_thread
        assert saver.get_tuple({"configurable": {"thread_id": first_thread}}) is not None
        assert str(alpha.tenant_id) in rows[1].checkpoint_thread
    assert gateway.calls == [Decision, Decision, ContextReview]


def test_cross_tenant_access_rejected_before_model(system):
    engine, _, beta, cid, gateway, _, service = system
    with Session(engine) as db:
        with pytest.raises(AuthorizationFailed):
            ask(db, service(), beta, cid, "Read other conversation")
    assert gateway.calls == []


def test_misclassified_new_topic_review_blocks_handler(system):
    engine, alpha, _, cid, gateway, _, service = system
    gateway.outputs = [Decision(intent=initial())]
    with Session(engine) as db:
        ask(db, service(), alpha, cid, "How many active staff?")
    gateway.outputs = [Decision(intent=initial()), ContextReview(approved=False)]
    called = []
    with Session(engine) as db:
        _, result = ask(db, service(), alpha, cid, "Maine total pooche",
            handlers={initial().kind: lambda *args: called.append(args)})
        assert result.result.error_code == "context_unverified"
    assert called == []


def test_history_does_not_reuse_old_result_data(system):
    engine, alpha, _, cid, gateway, _, service = system
    gateway.outputs = [Decision(intent=initial())]
    with Session(engine) as db:
        ask(db, service(), alpha, cid, "Count staff",
            handlers={initial().kind: lambda *args: WorkflowResult(status="ok", answer="PRIVATE RESULT")})
        history = relevant_history(db, alpha, cid, live_scope(db, alpha))
        assert history and "PRIVATE RESULT" not in history[0].model_dump_json()


def test_duplicate_request_is_not_replayed(system):
    engine, alpha, _, cid, gateway, _, service = system
    gateway.outputs = [Decision(intent=initial())]
    with Session(engine) as db:
        q, _ = ask(db, service(), alpha, cid, "Count staff")
        with pytest.raises(DuplicateRequest):
            service().run(db, alpha, q)
    assert len(gateway.calls) == 1


def test_permission_change_excludes_previous_history(system):
    engine, alpha, _, cid, gateway, _, service = system
    gateway.outputs = [Decision(intent=initial())]
    with Session(engine) as db:
        ask(db, service(), alpha, cid, "Count staff")
        role = db.scalar(select(Role).where(Role.tenant_id == alpha.tenant_id))
        role.permissions = ["chat:use"]
        db.commit()
        changed = resolve_context(db, alpha.user_id)
        assert relevant_history(db, changed, cid, live_scope(db, changed)) == ()


def test_retrieval_clarification_survives_restart(system):
    engine, alpha, _, cid, gateway, _, service = system
    gateway.outputs = [Decision(intent=initial())]
    with Session(engine) as db:
        ask(db, service(), alpha, cid, "Count staff",
            handlers={initial().kind: lambda *args: WorkflowResult(status="clarification", answer="Which status?")})
        h = relevant_history(db, alpha, cid, live_scope(db, alpha))[0]
        assert h.clarification == "Which status?"
        assert h.status == "clarification"
    next_intent = initial().model_copy(update={"context_action":"clarification_answer",
        "language":"roman-urdu","resolved_question":"Count all staff","filters":()})
    gateway.outputs = [Decision(intent=next_intent, patch={"base_turn_id":h.turn_id,
        "changed_fields":["filters"]}), ContextReview(approved=True)]
    with Session(engine) as db:
        _, result = ask(db, service(), alpha, cid, "Sab staff",
            handlers={initial().kind: lambda *args: WorkflowResult(status="ok",answer="Fixture result")})
        assert result.intent == next_intent and result.result.status == "ok"


@pytest.mark.parametrize("question,language", [
    ("mny total pochy", "roman-urdu"),
    ("I meant the total", "en"),
    ("میرا مطلب کل تعداد ہے", "ur"),
    ("أقصد العدد الإجمالي", "ar"),
])
def test_multilingual_total_correction_contract(system, question, language):
    engine, alpha, _, cid, gateway, _, service = system
    gateway.outputs = [Decision(intent=initial())]
    with Session(engine) as db:
        ask(db, service(), alpha, cid, "How many active staff?")
        base = db.scalar(select(ConversationTurn)).id
    candidate = initial().model_copy(update={"context_action":"correction","language":language,
        "resolved_question":"Count all staff","filters":()})
    gateway.outputs = [Decision(intent=candidate,patch={"base_turn_id":base,"changed_fields":["filters"]}),
        ContextReview(approved=True)]
    with Session(engine) as db:
        _, result = ask(db, service(), alpha, cid, question,
            handlers={initial().kind: lambda q,i,t: WorkflowResult(status="ok",answer="Fixture result")})
        assert result.question.text == question
        assert result.intent == candidate
        assert result.result.status == "ok"
