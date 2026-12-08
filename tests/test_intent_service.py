from uuid import uuid4

import pytest

from enterprise_assistant.contracts import Intent, Question, TenantContext
from enterprise_assistant.intent_service import Decision, IntentService, RouterContext
from enterprise_assistant.llm_gateway import ModelFailure, RequestBudget
from enterprise_assistant.prompts import load_prompts


def run(kind, *, permissions=("chat:use", "database:read"), reply=None, clarification=None):
    class Gateway:
        calls = 0
        def structured(self, **kwargs):
            self.calls += 1
            assert "original question" in kwargs["user"]
            return Decision(intent=Intent(kind=kind, language="roman-urdu",
                resolved_question="original question", context_action="new",
                clarification=clarification), reply=reply)
    gateway = Gateway()
    service = IntentService(gateway, load_prompts())
    tenant = TenantContext(tenant_id=uuid4(), user_id=uuid4(), database_id=uuid4(),
                           document_index_id=uuid4(), permissions=permissions)
    q = Question(request_id=uuid4(), conversation_id=uuid4(), text="original question")
    result = service.run(q, tenant, RouterContext(), RequestBudget(3, 30, 30000, 1000, 3000))
    assert result.question == q
    return result, gateway.calls


def test_database_routes_without_fabricated_answer():
    result, calls = run("database")
    assert calls == 1 and result.route == "database"
    assert result.result.status == "not_implemented"


def test_direct_out_of_scope_one_call():
    result, calls = run("out_of_scope", reply="Yeh company ke scope se bahar hai.")
    assert calls == 1 and result.result.status == "out_of_scope"


def test_clarification_one_call():
    result, calls = run("clarification", clarification="Kis period ke liye?")
    assert calls == 1 and result.result.answer == "Kis period ke liye?"


def test_permission_before_model():
    result, calls = run("database", permissions=())
    assert calls == 0 and result.result.status == "access_denied"


def test_source_permission_after_classification():
    result, calls = run("documents")
    assert calls == 1 and result.result.status == "access_denied"


def test_retrieval_route_cannot_return_direct_reply():
    with pytest.raises(ValueError):
        Decision(intent=Intent(kind="database", language="en", resolved_question="count",
                              context_action="new"), reply="Invented result")
