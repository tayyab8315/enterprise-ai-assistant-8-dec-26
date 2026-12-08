"""Deny-by-default policy. Only structured, reviewed grants are accepted."""
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StrictBool, StrictFloat, StrictInt, StrictStr, ValidationError, model_validator
from sqlalchemy import Table, and_, select
from sqlalchemy.orm import Session

from .business_models import ApprovedDefinition, TableGrant
from .contracts import StrictModel, TenantContext
from .identity import User
from .security import AuthorizationFailed, AuthenticationFailed, require_permission, resolve_context


Scalar = StrictStr | StrictInt | StrictFloat | StrictBool
Identifier = Annotated[str, Field(min_length=1, max_length=128)]


class RowCondition(StrictModel):
    column: Identifier
    source: Literal["literal", "user_id"]
    value: Scalar | None = None

    @model_validator(mode="after")
    def valid_source(self):
        if (self.source == "literal") != (self.value is not None):
            raise ValueError("Literal requires a value; user_id must not include a value")
        return self


class RowPolicy(StrictModel):
    mode: Literal["all", "restricted"]
    conditions: tuple[RowCondition, ...] = ()

    @model_validator(mode="after")
    def valid_mode(self):
        if (self.mode == "restricted") != bool(self.conditions):
            raise ValueError("Restricted mode requires conditions; all mode forbids them")
        return self


class Grant(StrictModel):
    table_name: Identifier
    columns: tuple[Identifier, ...] = Field(min_length=1)
    row_policy: RowPolicy

    @model_validator(mode="after")
    def explicit_columns(self):
        if "*" in self.columns or len(set(self.columns)) != len(self.columns):
            raise ValueError("Use distinct explicit columns")
        return self


class Definition(StrictModel):
    table_name: Identifier
    name: Identifier
    description: str = Field(min_length=1, max_length=12000)
    required_columns: tuple[Identifier, ...] = Field(min_length=1)
    version: str = Field(min_length=1, max_length=64)


def live_role(db: Session, context: TenantContext) -> UUID:
    try:
        current = resolve_context(db, context.user_id)
    except AuthenticationFailed:
        raise AuthorizationFailed() from None
    if current != context:
        raise AuthorizationFailed()
    require_permission(current, "database:read")
    user = db.get(User, current.user_id, populate_existing=True)
    if user is None or user.tenant_id != current.tenant_id:
        raise AuthorizationFailed()
    return user.role_id


def load_grants(db: Session, context: TenantContext) -> dict[str, Grant]:
    role_id = live_role(db, context)
    rows = db.scalars(select(TableGrant).where(
        TableGrant.tenant_id == context.tenant_id,
        TableGrant.database_id == context.database_id,
        TableGrant.role_id == role_id).execution_options(populate_existing=True))
    try:
        return {row.table_name: Grant(table_name=row.table_name, columns=row.columns,
                    row_policy=row.row_policy) for row in rows}
    except ValidationError:
        raise AuthorizationFailed() from None


def load_definitions(db: Session, context: TenantContext,
                     grants: dict[str, Grant]) -> tuple[Definition, ...]:
    # Revalidate policy rather than trusting the caller's grant collection.
    if grants != load_grants(db, context):
        raise AuthorizationFailed()
    rows = db.scalars(select(ApprovedDefinition).where(
        ApprovedDefinition.tenant_id == context.tenant_id,
        ApprovedDefinition.database_id == context.database_id).execution_options(populate_existing=True))
    definitions = []
    for row in rows:
        grant = grants.get(row.table_name)
        if grant is None:
            continue
        try:
            definition = Definition(table_name=row.table_name, name=row.name,
                description=row.description, required_columns=row.required_columns, version=row.version)
        except ValidationError:
            raise AuthorizationFailed() from None
        if set(definition.required_columns).issubset(grant.columns):
            definitions.append(definition)
    return tuple(sorted(definitions, key=lambda d: (d.table_name, d.name)))


def authorized_source(table: Table, grant: Grant, context: TenantContext):
    """Build a restricted derived SELECT for a trusted query compiler.
    This is NOT a raw-SQL validator. Only call with live grants and a table
    reflected from the registered tenant's default database.
    """
    if table.name != grant.table_name or table.schema is not None:
        raise AuthorizationFailed()
    names = set(table.c.keys())
    if not set(grant.columns).issubset(names):
        raise AuthorizationFailed()
    predicates = []
    for condition in grant.row_policy.conditions:
        if condition.column not in names:
            raise AuthorizationFailed()
        column = table.c[condition.column]
        value = str(context.user_id) if condition.source == "user_id" else condition.value
        # Avoid MySQL implicit coercion silently broadening a row predicate.
        try:
            expected = column.type.python_type
        except NotImplementedError:
            raise AuthorizationFailed() from None
        if type(value) is not expected:
            raise AuthorizationFailed()
        predicates.append(column == value)
    stmt = select(*(table.c[name] for name in grant.columns))
    if predicates:
        stmt = stmt.where(and_(*predicates))
    return stmt.subquery()
