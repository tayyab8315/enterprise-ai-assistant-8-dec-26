"""Trusted operator import of reviewed policies; no public admin API yet."""
import argparse
from pathlib import Path
from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .business_models import ApprovedDefinition, TableGrant
from .business_policy import Definition, Grant
from .contracts import StrictModel
from .database import application_engine
from .identity import Role, TenantResources
from .settings import Settings


class PolicyBundle(StrictModel):
    tenant_id: UUID
    database_id: UUID
    role_id: UUID
    grants: tuple[Grant, ...]
    definitions: tuple[Definition, ...] = Field(default=())

    @model_validator(mode="after")
    def unique_entries(self):
        if len({g.table_name for g in self.grants}) != len(self.grants):
            raise ValueError("Duplicate table grant")
        if len({(d.table_name, d.name) for d in self.definitions}) != len(self.definitions):
            raise ValueError("Duplicate definition")
        return self


def apply_bundle(db: Session, bundle: PolicyBundle, *, replace_definitions=False):
    resources = db.get(TenantResources, bundle.tenant_id)
    role = db.scalar(select(Role).where(Role.id == bundle.role_id, Role.tenant_id == bundle.tenant_id))
    if resources is None or resources.database_id != bundle.database_id or role is None:
        raise ValueError("Tenant, role and database must match")
    if bundle.definitions and not replace_definitions:
        raise ValueError("Explicit definition replacement flag required")
    scope = (TableGrant.tenant_id == bundle.tenant_id,
             TableGrant.database_id == bundle.database_id, TableGrant.role_id == bundle.role_id)
    db.execute(delete(TableGrant).where(*scope))
    for grant in bundle.grants:
        db.add(TableGrant(tenant_id=bundle.tenant_id, database_id=bundle.database_id,
                          role_id=bundle.role_id, table_name=grant.table_name,
                          columns=list(grant.columns), row_policy=grant.row_policy.model_dump(mode="json")))
    if replace_definitions:
        db.execute(delete(ApprovedDefinition).where(ApprovedDefinition.tenant_id == bundle.tenant_id,
                                                   ApprovedDefinition.database_id == bundle.database_id))
        for definition in bundle.definitions:
            db.add(ApprovedDefinition(tenant_id=bundle.tenant_id, database_id=bundle.database_id,
                                      table_name=definition.table_name, name=definition.name,
                                      description=definition.description,
                                      required_columns=list(definition.required_columns), version=definition.version))
    db.commit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--replace-definitions", action="store_true")
    args = parser.parse_args()
    bundle = PolicyBundle.model_validate_json(args.bundle.read_text(encoding="utf-8"))
    engine = application_engine(Settings())
    if engine is None:
        parser.error("Application database not configured")
    try:
        with Session(engine) as db:
            apply_bundle(db, bundle, replace_definitions=args.replace_definitions)
    finally:
        engine.dispose()
    print("Reviewed policy bundle applied")


if __name__ == "__main__":
    main()
