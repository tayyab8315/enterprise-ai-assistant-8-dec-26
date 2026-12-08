"""Opt-in tenant administration. Platform provisioning remains operator-only."""
from uuid import UUID
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, SecretStr
from sqlalchemy import select, delete, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .telemetry import admin_event, recent_events, summarize
from .auth_api import current_context, get_db
from .contracts import StrictModel, TenantContext
from .identity import Tenant, TenantResources, User, Role, LoginSession, utcnow
from .business_models import TableGrant, ApprovedDefinition
from .business_policy import Grant, Definition
from .document_models import Document, DocumentGrant
from .security import resolve_context, hash_password, normalize_username, AuthenticationFailed, AuthorizationFailed

router = APIRouter(prefix="/admin", tags=["administration"])
DELEGABLE = {"chat:use", "database:read", "documents:read", "metadata:read"}


def admin_context(db: Session = Depends(get_db), ctx: TenantContext = Depends(current_context)):
    if "admin:manage" not in ctx.permissions:
        raise HTTPException(403, "Access denied")
    return ctx


def lock_tenant(db, ctx):
    tenant = db.scalar(select(Tenant).where(Tenant.id == ctx.tenant_id).with_for_update())
    try:
        if tenant is None or resolve_context(db, ctx.user_id) != ctx or "admin:manage" not in ctx.permissions:
            raise AuthorizationFailed()
    except (AuthenticationFailed, AuthorizationFailed):
        raise HTTPException(403, "Access denied") from None
    return tenant


def scoped(db, model, ctx, id):
    row = db.scalar(select(model).where(model.id == id, model.tenant_id == ctx.tenant_id))
    if row is None:
        raise HTTPException(404, "Resource not found")
    return row


def ordinary_role(db, ctx, id):
    role = scoped(db, Role, ctx, id)
    if not set(role.permissions).issubset(DELEGABLE):
        raise HTTPException(403, "Privileged roles require operator management")
    return role


def commit(db):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Conflicting resource") from None


class CompanyName(StrictModel):
    name: str = Field(min_length=1, max_length=200)


