"""Trusted operator CLI; deliberately no public signup or tenant mutation endpoint."""
import argparse
import getpass
import re

from sqlalchemy.orm import Session

from .database import application_engine
from .identity import Role, Tenant, TenantResources, User
from .resources import ENV_PATTERN, SUPPORTED
from .security import hash_password, normalize_username
from .settings import Settings


def provision(db: Session, slug: str, name: str, username: str, password: str,
              secret_env: str, dialect: str, permissions: list[str]):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,98}", slug):
        raise ValueError("Invalid tenant slug")
    username = normalize_username(username)
    if not username or len(username) > 254 or not name.strip() or len(name) > 200:
        raise ValueError("Invalid username or tenant name")
    if not ENV_PATTERN.fullmatch(secret_env) or dialect not in SUPPORTED:
        raise ValueError("Invalid database registration")
    if any(p not in {"database:read", "documents:read", "chat:use", "metadata:read", "admin:manage"} for p in permissions):
        raise ValueError("Unsupported initial permission")
    encoded = hash_password(password)
    tenant = Tenant(slug=slug, name=name)
    db.add(tenant)
    db.flush()
    resources = TenantResources(tenant_id=tenant.id, database_url_env=secret_env, dialect=dialect)
    role = Role(tenant_id=tenant.id, name="initial-user", permissions=sorted(set(permissions)))
    db.add_all([resources, role])
    db.flush()
    user = User(tenant_id=tenant.id, role_id=role.id, username=username, password_hash=encoded)
    db.add(user)
    db.commit()
    return tenant.id, user.id


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--database-url-env", required=True)
    parser.add_argument("--dialect", choices=sorted(SUPPORTED), default="mysql")
    parser.add_argument("--permission", action="append", default=[])
    args = parser.parse_args()
    password = getpass.getpass("Password: ")
    if password != getpass.getpass("Confirm password: "):
        parser.error("Passwords do not match")
    engine = application_engine(Settings())
    if engine is None:
        parser.error("Application database not configured")
    try:
        with Session(engine) as db:
            tenant_id, user_id = provision(db, args.slug, args.name, args.username, password,
                                          args.database_url_env, args.dialect, args.permission)
        print(f"Created tenant {tenant_id}, user {user_id}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
