from uuid import uuid4

import pytest

from enterprise_assistant.contracts import Intent, IntentKind, Question, TenantContext, WorkflowResult
from enterprise_assistant.graph import build_graph


def context():
    return TenantContext(tenant_id=uuid4(), user_id=uuid4(), database_id=uuid4(),
                         document_index_id=uuid4())


@pytest.mark.parametrize("kind", list(IntentKind))
def test_only_selected_branch_runs(kind):
    tenant = context()
    question = Question(request_id=uuid4(), conversation_id=uuid4(), text="Original")
    calls = []

    def classify(q, ctx):
        assert q == question and ctx == tenant
        return Intent(kind=kind, language="roman-urdu", resolved_question="Resolved",
                      context_action="new",
                      clarification="Please clarify" if kind == IntentKind.CLARIFICATION else None)

    def handler_for(selected):
        def handle(q, intent, ctx):
            calls.append(selected)
            assert q == question and ctx == tenant and intent.kind == selected
            return WorkflowResult(status="unavailable", error_code="test_only")
        return handle

    graph = build_graph(classify, {k: handler_for(k) for k in IntentKind})
    result = graph.invoke({"question": question}, context=tenant)
    assert calls == [kind]
    assert result["route"] == kind.value
    assert result["question"] == question


def test_missing_handler_is_not_success():
    graph = build_graph(lambda q, t: Intent(kind="database", language="en",
                        resolved_question=q.text, context_action="new"), {})
    result = graph.invoke({"question": Question(request_id=uuid4(),
                          conversation_id=uuid4(), text="Query")}, context=context())
    assert result["result"].status == "not_implemented"
