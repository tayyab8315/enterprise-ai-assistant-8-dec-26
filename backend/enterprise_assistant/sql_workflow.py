"""Dynamic SQL generation, independent review, policy compiler and exact result formatting."""
import json
import math
from datetime import date, datetime, time
from decimal import Decimal
from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy import MetaData, Table, inspect
from sqlalchemy.exc import SQLAlchemyError, ProgrammingError

from .business_policy import load_grants, load_definitions
from .contracts import IntentKind, StrictModel, WorkflowResult
from .llm_gateway import ModelFailure
from .resources import ResourceUnavailable, resolve_database_url
from .security import AuthorizationFailed
from .sql_compiler import Compiler, QueryRejected, parse_select, physical_tables


class QueryPlan(StrictModel):
    sql: str | None = Field(default=None, max_length=16000)
    clarification: str | None = Field(default=None, max_length=1000)
    heading: str = Field(min_length=1, max_length=200)
    empty_message: str = Field(min_length=1, max_length=300)
    partial_message: str = Field(min_length=1, max_length=300)

    @model_validator(mode="after")
    def one_action(self):
        if bool(self.sql) == bool(self.clarification):
            raise ValueError("Exactly one SQL or clarification is required")
        return self


class QueryReview(StrictModel):
    approved: bool
    reason: str = Field(max_length=500)


class TableSelection(StrictModel):
    tables: tuple[str, ...] = Field(min_length=1, max_length=12)


def schema_payload(catalog):
    return catalog.model_dump(mode="json")


def shortlist(catalog, gateway, prompts, budget, question, intent, max_chars):
    full = schema_payload(catalog)
    if len(json.dumps(full, ensure_ascii=False)) <= max_chars:
        return full, False
    # All authorized table names remain candidates. Do not rely on a hardcoded
    # keyword mapping or silently truncate a table list.
    index = [{"name": t.name, "columns": [c.name for c in t.columns],
              "relationships": [r.target_table for r in t.foreign_keys]} for t in catalog.tables]
    selected = gateway.structured(system=prompts.sql_selection, user=json.dumps({
        "question": question.text, "intent": intent.model_dump(mode="json"), "index": index},
        ensure_ascii=False), schema=TableSelection, budget=budget)
    names = set(selected.tables)
    if not names.issubset({t.name for t in catalog.tables}):
        raise QueryRejected("invalid_schema_selection")
    # Include authorized adjacent relationship targets where the budget permits.
    chosen = [t for t in catalog.tables if t.name in names]
    neighbors = {r.target_table for t in chosen for r in t.foreign_keys}
    names |= neighbors
    subset = {"tables": [t.model_dump(mode="json") for t in catalog.tables if t.name in names],
              "definitions": [d.model_dump(mode="json") for d in catalog.definitions if d.table_name in names],
              "unavailable_tables": list(catalog.unavailable_tables)}
    if len(json.dumps(subset, ensure_ascii=False)) > max_chars:
        raise QueryRejected("schema_budget_exceeded")
    return subset, True


def safe_cell(value):
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise QueryRejected("unsupported_result_value")
        return value
    if isinstance(value, (Decimal, date, datetime, time, UUID)):
        value = str(value)
    if not isinstance(value, str) or len(value) > 4000:
        raise QueryRejected("unsupported_result_value")
    return value


def md(value):
    # Escape Markdown and HTML, including line breaks. Values are data, not instructions.
    import html
    s = "NULL" if value is None else str(value)
    s = html.escape(s, quote=True).replace("\\", "\\\\").replace("\r", " ").replace("\n", " ")
    for char in "|*_`[]~!":
        s = s.replace(char, "\\" + char)
    return s


def format_result(plan, columns, rows, partial):
    if not rows:
        return md(plan.empty_message)
    lines = [md(plan.heading), "", "| " + " | ".join(md(c) for c in columns) + " |",
             "| " + " | ".join("---" for _ in columns) + " |"]
    lines.extend("| " + " | ".join(md(v) for v in row) + " |" for row in rows)
    if partial:
        lines.extend(["", md(plan.partial_message)])
    return "\n".join(lines)


