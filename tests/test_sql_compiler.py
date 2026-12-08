from uuid import uuid4

import pytest
from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine

from enterprise_assistant.business_policy import Grant
from enterprise_assistant.contracts import TenantContext
from enterprise_assistant.security import AuthorizationFailed
from enterprise_assistant.sql_compiler import Compiler, QueryRejected, parse_select


@pytest.fixture
def sample():
    engine = create_engine("sqlite://")
    m = MetaData()
    rows = Table("fixture_rows", m, Column("id", Integer, primary_key=True),
                 Column("owner", String), Column("status", String), Column("amount", Integer),
                 Column("hidden", String))
    details = Table("fixture_details", m, Column("id", Integer, primary_key=True),
                    Column("row_id", Integer), Column("owner", String))
    m.create_all(engine)
    tenant = TenantContext(tenant_id=uuid4(), user_id=uuid4(), database_id=uuid4(), document_index_id=uuid4())
    owner = str(tenant.user_id)
    with engine.begin() as c:
        c.execute(rows.insert(), [{"id": 1, "owner": owner, "status": "active", "amount": 5, "hidden": "secret"},
                                  {"id": 2, "owner": owner, "status": "inactive", "amount": 7, "hidden": "secret"},
                                  {"id": 3, "owner": "other", "status": "active", "amount": 1000, "hidden": "secret"}])
        c.execute(details.insert(), [{"id": 1, "row_id": 1, "owner": owner},
                                     {"id": 2, "row_id": 1, "owner": "other"}])
    policy = {"mode": "restricted", "conditions": [{"column": "owner", "source": "user_id"}]}
    grants = {rows.name: Grant(table_name=rows.name, columns=("id", "status", "amount"), row_policy=policy),
              details.name: Grant(table_name=details.name, columns=("id", "row_id"), row_policy=policy)}
    yield engine, grants, {rows.name: rows, details.name: details}, tenant
    engine.dispose()


def compile_query(sample, sql, max_rows=200):
    engine, grants, tables, tenant = sample
    return Compiler(grants, tables, tenant, max_rows).compile(parse_select(sql))


def run(sample, sql):
    query = compile_query(sample, sql)
    with sample[0].connect() as connection:
        return connection.execute(query.statement).all()


def test_total_and_active_preserve_security(sample):
    assert run(sample, "SELECT COUNT(*) AS total FROM fixture_rows") == [(2,)]
    assert run(sample, "SELECT COUNT(*) AS total FROM fixture_rows WHERE status = 'active'") == [(1,)]
    assert run(sample, "SELECT SUM(amount) AS total FROM fixture_rows") == [(12,)]


def test_join_filters_both_sources(sample):
    assert run(sample, "SELECT COUNT(*) AS total FROM fixture_rows r JOIN fixture_details d ON r.id = d.row_id") == [(1,)]
    assert run(sample, "SELECT COUNT(*) AS total FROM fixture_rows r LEFT JOIN fixture_details d ON r.id = d.row_id") == [(2,)]


def test_group_distinct_and_order(sample):
    assert run(sample, "SELECT status, SUM(amount) AS total FROM fixture_rows GROUP BY status ORDER BY total DESC") == [
        ("inactive", 7), ("active", 5)]
    assert run(sample, "SELECT COUNT(DISTINCT status) AS total FROM fixture_rows") == [(2,)]


@pytest.mark.parametrize("sql", [
    "DELETE FROM fixture_rows",
    "SELECT id FROM fixture_rows; DELETE FROM fixture_rows",
    "SELECT id FROM fixture_rows /* comment */",
    "SELECT * FROM fixture_rows",
    "SELECT hidden FROM fixture_rows",
    "SELECT COUNT(hidden) FROM fixture_rows",
    "SELECT owner FROM fixture_rows",
    "SELECT id FROM other_database.fixture_rows",
    "SELECT id FROM unapproved_table",
    "SELECT SLEEP(1) FROM fixture_rows",
    "SELECT LOAD_FILE('/tmp/test') FROM fixture_rows",
    "SELECT id FROM fixture_rows INTO OUTFILE '/tmp/test'",
    "SELECT id FROM fixture_rows FOR UPDATE",
    "SELECT id FROM fixture_rows UNION SELECT id FROM fixture_details",
])
def test_unsafe_or_unsupported_queries_fail_closed(sample, sql):
    with pytest.raises((QueryRejected, AuthorizationFailed)):
        compile_query(sample, sql)


def test_bound_values_and_row_cap(sample):
    query = compile_query(sample, "SELECT id FROM fixture_rows WHERE status = 'active'", max_rows=1)
    compiled = query.statement.compile()
    assert "active" not in str(compiled)
    assert "active" in compiled.params.values()
    assert query.probe_limit == 2
    limited = compile_query(sample, "SELECT id FROM fixture_rows LIMIT 1", max_rows=1)
    assert limited.probe_limit == 1


def test_cte_aggregate_keeps_row_policy(sample):
    assert run(sample, "WITH x AS (SELECT id, amount FROM fixture_rows) SELECT SUM(amount) AS total FROM x") == [(12,)]


def test_derived_query_and_in_subquery(sample):
    assert run(sample, "SELECT x.id FROM (SELECT id FROM fixture_rows) AS x ORDER BY x.id") == [(1,), (2,)]
    assert run(sample, "SELECT id FROM fixture_rows WHERE id IN (SELECT row_id FROM fixture_details)") == [(1,)]


def test_uncorrelated_exists_and_scalar(sample):
    assert run(sample, "SELECT COUNT(*) AS total FROM fixture_rows WHERE EXISTS (SELECT id FROM fixture_details)") == [(2,)]
    assert run(sample, "SELECT COUNT(*) AS total FROM fixture_rows WHERE NOT EXISTS (SELECT id FROM fixture_details)") == [(0,)]
    assert run(sample, "SELECT id FROM fixture_rows WHERE amount > (SELECT AVG(amount) FROM fixture_rows)") == [(2,)]


def test_window_uses_authorized_population(sample):
    assert run(sample, "SELECT id, ROW_NUMBER() OVER (ORDER BY amount DESC) AS rn FROM fixture_rows ORDER BY id") == [(1, 2), (2, 1)]


@pytest.mark.parametrize("sql", [
    "WITH fixture_rows AS (SELECT id FROM fixture_details) SELECT id FROM fixture_rows",
    "WITH RECURSIVE x AS (SELECT id FROM x) SELECT id FROM x",
    "WITH x AS (SELECT hidden FROM fixture_rows) SELECT hidden FROM x",
    "SELECT x.id FROM (SELECT id FROM unapproved_table) AS x",
    "SELECT id FROM fixture_rows r WHERE EXISTS (SELECT id FROM fixture_details d WHERE d.row_id = r.id)",
    "SELECT id FROM fixture_rows WHERE id IN (SELECT id, row_id FROM fixture_details)",
    "SELECT id, ROW_NUMBER() OVER (ORDER BY hidden) AS rn FROM fixture_rows",
    "SELECT id, SUM(amount) OVER (ORDER BY id ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS n FROM fixture_rows",
])
def test_advanced_shapes_fail_closed(sample, sql):
    with pytest.raises((QueryRejected, AuthorizationFailed)):
        compile_query(sample, sql)


def test_cte_explicit_alias_keeps_row_policy(sample):
    assert run(sample, "WITH x AS (SELECT id, amount FROM fixture_rows) SELECT SUM(t.amount) AS total FROM x t") == [(12,)]
