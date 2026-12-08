from uuid import uuid4

import pytest

from enterprise_assistant.context_resolution import ContextConflict, ContextPatch, HistoryTurn, resolve_patch
from enterprise_assistant.contracts import Constraint, Intent


def history():
    return HistoryTurn(turn_id=uuid4(), question="How many active staff?", status="not_implemented",
        intent=Intent(kind="database", language="en", resolved_question="Count active staff",
            context_action="new", entities=("staff",), population="staff", operation="count",
            filters=(Constraint(field="status", operator="eq", values=("active",)),), measures=("count",)))


def test_total_correction_removes_only_explicit_filter():
    prior = history()
    current = prior.intent.model_copy(update={"context_action": "correction", "language": "roman-urdu",
        "resolved_question": "Count all staff", "filters": ()})
    assert resolve_patch(current, ContextPatch(base_turn_id=prior.turn_id, changed_fields=("filters",)),
                         (prior,)) == current


def test_inherited_filter_cannot_disappear_silently():
    prior = history()
    current = prior.intent.model_copy(update={"context_action": "followup", "filters": ()})
    with pytest.raises(ContextConflict, match="undeclared_semantic_change"):
        resolve_patch(current, ContextPatch(base_turn_id=prior.turn_id), (prior,))


def test_replacing_filter_preserves_population_and_operation():
    prior = history()
    current = prior.intent.model_copy(update={"context_action": "followup",
        "filters": (Constraint(field="status", operator="eq", values=("inactive",)),)})
    patch = ContextPatch(base_turn_id=prior.turn_id, changed_fields=("filters",))
    assert resolve_patch(current, patch, (prior,)).population == "staff"


def test_reference_must_be_in_authorized_history():
    prior = history()
    current = prior.intent.model_copy(update={"context_action": "followup"})
    with pytest.raises(ContextConflict, match="unknown_context_reference"):
        resolve_patch(current, ContextPatch(base_turn_id=uuid4()), (prior,))


def test_new_topic_does_not_inherit_filters():
    prior = history()
    current = Intent(kind="documents", language="ar", resolved_question="Leave policy", context_action="new")
    assert resolve_patch(current, ContextPatch(), (prior,)).filters == ()


def test_clarification_answer_requires_pending_turn():
    prior = history()
    current = prior.intent.model_copy(update={"context_action": "clarification_answer"})
    with pytest.raises(ContextConflict, match="no_pending_clarification"):
        resolve_patch(current, ContextPatch(base_turn_id=prior.turn_id), (prior,))
