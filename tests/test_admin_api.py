from uuid import uuid4
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from enterprise_assistant import business_models, document_models
from enterprise_assistant.admin_api import admin_context, ordinary_role, scoped, RoleInput, UserInput, create_user, change_user, UserChange
from enterprise_assistant.identity import Base, Role, User
from enterprise_assistant.provision import provision
from enterprise_assistant.security import resolve_context


@pytest.fixture
def system():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        a, au = provision(db,"alpha","Alpha","alpha@test.invalid","password-12345","BUSINESS_DB_ALPHA_URL","mysql",["admin:manage"])
        b, bu = provision(db,"beta","Beta","beta@test.invalid","password-12345","BUSINESS_DB_BETA_URL","mysql",["chat:use"])
        ctx = resolve_context(db,au)
        other = resolve_context(db,bu)
        role = Role(tenant_id=a,name="ordinary",permissions=["chat:use"])
        db.add(role)
        db.commit()
        yield db,ctx,other,role.id
    engine.dispose()


def test_non_admin_denied(system):
    db,ctx,other,_ = system
    with pytest.raises(HTTPException) as e:
        admin_context(db,other)
    assert e.value.status_code == 403


def test_cross_tenant_user_hidden(system):
    db,ctx,other,_ = system
    with pytest.raises(HTTPException) as e:
        scoped(db,User,ctx,other.user_id)
    assert e.value.status_code == 404


def test_privileged_role_not_assignable(system):
    db,ctx,_,_ = system
    with pytest.raises(HTTPException):
        ordinary_role(db,ctx,db.get(User,ctx.user_id).role_id)
    with pytest.raises(ValueError):
        RoleInput(name="admin",permissions=["admin:manage"])


def test_create_and_disable_ordinary_user(system):
    db,ctx,_,rid = system
    result = create_user(UserInput(username="new@test.invalid",password="password-12345",role_id=rid),db,ctx)
    user = db.get(User,result["id"])
    assert user.tenant_id == ctx.tenant_id
    assert user.password_hash != "password-12345"
    change_user(user.id,UserChange(role_id=rid,active=False),db,ctx)
    assert not db.get(User,user.id).active


def test_cannot_disable_admin(system):
    db,ctx,_,rid = system
    with pytest.raises(HTTPException):
        change_user(ctx.user_id,UserChange(role_id=rid,active=False),db,ctx)