class SQLWorkflow:
    def __init__(self, pools, catalog, gateway, prompts, *, max_rows=200, max_repairs=1,
                 max_schema_chars=22000, max_result_chars=60000):
        self.pools, self.catalog, self.gateway, self.prompts = pools, catalog, gateway, prompts
        self.max_rows, self.max_repairs = max_rows, max_repairs
        self.max_schema_chars, self.max_result_chars = max_schema_chars, max_result_chars

    def handlers(self, db, budget):
        return {IntentKind.DATABASE: lambda q, i, t: self.run(db, budget, q, i, t)}

    def run(self, db, budget, question, intent, tenant):
        try:
            grants = load_grants(db, tenant)
            definitions = load_definitions(db, tenant, grants)
            if not grants:
                return WorkflowResult(status="access_denied", error_code="no_table_grants")
            connection_url = resolve_database_url(db, tenant)
            catalog = self.catalog.get(db, tenant)
            if not catalog.tables:
                return WorkflowResult(status="unavailable", error_code="authorized_schema_unavailable")
            schema, narrowed = shortlist(catalog, self.gateway, self.prompts, budget,
                                         question, intent, self.max_schema_chars)
            error = None
            previous_sql = None
            for attempt in range(self.max_repairs + 1):
                payload = {"question": question.text, "intent": intent.model_dump(mode="json"),
                           "dialect": "mysql", "schema": schema, "schema_is_subset": narrowed,
                           "previous_failure": error, "previous_sql": previous_sql}
                plan = self.gateway.structured(system=self.prompts.sql_generation,
                    user=json.dumps(payload, ensure_ascii=False), schema=QueryPlan, budget=budget)
                if plan.clarification:
                    # A scoped clarification is not a verified answer; no SQL is executed.
                    return WorkflowResult(status="clarification", answer=plan.clarification)
                previous_sql = plan.sql
                try:
                    tree = parse_select(plan.sql)
                    physical = physical_tables(tree, grants)
                    visible = {t["name"] for t in schema["tables"]}
                    if not physical or not physical.issubset(visible):
                        raise QueryRejected("unknown_or_unselected_table")
                    review = self.gateway.structured(system=self.prompts.sql_review,
                        user=json.dumps({**payload, "plan": plan.model_dump(mode="json")}, ensure_ascii=False),
                        schema=QueryReview, budget=budget)
                    if not review.approved:
                        raise QueryRejected("semantic_review_rejected")
                    if (grants != load_grants(db, tenant) or definitions != load_definitions(db, tenant, grants)
                            or connection_url != resolve_database_url(db, tenant)):
                        raise AuthorizationFailed()
                    if budget.remaining <= 0:
                        raise ModelFailure("request_deadline_exceeded")
                    with self.pools.connect(db, tenant) as conn:
                        if conn.engine.url != connection_url:
                            raise AuthorizationFailed()
                        actual = set(inspect(conn).get_table_names())
                        if not physical.issubset(actual):
                            raise QueryRejected("schema_changed")
                        tables = {name: Table(name, MetaData(), autoload_with=conn,
                                             resolve_fks=False) for name in physical}
                        compiled = Compiler(grants, tables, tenant, self.max_rows).compile(tree)
                        # Use server-generated SQLAlchemy statements only. No raw model SQL.
                        if budget.remaining <= 0:
                            raise ModelFailure("request_deadline_exceeded")
                        with conn.execution_options(stream_results=True).execute(compiled.statement) as cursor:
                            columns = tuple(cursor.keys())
                            fetched = cursor.fetchmany(compiled.probe_limit)
                        if budget.remaining <= 0:
                            raise ModelFailure("request_deadline_exceeded")
                    if (grants != load_grants(db, tenant) or definitions != load_definitions(db, tenant, grants)
                            or connection_url != resolve_database_url(db, tenant)):
                        raise AuthorizationFailed()
                    if not columns or len(set(columns)) != len(columns):
                        raise QueryRejected("invalid_result_shape")
                    rows = tuple(tuple(safe_cell(v) for v in row) for row in fetched[:compiled.visible_limit])
                    if any(len(row) != len(columns) for row in rows):
                        raise QueryRejected("invalid_result_shape")
                    partial = len(fetched) > compiled.visible_limit
                    answer = format_result(plan, columns, rows, partial)
                    if len(answer) > self.max_result_chars:
                        raise QueryRejected("result_budget_exceeded")
                    return WorkflowResult(status="partial" if partial else "ok", answer=answer,
                        data_columns=columns, data_rows=rows, semantic_review="model_approved")
                except QueryRejected as exc:
                    error = exc.code
                    if error in {"result_budget_exceeded", "unsupported_result_value"}:
                        break
                    if attempt < self.max_repairs and error in {"unknown_or_unselected_table", "schema_changed"}:
                        catalog = self.catalog.get(db, tenant, refresh=True)
                        schema, narrowed = shortlist(catalog, self.gateway, self.prompts, budget,
                                                     question, intent, self.max_schema_chars)
                except ProgrammingError:
                    # Retry only a bounded fresh generation, not raw DB exception text.
                    error = "database_query_rejected"
                    if attempt < self.max_repairs:
                        catalog = self.catalog.get(db, tenant, refresh=True)
                        schema, narrowed = shortlist(catalog, self.gateway, self.prompts, budget,
                                                     question, intent, self.max_schema_chars)
                except SQLAlchemyError:
                    error = "database_execution_failed"
                    break
            return WorkflowResult(status="unavailable", error_code=error or "query_unverified")
        except AuthorizationFailed:
            return WorkflowResult(status="access_denied", error_code="database_authorization_failed")
        except (ResourceUnavailable, SQLAlchemyError):
            return WorkflowResult(status="unavailable", error_code="database_unavailable")
        except QueryRejected as exc:
            return WorkflowResult(status="unavailable", error_code=exc.code)
        except ModelFailure as exc:
            return WorkflowResult(status="error", error_code=exc.code)
