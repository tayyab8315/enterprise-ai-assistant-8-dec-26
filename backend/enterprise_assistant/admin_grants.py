"""Trusted operator: prepare a full-table, explicit-column admin policy for review."""
import argparse
import os
import re
from pathlib import Path

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from .business_policy import Grant, RowPolicy
from .business_pool import BusinessPools
from .database import application_engine
from .identity import User
from .policy_admin import PolicyBundle
from .security import normalize_username, require_permission, resolve_context
from .settings import Settings


def sensitive(name):
    # Conservative name heuristic, not a substitute for reviewing actual data classification.
    normalized = re.sub(r"[^a-z0-9]", "", name.casefold())
    return any(term in normalized for term in (
        "password", "passwd", "pwd", "secret", "token", "apikey", "privatekey",
        "credential", "passport", "cnic", "nationalid", "ssn", "biometric",
        "fingerprint", "bankaccount", "accountnumber", "routingnumber", "salt",
        "pin", "otp", "creditcard", "cardnumber", "cvv", "hash",
    ))


def build_grants(inspector):
    grants, excluded, empty = [], {}, []
    for table in sorted(inspector.get_table_names()):
        names = [column["name"] for column in inspector.get_columns(table)]
        hidden = [name for name in names if sensitive(name)]
        visible = [name for name in names if name not in hidden]
        if hidden:
            excluded[table] = hidden
        if visible:
            grants.append(Grant(table_name=table, columns=tuple(visible),
                                row_policy=RowPolicy(mode="all")))
        else:
            empty.append(table)
    return grants, excluded, empty


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    engine = application_engine(Settings())
    if engine is None:
        parser.error("Application database not configured")
    pools = BusinessPools()
    try:
        with Session(engine) as db:
            user = db.scalar(select(User).where(User.username == normalize_username(args.username)))
            if user is None:
                parser.error("User not found")
            context = resolve_context(db, user.id)
            require_permission(context, "admin:manage")
            require_permission(context, "database:read")
            with pools.connect(db, context) as connection:
                grants, excluded, empty = build_grants(inspect(connection))
            bundle = PolicyBundle(tenant_id=context.tenant_id, database_id=context.database_id,
                                  role_id=user.role_id, grants=tuple(grants))
            args.output.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(bundle.model_dump_json(indent=2) + "\n")
            print(f"Discovered {len(grants)+len(empty)} tables; proposed {len(grants)} table grants.")
            for table, columns in excluded.items():
                print(f"Excluded {table}: {', '.join(columns)}")
            for table in empty:
                print(f"No eligible columns: {table}")
            print("Review ALL proposed columns before applying. No grants changed yet.")
    finally:
        pools.close()
        engine.dispose()


if __name__ == "__main__":
    main()
