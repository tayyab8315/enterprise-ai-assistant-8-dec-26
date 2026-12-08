"""Analysis, company draft and authorized schema handlers."""
import json
from typing import Literal

from pydantic import Field, model_validator
from sqlalchemy.exc import SQLAlchemyError

from .analytics import AnalysisFailure, Calculation, ChartSpec, calculate, chart_data
from .contracts import Intent, IntentKind, StrictModel, WorkflowResult
from .llm_gateway import ModelFailure
from .memory import live_scope
from .resources import ResourceUnavailable
from .security import AuthenticationFailed, AuthorizationFailed, require_permission
from .sql_workflow import md


class Review(StrictModel):
    approved: bool


class AnalysisPlan(StrictModel):
    query: Intent
    calculation: Calculation | None = None
    chart: ChartSpec | None = None

    @model_validator(mode="after")
    def database_task(self):
        if self.query.kind != IntentKind.DATABASE or self.query.context_action != "new":
            raise ValueError("Expected independent database task")
        return self


class WritingPlan(StrictModel):
    source: Literal["user", "database", "documents", "hybrid", "clarification"]
    query: Intent | None = None
    clarification: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def check_source(self):
        if self.source in {"database", "documents", "hybrid"}:
            if self.query is None or self.query.kind.value != self.source or self.query.context_action != "new":
                raise ValueError("Invalid retrieval task")
        elif self.query is not None:
            raise ValueError("Unexpected retrieval task")
        if (self.source == "clarification") != bool(self.clarification):
            raise ValueError("Invalid clarification")
        return self


class Draft(StrictModel):
    text: str = Field(min_length=1, max_length=12000)


class MetadataPlan(StrictModel):
    tables: tuple[str, ...] = Field(default=(), max_length=100)
    all_tables: bool = False
    detail: Literal["names", "columns", "relationships", "definitions", "full"]
    heading: str = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def selection(self):
        if self.all_tables == bool(self.tables) or len(set(self.tables)) != len(self.tables):
            raise ValueError("Invalid table selection")
        return self


def encode(value):
    return json.dumps(value, ensure_ascii=False)


