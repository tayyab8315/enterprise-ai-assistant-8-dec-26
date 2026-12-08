"""Resolve only registered tenant resources, never a model-supplied URL."""
import os
import re
from collections.abc import Mapping

from dotenv import dotenv_values
from sqlalchemy import select
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import Session

from .contracts import TenantContext
from .identity import TenantResources
from .security import AuthorizationFailed, require_permission

SUPPORTED = {"mysql": {"mysql+pymysql"}, "mariadb": {"mariadb+pymysql", "mysql+pymysql"}}
ENV_PATTERN = re.compile(r"BUSINESS_DB_[A-Z0-9_]+_URL")


class ResourceUnavailable(Exception):
    pass


def resolve_database_url(db: Session, context: TenantContext,
                         environment: Mapping[str, str] | None = None) -> URL:
    require_permission(context, "database:read")
    row = db.scalar(select(TenantResources).where(
        TenantResources.tenant_id == context.tenant_id,
        TenantResources.database_id == context.database_id))
    if row is None:
        raise AuthorizationFailed()
    if not ENV_PATTERN.fullmatch(row.database_url_env):
        raise ResourceUnavailable("Invalid secret reference")
    if environment is None:
        # Process environment (including Codespaces secrets) wins over local .env.
        environment = {**dotenv_values('.env', interpolate=False), **os.environ}
    value = environment.get(row.database_url_env)
    if not value:
        raise ResourceUnavailable("Business connection not configured")
    try:
        url = make_url(value)
    except Exception:
        raise ResourceUnavailable("Invalid business connection configuration") from None
    if url.drivername not in SUPPORTED.get(row.dialect, set()) or not url.host or not url.database:
        raise ResourceUnavailable("Unsupported or incomplete business connection")
    return url
