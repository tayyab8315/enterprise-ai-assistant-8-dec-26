from contextlib import contextmanager
from uuid import uuid4

from sqlalchemy import Column, Integer, MetaData, Table, create_engine

from enterprise_assistant import sql_workflow as module
from enterprise_assistant.business_policy import Grant
from enterprise_assistant.catalog import discover
from enterprise_assistant.contracts import Intent, Question, TenantContext
from enterprise_assistant.llm_gateway import RequestBudget
from enterprise_assistant.prompts import load_prompts


def test_review_and_result_grounding(monkeypatch):
    engine = create_engine("sqlite://")
    meta = MetaData()
    table = Table("fixture_items", meta, Column("id", Integer, primary_key=True))
    meta.create_all(engine)
    with engine.begin() as conn:
        conn.execute(table.insert(), [{"id": 1}, {"id": 2}])
    grants = {table.name: Grant(table_name=table.name, columns=("id",), row_policy={"mode": "all"})}
    monkeypatch.setattr(module, "load_grants", lambda db, tenant: grants)
    monkeypatch.setattr(module, "load_definitions", lambda db, tenant, grants: ())
    monkeypatch.setattr(module, "resolve_database_url", lambda db, tenant: engine.url)

    class Catalog:
        def get(self, db, tenant, **kwargs):
            with engine.connect() as conn:
                return discover(conn, grants)

    class Pools:
        calls = 0
        @contextmanager
        def connect(self, db, tenant):
            self.calls += 1
            with engine.connect() as conn:
                yield conn

    class Gateway:
        approved = False
        sql = "SELECT COUNT(*) AS total FROM fixture_items"
        def structured(self, **kwargs):
            if kwargs["schema"] is module.QueryPlan:
                return module.QueryPlan(sql=self.sql, heading="Natija",
                    empty_message="Koi record nahi mila", partial_message="Sirf kuch records")
            assert kwargs["schema"] is module.QueryReview
            return module.QueryReview(approved=self.approved, reason="fixture")

    gateway, pools = Gateway(), Pools()
    workflow = module.SQLWorkflow(pools, Catalog(), gateway, load_prompts(), max_repairs=0, max_rows=1)
    tenant = TenantContext(tenant_id=uuid4(), user_id=uuid4(), database_id=uuid4(), document_index_id=uuid4())
    question = Question(request_id=uuid4(), conversation_id=uuid4(), text="Total?")
    intent = Intent(kind="database", language="roman-urdu", resolved_question="Count items", context_action="new")

    def call():
        return workflow.run(None, RequestBudget(6, 30, 50000, 2000, 24000), question, intent, tenant)

    rejected = call()
    assert rejected.status == "unavailable" and rejected.error_code == "semantic_review_rejected"
    assert pools.calls == 0
    gateway.approved = True
    result = call()
    assert result.status == "ok" and result.data_rows == ((2,),)
    assert result.semantic_review == "model_approved"
    assert "| 2 |" in result.answer
    gateway.sql = "SELECT id FROM fixture_items ORDER BY id"
    partial = call()
    assert partial.status == "partial" and partial.data_rows == ((1,),)
    gateway.sql = "SELECT id FROM fixture_items WHERE id = 999"
    empty = call()
    assert empty.status == "ok" and empty.data_rows == () and empty.answer == "Koi record nahi mila"
    engine.dispose()


def test_exact_strings_and_safe_presentation():
    from enterprise_assistant.contracts import WorkflowResult
    result = WorkflowResult(status="ok", answer="Result", data_columns=("text",), data_rows=(("  A  ",),))
    assert result.data_rows == (("  A  ",),)
    assert "<script>" not in module.md("<script>")
    assert "\\|" in module.md("A|B")
