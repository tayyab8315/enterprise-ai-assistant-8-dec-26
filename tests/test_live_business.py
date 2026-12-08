"""Real MySQL/MariaDB engine tests with disposable synthetic data and mocked LLM.

Run only against the CI-created database. Never use a production URL.
"""
import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from enterprise_assistant.business_models import TableGrant
from enterprise_assistant.business_pool import BusinessPools
from enterprise_assistant.catalog import CatalogService
from enterprise_assistant.contracts import Intent, Question
from enterprise_assistant.database import application_engine
from enterprise_assistant.identity import User
from enterprise_assistant.llm_gateway import RequestBudget
from enterprise_assistant.prompts import load_prompts
from enterprise_assistant.provision import provision
from enterprise_assistant.security import resolve_context
from enterprise_assistant.settings import Settings
from enterprise_assistant.sql_workflow import SQLWorkflow, QueryPlan, QueryReview


@pytest.fixture
def live(monkeypatch):
    writer_url = os.getenv("CI_BUSINESS_WRITER_URL")
    reader_url = os.getenv("CI_BUSINESS_READER_URL")
    app_url = os.getenv("CI_APPLICATION_DATABASE_URL")
    if not all((writer_url, reader_url, app_url)):
        pytest.skip("Disposable business services not configured")
    writer = create_engine(writer_url, hide_parameters=True)
    assert writer.url.database == "business_ci"
    application = application_engine(Settings(application_database_url=app_url))
    assert application.url.database == "assistant_ci"
    pools = BusinessPools()
    suffix = uuid4().hex[:10]
    parent, child = "fixture_parent_" + suffix, "fixture_child_" + suffix
    monkeypatch.setenv("BUSINESS_DB_CI_" + suffix.upper() + "_URL", reader_url)
    try:
        with writer.begin() as conn:
            conn.execute(text(f"CREATE TABLE {parent} (id INT PRIMARY KEY, owner VARCHAR(36) NOT NULL, status VARCHAR(20), amount DECIMAL(12,2), hidden VARCHAR(30), occurred DATE)"))
            conn.execute(text(f"CREATE TABLE {child} (id INT PRIMARY KEY, parent_id INT NOT NULL, owner VARCHAR(36) NOT NULL, FOREIGN KEY(parent_id) REFERENCES {parent}(id))"))
        with Session(application) as db:
            tenant_id, user_id = provision(db, "ci-"+suffix, "Fixture", suffix+"@test.invalid",
                "fixture-password-12345", "BUSINESS_DB_CI_"+suffix.upper()+"_URL",
                os.getenv("CI_BUSINESS_DIALECT","mysql"), ["chat:use","database:read"])
            ctx = resolve_context(db,user_id)
            role_id = db.get(User,user_id).role_id
            policy = {"mode":"restricted","conditions":[{"column":"owner","source":"user_id"}]}
            for table, cols in ((parent,["id","status","amount","occurred"]),(child,["id","parent_id"])):
                db.add(TableGrant(tenant_id=tenant_id,database_id=ctx.database_id,role_id=role_id,
                    table_name=table,columns=cols,row_policy=policy))
            db.commit()
            owner = str(user_id)
            with writer.begin() as conn:
                conn.execute(text(f"INSERT INTO {parent} VALUES (:id,:owner,:status,:amount,:hidden,:occurred)"),[
                    dict(id=1,owner=owner,status="active",amount="10.25",hidden="secret",occurred="2025-01-01"),
                    dict(id=2,owner=owner,status="inactive",amount="20.75",hidden="secret",occurred="2025-02-01"),
                    dict(id=3,owner=str(uuid4()),status="active",amount="999.00",hidden="other",occurred="2025-01-01")])
                conn.execute(text(f"INSERT INTO {child} VALUES (:id,:parent,:owner)"),[
                    dict(id=1,parent=1,owner=owner),dict(id=2,parent=1,owner=str(uuid4()))])
            yield db,ctx,pools,parent,child
    finally:
        pools.close()
        with writer.begin() as conn:
            conn.execute(text(f"DROP TABLE IF EXISTS {child}"))
            conn.execute(text(f"DROP TABLE IF EXISTS {parent}"))
        writer.dispose()
        application.dispose()


class FixtureGateway:
    def __init__(self, sql):
        self.sql=sql
    def structured(self, **kwargs):
        if kwargs["schema"] is QueryPlan:
            return QueryPlan(sql=self.sql,heading="Results",empty_message="No records",partial_message="Partial results")
        assert kwargs["schema"] is QueryReview
        return QueryReview(approved=True,reason="Reviewed synthetic fixture")


def test_business_workflow_real_engine(live):
    db,ctx,pools,parent,child=live
    catalog=CatalogService(pools)
    found=catalog.get(db,ctx)
    assert {t.name for t in found.tables} == {parent,child}
    assert "hidden" not in {c.name for t in found.tables for c in t.columns}
    assert any(r.target_table==parent for t in found.tables for r in t.foreign_keys)
    gateway=FixtureGateway("")
    workflow=SQLWorkflow(pools,catalog,gateway,load_prompts(),max_repairs=0,max_rows=10)
    def run(sql):
        gateway.sql=sql
        q=Question(request_id=uuid4(),conversation_id=uuid4(),text="Reviewed fixture query")
        i=Intent(kind="database",language="en",resolved_question=q.text,context_action="new")
        return workflow.run(db,RequestBudget(6,30,50000,2000,24000),q,i,ctx)
    assert run(f"SELECT COUNT(*) AS total FROM {parent}").data_rows == ((2,),)
    assert run(f"SELECT COUNT(*) AS total FROM {parent} WHERE status='active'").data_rows == ((1,),)
    result=run(f"SELECT SUM(amount) AS total FROM {parent}")
    assert result.status=="ok" and result.data_rows == (("31.00",),)
    assert run(f"SELECT COUNT(*) AS total FROM {parent} p JOIN {child} c ON p.id=c.parent_id").data_rows == ((1,),)
    assert run(f"WITH x AS (SELECT id FROM {parent}) SELECT COUNT(*) AS total FROM x").data_rows == ((2,),)
    assert run(f"SELECT id, ROW_NUMBER() OVER (ORDER BY amount DESC) AS rn FROM {parent} ORDER BY id").data_rows == ((1,2),(2,1))
    assert run(f"SELECT id FROM {parent} WHERE id IN (SELECT parent_id FROM {child})").data_rows == ((1,),)
    for column in ("hidden", "owner", "nonexistent"):
        denied = run(f"SELECT {column} FROM {parent}")
        assert denied.status == "unavailable"
        assert denied.error_code == "unknown_or_ambiguous_column"
        assert not denied.data_rows and not denied.answer
    denied = run(f"SELECT p.hidden FROM {parent} p")
    assert denied.status == "access_denied" and not denied.data_rows and not denied.answer
    assert run(f"SELECT id FROM {parent} WHERE id=999").data_rows == ()
    assert run(f"DELETE FROM {parent}").status == "unavailable"
    with pools.connect(db,ctx) as conn:
        with pytest.raises(SQLAlchemyError):
            conn.execute(text(f"DELETE FROM {parent} WHERE id=1"))
