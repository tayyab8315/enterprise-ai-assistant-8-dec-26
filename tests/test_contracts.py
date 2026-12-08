from uuid import uuid4

import pytest
from pydantic import ValidationError

from enterprise_assistant.contracts import Intent, Question, TenantContext, WorkflowResult


def test_intent_rejects_unknown_kind_and_extra_fields():
    base = dict(language="en", resolved_question="Question", context_action="new")
    with pytest.raises(ValidationError):
        Intent(kind="unknown", **base)
    with pytest.raises(ValidationError):
        Intent(kind="database", database_id="injected", **base)


def test_clarification_requires_question():
    with pytest.raises(ValidationError):
        Intent(kind="clarification", language="en", resolved_question="Question", context_action="new")


def test_original_question_is_immutable():
    question = Question(request_id=uuid4(), conversation_id=uuid4(), text="Original")
    with pytest.raises(ValidationError):
        question.text = "Changed"


def test_tenant_context_rejects_untrusted_extra_fields():
    with pytest.raises(ValidationError):
        TenantContext(tenant_id=uuid4(), user_id=uuid4(), database_id=uuid4(),
                      document_index_id=uuid4(), password="secret")


def test_no_false_success():
    with pytest.raises(ValidationError):
        WorkflowResult(status="ok")
    with pytest.raises(ValidationError):
        WorkflowResult(status="not_implemented")
