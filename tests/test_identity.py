from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from enterprise_assistant.identity import Base, Role, Tenant, TenantResources, User
from enterprise_assistant.main import create_app
from enterprise_assistant.provision import provision
from enterprise_assistant.resources import resolve_database_url
from enterprise_assistant.security import AuthorizationFailed, resolve_context, require_permission
from enterprise_assistant.settings import Settings

PASSWORD = "test-only-long-password"


@pytest.fixture
def setup():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    @event.listens_for(engine, "connect")
    def fk_on(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as db:
        a, au = provision(db, "alpha", "Alpha", "alpha@example.test", PASSWORD,
                          "BUSINESS_DB_ALPHA_URL", "mysql", ["database:read"])
        b, bu = provision(db, "beta", "Beta", "beta@example.test", PASSWORD,
                          "BUSINESS_DB_BETA_URL", "mysql", [])
    app = create_app(Settings(app_env="test", jwt_secret="t" * 48), factory=factory)
    with TestClient(app) as client:
        yield client, factory, a, au, b, bu
    engine.dispose()


def login(client, username="alpha@example.test", password=PASSWORD):
    return client.post("/auth/login", json={"username": username, "password": password})


def header(response):
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def test_login_mapping_and_revocation(setup):
    client, _, a, au, b, bu = setup
    response = login(client, " ALPHA@example.test ")
    assert response.status_code == 200
    assert response.json()["identity"]["tenant_id"] == str(a)
    assert response.json()["identity"]["user_id"] == str(au)
    assert "database_id" not in response.json()["identity"]
    h = header(response)
    assert client.get("/auth/me", headers=h).json()["tenant_id"] == str(a)
    assert login(client, "beta@example.test").json()["identity"]["tenant_id"] == str(b)
    assert client.post("/auth/logout", headers=h).status_code == 204
    assert client.get("/auth/me", headers=h).status_code == 401


def test_bad_credentials_and_client_tenant_override(setup):
    client, _, _, _, b, _ = setup
    assert login(client, password="bad").status_code == 401
    assert login(client, "unknown").status_code == 401
    assert client.get("/auth/me").status_code == 401
    assert client.get("/auth/me", headers={"Authorization": "Bearer invalid"}).status_code == 401
    assert client.post("/auth/login", json={"username": "alpha@example.test",
                        "password": PASSWORD, "tenant_id": str(b)}).status_code == 422


def test_permission_and_account_changes_take_effect(setup):
    client, factory, a, au, _, _ = setup
    h = header(login(client))
    with factory.begin() as db:
        role = db.scalar(select(Role).where(Role.tenant_id == a))
        role.permissions = []
    assert client.get("/auth/me", headers=h).json()["permissions"] == []
    with factory.begin() as db:
        db.get(User, au).active = False
    assert client.get("/auth/me", headers=h).status_code == 401


def test_cross_tenant_role_rejected_by_database(setup):
    _, factory, _, au, b, _ = setup
    with factory() as db:
        other = db.scalar(select(Role).where(Role.tenant_id == b))
        db.get(User, au).role_id = other.id
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


def test_resource_scope_and_deny_by_default(setup):
    _, factory, _, au, b, bu = setup
    with factory() as db:
        alpha = resolve_context(db, au)
        beta = resolve_context(db, bu)
        env = {"BUSINESS_DB_ALPHA_URL": "mysql+pymysql://readonly:fake@alpha/db"}
        assert resolve_database_url(db, alpha, env).host == "alpha"
        with pytest.raises(AuthorizationFailed):
            resolve_database_url(db, beta, env)
        with pytest.raises(AuthorizationFailed):
            require_permission(alpha, "documents:read")
        other = db.get(TenantResources, b)
        forged = alpha.model_copy(update={"database_id": other.database_id})
        with pytest.raises(AuthorizationFailed):
            resolve_database_url(db, forged, env)


def test_missing_config_fails_closed():
    settings = Settings(app_env="test", application_database_url=None, jwt_secret=None)
    with TestClient(create_app(settings)) as client:
        assert client.get("/health/ready").status_code == 503
        assert login(client).status_code == 503


def test_invalid_payload_does_not_echo_password(setup):
    client, *_ = setup
    sensitive = "do-not-echo-this-password"
    response = client.post("/auth/login", json={"username": "alpha", "password": {"secret": sensitive}})
    assert response.status_code == 422
    assert sensitive not in response.text


def test_resource_env_precedence(setup, monkeypatch, tmp_path):
    _, factory, _, au, _, _ = setup
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BUSINESS_DB_ALPHA_URL", raising=False)
    (tmp_path / ".env").write_text("BUSINESS_DB_ALPHA_URL=mysql+pymysql://readonly:fake@local/db\n")
    with factory() as db:
        ctx = resolve_context(db, au)
        assert resolve_database_url(db, ctx).host == "local"
        monkeypatch.setenv("BUSINESS_DB_ALPHA_URL", "mysql+pymysql://readonly:fake@override/db")
        assert resolve_database_url(db, ctx).host == "override"