class EnterpriseWorkflows:
    def __init__(self, sql, rag, hybrid, catalog, gateway, prompts, *, writing_evidence=False):
        self.sql, self.rag, self.hybrid, self.catalog = sql, rag, hybrid, catalog
        self.gateway, self.prompts = gateway, prompts
        self.writing_evidence = writing_evidence

    def handlers(self, db, budget):
        def guarded(method):
            def handle(q, i, t):
                try:
                    scope = live_scope(db, t)
                    result = method(db, budget, q, i, t, scope)
                    if live_scope(db, t) != scope:
                        raise AuthorizationFailed()
                    return result
                except (AuthorizationFailed, AuthenticationFailed):
                    return WorkflowResult(status="access_denied", error_code="enterprise_authorization_failed")
                except (SQLAlchemyError, ResourceUnavailable):
                    return WorkflowResult(status="unavailable", error_code="enterprise_source_unavailable")
                except AnalysisFailure as exc:
                    return WorkflowResult(status="unavailable", error_code=str(exc))
                except ModelFailure as exc:
                    return WorkflowResult(status="error", error_code=exc.code)
            return handle
        return {IntentKind.ANALYSIS: guarded(self.analysis), IntentKind.WRITING: guarded(self.writing),
                IntentKind.METADATA: guarded(self.metadata)}

    def ask(self, prompt, payload, schema, budget):
        return self.gateway.structured(system=prompt, user=encode(payload), schema=schema, budget=budget)

    def reviewed(self, prompt, payload, budget):
        if not self.ask(prompt, payload, Review, budget).approved:
            raise ModelFailure("enterprise_plan_or_answer_unverified")

    def analysis(self, db, budget, q, i, t, scope):
        require_permission(t, "database:read")
        payload = {"question": q.text, "intent": i.model_dump(mode="json")}
        plan = self.ask(self.prompts.analysis_plan, payload, AnalysisPlan, budget)
        if plan.query.language != i.language:
            raise ModelFailure("analysis_language_mismatch")
        self.reviewed(self.prompts.enterprise_plan_review, {**payload, "plan": plan.model_dump(mode="json")}, budget)
        source = self.sql.run(db, budget, q.model_copy(update={"text": plan.query.resolved_question}), plan.query, t)
        if source.status != "ok":
            # A partial population is never a basis for a full-population statistic.
            if source.status == "partial":
                return source.model_copy(update={"semantic_review": None})
            return source
        if source.semantic_review != "model_approved":
            raise AnalysisFailure("analysis_unverified_source")
        answer = source.answer
        metrics = ()
        chart = None
        if plan.calculation:
            value = calculate(source, plan.calculation)
            metrics = ((plan.calculation.label, value),)
            answer += "\n\n" + md(plan.calculation.label) + ": " + md(value)
        if plan.chart:
            chart = chart_data(source, plan.chart)
        return source.model_copy(update={"answer": answer, "analysis_metrics": metrics, "chart": chart})

    def writing(self, db, budget, q, i, t, scope):
        payload = {"question": q.text, "intent": i.model_dump(mode="json")}
        plan = self.ask(self.prompts.writing_plan, payload, WritingPlan, budget)
        self.reviewed(self.prompts.enterprise_plan_review, {**payload, "plan": plan.model_dump(mode="json")}, budget)
        if plan.source == "clarification":
            return WorkflowResult(status="clarification", answer=plan.clarification)
        source = None
        if plan.query is not None:
            if not self.writing_evidence:
                return WorkflowResult(status="unavailable", error_code="writing_evidence_disclosure_not_approved")
            if plan.query.language != i.language:
                raise ModelFailure("writing_language_mismatch")
            permissions = {"database": ("database:read",), "documents": ("documents:read",),
                           "hybrid": ("database:read", "documents:read")}
            for permission in permissions[plan.source]:
                require_permission(t, permission)
            agent = {"database": self.sql, "documents": self.rag, "hybrid": self.hybrid}[plan.source]
            source = agent.run(db, budget, q.model_copy(update={"text": plan.query.resolved_question}), plan.query, t)
            if source.status not in {"ok", "partial"}:
                return source
            if source.status != "ok" or source.semantic_review != "model_approved":
                return WorkflowResult(status="unavailable", error_code="writing_complete_evidence_required")
            payload["evidence"] = {"answer": source.answer, "rows": source.data_rows,
                "columns": source.data_columns, "references": source.evidence_refs}
        if live_scope(db, t) != scope:
            raise AuthorizationFailed()
        draft = self.ask(self.prompts.writing_draft, payload, Draft, budget)
        if live_scope(db, t) != scope:
            raise AuthorizationFailed()
        self.reviewed(self.prompts.writing_review, {**payload, "draft": draft.text}, budget)
        # Preserve the original source section; generated draft cannot replace evidence.
        answer = draft.text if source is None else draft.text + "\n\n---\n\n" + source.answer
        return WorkflowResult(status="ok", answer=answer,
            evidence_refs=source.evidence_refs if source else (), semantic_review="model_approved")

    def metadata(self, db, budget, q, i, t, scope):
        require_permission(t, "database:read")
        require_permission(t, "metadata:read")
        catalog = self.catalog.get(db, t)
        names = {table.name: table for table in catalog.tables}
        if not names:
            return WorkflowResult(status="unavailable", error_code="metadata_unavailable")
        payload = {"question": q.text, "intent": i.model_dump(mode="json"),
                   "catalog": catalog.model_dump(mode="json")}
        plan = self.ask(self.prompts.metadata_plan, payload, MetadataPlan, budget)
        self.reviewed(self.prompts.enterprise_plan_review, {**payload, "plan": plan.model_dump(mode="json")}, budget)
        if not plan.all_tables and not set(plan.tables).issubset(names):
            raise ModelFailure("metadata_unknown_table")
        selected = tuple(names) if plan.all_tables else plan.tables
        lines = [md(plan.heading)]
        for name in selected:
            table = names[name]
            lines.append("\n**" + md(name) + "**")
            if plan.detail in {"columns", "full"}:
                lines.extend("- " + md(c.name) + " — " + md(c.data_type) for c in table.columns)
            if plan.detail in {"relationships", "full"}:
                lines.extend("- " + md(", ".join(r.columns)) + " → " + md(r.target_table) +
                             " (" + md(", ".join(r.target_columns)) + ")" for r in table.foreign_keys)
            if plan.detail in {"definitions", "full"}:
                lines.extend("- " + md(d.name) + ": " + md(d.description) for d in catalog.definitions if d.table_name == name)
        answer = "\n".join(lines)
        if len(answer) > 60000 or catalog.unavailable_tables:
            return WorkflowResult(status="unavailable", error_code="metadata_incomplete_or_oversized")
        return WorkflowResult(status="ok", answer=answer, semantic_review="model_approved")
