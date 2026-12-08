from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class IntentKind(StrEnum):
    DATABASE = "database"
    DOCUMENTS = "documents"
    HYBRID = "hybrid"
    COMPANY = "company"
    ANALYSIS = "analysis"
    WRITING = "writing"
    METADATA = "metadata"
    CONVERSATION = "conversation"
    CLARIFICATION = "clarification"
    OUT_OF_SCOPE = "out_of_scope"


class TenantContext(StrictModel):
    """Construct only after server-side authentication and authorization."""
    tenant_id: UUID
    user_id: UUID
    database_id: UUID
    document_index_id: UUID
    permissions: tuple[str, ...] = ()


class Question(StrictModel):
    request_id: UUID
    conversation_id: UUID
    text: str = Field(min_length=1, max_length=20000)


class Constraint(StrictModel):
    field: str = Field(min_length=1)
    operator: Literal["eq", "ne", "lt", "lte", "gt", "gte", "in", "between", "is_null", "is_not_null"]
    values: tuple[str | int | float | bool, ...] = ()


class Intent(StrictModel):
    version: Literal["1.0"] = "1.0"
    kind: IntentKind
    language: str = Field(min_length=1, max_length=80)
    resolved_question: str = Field(min_length=1)
    context_action: Literal["new", "followup", "correction", "clarification_answer"]
    entities: tuple[str, ...] = ()
    population: str | None = None
    operation: str | None = None
    filters: tuple[Constraint, ...] = ()
    measures: tuple[str, ...] = ()
    dimensions: tuple[str, ...] = ()
    clarification: str | None = None

    @model_validator(mode="after")
    def check_clarification(self):
        if self.kind == IntentKind.CLARIFICATION and not self.clarification:
            raise ValueError("Clarification requires a focused question")
        if self.kind != IntentKind.CLARIFICATION and self.clarification is not None:
            raise ValueError("Clarification must use its own route")
        return self


class ResultStatus(StrEnum):
    OK = "ok"
    PARTIAL = "partial"
    CLARIFICATION = "clarification"
    OUT_OF_SCOPE = "out_of_scope"
    ACCESS_DENIED = "access_denied"
    UNAVAILABLE = "unavailable"
    NOT_IMPLEMENTED = "not_implemented"
    ERROR = "error"


class WorkflowResult(StrictModel):
    # Preserve exact database strings, including meaningful whitespace.
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=False)
    status: ResultStatus
    answer: str | None = None
    evidence_refs: tuple[str, ...] = ()
    error_code: str | None = None
    data_columns: tuple[str, ...] = ()
    data_rows: tuple[tuple[str | int | float | bool | None, ...], ...] = ()
    semantic_review: Literal["model_approved"] | None = None
    analysis_metrics: tuple[tuple[str, str], ...] = ()
    chart: dict | None = None

    @model_validator(mode="after")
    def validate_result(self):
        if self.data_rows and (not self.data_columns or any(len(r) != len(self.data_columns) for r in self.data_rows)):
            raise ValueError("Result data shape mismatch")
        if self.status not in {ResultStatus.OK, ResultStatus.PARTIAL} and (self.data_columns or self.data_rows or self.semantic_review or self.analysis_metrics or self.chart):
            raise ValueError("Only successful or partial results may carry data")
        if self.status in {ResultStatus.OK, ResultStatus.PARTIAL, ResultStatus.CLARIFICATION, ResultStatus.OUT_OF_SCOPE} and not self.answer:
            raise ValueError("An answer is required for this status")
        if self.status in {ResultStatus.ERROR, ResultStatus.NOT_IMPLEMENTED, ResultStatus.UNAVAILABLE, ResultStatus.ACCESS_DENIED} and not self.error_code:
            raise ValueError("A machine-readable error code is required")
        return self