class RoleInput(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    permissions: tuple[Literal["chat:use", "database:read", "documents:read", "metadata:read"], ...] = Field(max_length=4)


class UserInput(StrictModel):
    username: str = Field(min_length=1, max_length=254)
    password: SecretStr = Field(min_length=12, max_length=1024)
    role_id: UUID


class UserChange(StrictModel):
    role_id: UUID
    active: bool


class GrantsInput(StrictModel):
    grants: tuple[Grant, ...] = Field(max_length=500)


class DefinitionInput(StrictModel):
    definitions: tuple[Definition, ...] = Field(max_length=500)


class DocumentRoles(StrictModel):
    role_ids: tuple[UUID, ...] = Field(max_length=500)


@router.get("/overview")
def overview(db: Session = Depends(get_db), ctx: TenantContext = Depends(admin_context)):
    tenant = lock_tenant(db, ctx)
    resources = db.get(TenantResources, ctx.tenant_id)
    roles = db.scalars(select(Role).where(Role.tenant_id == ctx.tenant_id).order_by(Role.name).limit(501)).all()
    users = db.scalars(select(User).where(User.tenant_id == ctx.tenant_id).order_by(User.username).limit(501)).all()
    docs = db.scalars(select(Document).where(Document.tenant_id == ctx.tenant_id,
        Document.index_id == ctx.document_index_id).order_by(Document.title).limit(501)).all()
    return {"company": {"id": tenant.id, "name": tenant.name, "slug": tenant.slug},
        "database": {"id": resources.database_id, "dialect": resources.dialect},
        "roles": [{"id": r.id, "name": r.name, "permissions": r.permissions} for r in roles[:500]],
        "users": [{"id": u.id, "username": u.username, "active": u.active, "role_id": u.role_id} for u in users[:500]],
        "documents": [{"id": d.id, "title": d.title, "active": d.active} for d in docs[:500]],
        "truncated": any(len(items)>500 for items in (roles, users, docs))}


@router.post("/company")
def rename(body: CompanyName, db: Session = Depends(get_db), ctx: TenantContext = Depends(admin_context)):
    lock_tenant(db, ctx).name = body.name
    admin_event(db, ctx, "admin.rename")
    commit(db)
    return {"updated": True}


@router.post("/roles", status_code=201)
def create_role(body: RoleInput, db: Session = Depends(get_db), ctx: TenantContext = Depends(admin_context)):
    lock_tenant(db, ctx)
    row = Role(tenant_id=ctx.tenant_id, name=body.name, permissions=sorted(set(body.permissions)))
    db.add(row)
    admin_event(db, ctx, "admin.create_role")
    commit(db)
    return {"id": row.id}


@router.post("/users", status_code=201)
def create_user(body: UserInput, db: Session = Depends(get_db), ctx: TenantContext = Depends(admin_context)):
    lock_tenant(db, ctx)
    ordinary_role(db, ctx, body.role_id)
    username = normalize_username(body.username)
    if not username or len(username)>254:
        raise HTTPException(422, "Invalid username")
    row = User(tenant_id=ctx.tenant_id, username=username, role_id=body.role_id,
               password_hash=hash_password(body.password.get_secret_value()), active=True)
    db.add(row)
    admin_event(db, ctx, "admin.create_user")
    commit(db)
    return {"id": row.id}


@router.post("/users/{id}")
def change_user(id: UUID, body: UserChange, db: Session = Depends(get_db), ctx: TenantContext = Depends(admin_context)):
    lock_tenant(db, ctx)
    user = scoped(db, User, ctx, id)
    ordinary_role(db, ctx, user.role_id)
    ordinary_role(db, ctx, body.role_id)
    user.role_id, user.active = body.role_id, body.active
    db.execute(update(LoginSession).where(LoginSession.user_id == user.id,
        LoginSession.revoked_at.is_(None)).values(revoked_at=utcnow()))
    admin_event(db, ctx, "admin.change_user")
    commit(db)
    return {"updated": True}


@router.get("/roles/{id}/grants")
def grants(id: UUID, db: Session = Depends(get_db), ctx: TenantContext = Depends(admin_context)):
    lock_tenant(db, ctx)
    ordinary_role(db, ctx, id)
    rows = db.scalars(select(TableGrant).where(TableGrant.tenant_id == ctx.tenant_id,
        TableGrant.database_id == ctx.database_id, TableGrant.role_id == id).order_by(TableGrant.table_name)).all()
    return {"grants": [Grant(table_name=r.table_name, columns=r.columns, row_policy=r.row_policy) for r in rows]}


@router.post("/roles/{id}/grants")
def replace_grants(id: UUID, body: GrantsInput, request: Request, db: Session = Depends(get_db), ctx: TenantContext = Depends(admin_context)):
    lock_tenant(db, ctx)
    ordinary_role(db, ctx, id)
    if len({g.table_name for g in body.grants}) != len(body.grants):
        raise HTTPException(422, "Duplicate table grants")
    db.execute(delete(TableGrant).where(TableGrant.tenant_id == ctx.tenant_id,
        TableGrant.database_id == ctx.database_id, TableGrant.role_id == id))
    for g in body.grants:
        db.add(TableGrant(tenant_id=ctx.tenant_id, database_id=ctx.database_id, role_id=id,
            table_name=g.table_name, columns=list(g.columns), row_policy=g.row_policy.model_dump(mode="json")))
    admin_event(db, ctx, "admin.replace_grants")
    commit(db)
    request.app.state.catalog_service.invalidate(ctx.tenant_id, ctx.database_id)
    return {"updated": True}


@router.get("/definitions")
def definitions(db: Session = Depends(get_db), ctx: TenantContext = Depends(admin_context)):
    lock_tenant(db, ctx)
    rows = db.scalars(select(ApprovedDefinition).where(ApprovedDefinition.tenant_id == ctx.tenant_id,
        ApprovedDefinition.database_id == ctx.database_id).order_by(ApprovedDefinition.table_name, ApprovedDefinition.name)).all()
    return {"definitions": [Definition(table_name=r.table_name, name=r.name, description=r.description,
        required_columns=r.required_columns, version=r.version) for r in rows]}


@router.post("/definitions")
def replace_definitions(body: DefinitionInput, request: Request, db: Session = Depends(get_db), ctx: TenantContext = Depends(admin_context)):
    lock_tenant(db, ctx)
    if len({(d.table_name,d.name) for d in body.definitions}) != len(body.definitions):
        raise HTTPException(422, "Duplicate definitions")
    db.execute(delete(ApprovedDefinition).where(ApprovedDefinition.tenant_id == ctx.tenant_id,
        ApprovedDefinition.database_id == ctx.database_id))
    for d in body.definitions:
        db.add(ApprovedDefinition(tenant_id=ctx.tenant_id, database_id=ctx.database_id,
            table_name=d.table_name, name=d.name, description=d.description,
            required_columns=list(d.required_columns), version=d.version))
    admin_event(db, ctx, "admin.replace_definitions")
    commit(db)
    request.app.state.catalog_service.invalidate(ctx.tenant_id, ctx.database_id)
    return {"updated": True}


@router.post("/documents/{id}/revoke")
def revoke_document(id: UUID, db: Session = Depends(get_db), ctx: TenantContext = Depends(admin_context)):
    lock_tenant(db, ctx)
    doc = scoped(db, Document, ctx, id)
    if doc.index_id != ctx.document_index_id:
        raise HTTPException(404, "Resource not found")
    doc.active = False
    admin_event(db, ctx, "admin.revoke_document")
    commit(db)
    return {"updated": True}


@router.get("/documents/{id}/roles")
def document_roles(id: UUID, db: Session = Depends(get_db), ctx: TenantContext = Depends(admin_context)):
    lock_tenant(db, ctx)
    doc = scoped(db, Document, ctx, id)
    if doc.index_id != ctx.document_index_id:
        raise HTTPException(404, "Resource not found")
    return {"role_ids": list(db.scalars(select(DocumentGrant.role_id).where(
        DocumentGrant.tenant_id == ctx.tenant_id, DocumentGrant.document_id == id)))}


@router.post("/documents/{id}/roles")
def replace_document_roles(id: UUID, body: DocumentRoles, db: Session = Depends(get_db), ctx: TenantContext = Depends(admin_context)):
    lock_tenant(db, ctx)
    doc = scoped(db, Document, ctx, id)
    if doc.index_id != ctx.document_index_id or not doc.active:
        raise HTTPException(404, "Resource not found")
    # Preserve privileged grants; only the trusted operator can change them.
    existing = list(db.scalars(select(DocumentGrant).where(DocumentGrant.tenant_id == ctx.tenant_id,
        DocumentGrant.document_id == id)))
    for g in existing:
        ordinary_role(db, ctx, g.role_id)
    for rid in set(body.role_ids):
        ordinary_role(db, ctx, rid)
    for g in existing:
        db.delete(g)
    db.flush()
    for rid in set(body.role_ids):
        db.add(DocumentGrant(tenant_id=ctx.tenant_id, document_id=id, role_id=rid))
    admin_event(db, ctx, "admin.replace_document_roles")
    commit(db)
    return {"updated": True}


@router.get('/performance')
def performance(db: Session = Depends(get_db), ctx: TenantContext = Depends(admin_context)):
    lock_tenant(db, ctx)
    return summarize(recent_events(db, ctx))


@router.get("/catalog")
def authorized_catalog(request: Request, db: Session = Depends(get_db), ctx: TenantContext = Depends(admin_context)):
    # Administrator status never bypasses the caller's own business grants.
    from .resources import ResourceUnavailable
    from .security import require_permission
    try:
        require_permission(ctx, "database:read")
        require_permission(ctx, "metadata:read")
        result = request.app.state.catalog_service.get(db, ctx, refresh=True)
        return result.model_dump(mode="json")
    except (AuthenticationFailed, AuthorizationFailed):
        raise HTTPException(403, "Access denied") from None
    except ResourceUnavailable:
        raise HTTPException(503, "Catalog unavailable") from None
