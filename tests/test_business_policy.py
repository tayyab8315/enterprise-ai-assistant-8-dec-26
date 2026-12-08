from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import Column, ForeignKey, Integer, MetaData, String, Table, create_engine, select

from enterprise_assistant.business_policy import Grant, RowPolicy, authorized_source
from enterprise_assistant.catalog import discover
from enterprise_assistant.contracts import TenantContext
from enterprise_assistant.security import AuthorizationFailed


def fixture():
    engine = create_engine("sqlite://")
    metadata = MetaData()
    parent = Table("fixture_parent", metadata, Column("id", Integer, primary_key=True))
    table = Table("fixture_records", metadata, Column("id", Integer, primary_key=True),
                  Column("owner", String), Column("private", String),
                  Column("parent_id", Integer, ForeignKey("fixture_parent.id")))
    metadata.create_all(engine)
    ctx = TenantContext(tenant_id=uuid4(), user_id=uuid4(), database_id=uuid4(), document_index_id=uuid4())
    with engine.begin() as c:
        c.execute(table.insert(), [{"id": 1, "owner": str(ctx.user_id), "private": "secret"},
                                   {"id": 2, "owner": "other", "private": "secret"}])
    return engine, table, ctx


def test_row_and_column_restriction():
    engine, table, ctx = fixture()
    grant = Grant(table_name=table.name, columns=("id",),
                  row_policy={"mode": "restricted", "conditions": [{"column": "owner", "source": "user_id"}]})
    source = authorized_source(table, grant, ctx)
    assert tuple(source.c.keys()) == ("id",)
    with engine.connect() as c:
        assert c.execute(select(source)).all() == [(1,)]
    engine.dispose()


def test_bad_grant_and_type_mismatch():
    engine, table, ctx = fixture()
    with pytest.raises(ValidationError):
        RowPolicy(mode="restricted")
    with pytest.raises(ValidationError):
        Grant(table_name=table.name, columns=("*",), row_policy={"mode": "all"})
    bad = Grant(table_name=table.name, columns=("id",),
                row_policy={"mode": "restricted", "conditions": [{"column": "id", "source": "literal", "value": "1"}]})
    with pytest.raises(AuthorizationFailed):
        authorized_source(table, bad, ctx)
    engine.dispose()


def test_catalog_hides_ungranted_tables_columns_relationships():
    engine, table, _ = fixture()
    grant = Grant(table_name=table.name, columns=("id", "parent_id"), row_policy={"mode": "all"})
    with engine.connect() as c:
        catalog = discover(c, {table.name: grant})
    assert [t.name for t in catalog.tables] == [table.name]
    assert [c.name for c in catalog.tables[0].columns] == ["id", "parent_id"]
    assert catalog.tables[0].primary_key == ("id",)
    assert catalog.tables[0].foreign_keys == ()
    engine.dispose()


def test_catalog_does_not_silently_broaden_stale_policy():
    engine, table, _ = fixture()
    grant = Grant(table_name=table.name, columns=("missing_column",), row_policy={"mode": "all"})
    with engine.connect() as c:
        catalog = discover(c, {table.name: grant})
    assert catalog.tables == ()
    assert catalog.unavailable_tables == (table.name,)
    engine.dispose()


def test_catalog_cache_isolated_by_user_and_policy(monkeypatch):
    from contextlib import contextmanager
    from sqlalchemy.engine import make_url
    from enterprise_assistant import catalog as module

    engine, table, ctx = fixture()
    other = ctx.model_copy(update={"user_id": uuid4()})
    policy = {table.name: Grant(table_name=table.name, columns=("id",), row_policy={"mode": "all"})}
    monkeypatch.setattr(module, "load_grants", lambda db, context: policy.copy())
    monkeypatch.setattr(module, "load_definitions", lambda db, context, grants: ())
    monkeypatch.setattr(module, "resolve_database_url", lambda db, context: make_url("mysql+pymysql://readonly:fake@host/db"))

    class Pools:
        calls = 0
        @contextmanager
        def connect(self, db, context):
            self.calls += 1
            with engine.connect() as connection:
                yield connection

    pools = Pools()
    service = module.CatalogService(pools)
    assert service.get(None, ctx).tables
    assert service.get(None, ctx).tables
    assert pools.calls == 1
    assert service.get(None, other).tables
    assert pools.calls == 2
    assert service.get(None, ctx, refresh=True).tables
    assert pools.calls == 3
    policy.clear()
    assert service.get(None, ctx).tables == ()
    assert pools.calls == 3
    engine.dispose()
