"""Conservative semantic patching; a model cannot silently replace inherited fields."""
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from .contracts import Intent, IntentKind, StrictModel

SemanticField = Literal["kind", "entities", "population", "operation", "filters", "measures", "dimensions"]
FIELDS = ("kind", "entities", "population", "operation", "filters", "measures", "dimensions")


class HistoryTurn(StrictModel):
    turn_id: UUID
    question: str = Field(min_length=1, max_length=20000)
    intent: Intent
    status: str
    # Only a pending clarification may be reused as model context; retrieved answers are not evidence.
    clarification: str | None = None


class ContextPatch(StrictModel):
    base_turn_id: UUID | None = None
    changed_fields: tuple[SemanticField, ...] = ()

    @model_validator(mode="after")
    def unique_fields(self):
        if len(set(self.changed_fields)) != len(self.changed_fields):
            raise ValueError("Duplicate changed fields")
        if self.changed_fields and self.base_turn_id is None:
            raise ValueError("Changes require a base turn")
        return self


class ContextConflict(Exception):
    pass


def resolve_patch(intent: Intent, patch: ContextPatch, history: tuple[HistoryTurn, ...]) -> Intent:
    if intent.context_action == "new":
        if patch.base_turn_id is not None:
            raise ContextConflict("new_intent_has_base")
        return intent
    base = next((h for h in history if h.turn_id == patch.base_turn_id), None)
    if base is None:
        raise ContextConflict("unknown_context_reference")
    if intent.context_action == "clarification_answer" and base.status != "clarification":
        raise ContextConflict("no_pending_clarification")
    if base.intent.kind in {IntentKind.CONVERSATION, IntentKind.OUT_OF_SCOPE} and intent.kind not in {IntentKind.CONVERSATION, IntentKind.OUT_OF_SCOPE}:
        raise ContextConflict("non_task_context_reference")
    if intent.context_action == "clarification_answer" and not base.clarification:
        raise ContextConflict("missing_clarification_question")
    # New output language is never inherited. All semantic fields not explicitly
    # changed must match the selected base; reject contradictions rather than
    # silently dispatch a rewritten question with mismatched structured filters.
    for field in FIELDS:
        if field not in patch.changed_fields and getattr(intent, field) != getattr(base.intent, field):
            raise ContextConflict("undeclared_semantic_change")
    if intent.kind == IntentKind.CLARIFICATION and base.intent.kind != IntentKind.CLARIFICATION and "kind" not in patch.changed_fields:
        raise ContextConflict("undeclared_route_change")
    return intent


class ContextReview(StrictModel):
    approved: bool
