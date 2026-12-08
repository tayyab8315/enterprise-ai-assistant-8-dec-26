"""Server-side authentication, live authorization, and revocable JWT sessions."""
from datetime import timedelta
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from .contracts import TenantContext
from .identity import LoginSession, Role, Tenant, TenantResources, User, utcnow

ISSUER = "enterprise-assistant"
AUDIENCE = "enterprise-assistant-api"
PASSWORDS = PasswordHasher()
# Same expensive verification path for missing accounts.
DUMMY_HASH = PASSWORDS.hash("not-a-real-account-password")


class AuthenticationFailed(Exception):
    pass


class AuthorizationFailed(Exception):
    pass


def normalize_username(username: str) -> str:
    return username.strip().casefold()


def hash_password(password: str) -> str:
    if not 12 <= len(password) <= 1024:
        raise ValueError("Password must contain 12–1024 characters")
    return PASSWORDS.hash(password)


def password_matches(encoded: str, password: str) -> bool:
    try:
        return PASSWORDS.verify(encoded, password)
    except (VerificationError, InvalidHashError):
        return False


def resolve_context(db: Session, user_id: UUID) -> TenantContext:
    statement = (
        select(User, Tenant, Role, TenantResources)
        .select_from(User)
        .join(Tenant, Tenant.id == User.tenant_id)
        .join(Role, (Role.id == User.role_id) & (Role.tenant_id == User.tenant_id))
        .join(TenantResources, TenantResources.tenant_id == User.tenant_id)
        .where(User.id == user_id, User.active.is_(True), Tenant.active.is_(True))
        .execution_options(populate_existing=True)
    )
    row = db.execute(statement).one_or_none()
    if row is None:
        raise AuthenticationFailed()
    user, tenant, role, resources = row
    if not isinstance(role.permissions, list) or not all(isinstance(p, str) and p for p in role.permissions):
        raise AuthorizationFailed()
    return TenantContext(tenant_id=tenant.id, user_id=user.id,
                         database_id=resources.database_id,
                         document_index_id=resources.document_index_id,
                         permissions=tuple(sorted(set(role.permissions))))


def require_permission(context: TenantContext, permission: str) -> None:
    if permission not in context.permissions:
        raise AuthorizationFailed()


class TokenService:
    def __init__(self, secret: str, ttl_minutes: int):
        if len(secret.encode()) < 32:
            raise ValueError("JWT_SECRET must contain at least 32 bytes")
        self.secret = secret
        self.ttl_minutes = ttl_minutes

    def login(self, db: Session, username: str, password: str) -> tuple[str, TenantContext]:
        user = db.scalar(select(User).where(User.username == normalize_username(username)))
        valid = password_matches(user.password_hash if user else DUMMY_HASH, password)
        if user is None or not valid or not user.active:
            raise AuthenticationFailed()
        context = resolve_context(db, user.id)
        if PASSWORDS.check_needs_rehash(user.password_hash):
            user.password_hash = PASSWORDS.hash(password)
        now = utcnow()
        expires = now + timedelta(minutes=self.ttl_minutes)
        record = LoginSession(user_id=user.id, expires_at=expires)
        db.add(record)
        db.flush()
        token = jwt.encode({"sub": str(user.id), "tid": str(context.tenant_id),
                            "jti": str(record.id), "iat": now, "exp": expires,
                            "iss": ISSUER, "aud": AUDIENCE}, self.secret, algorithm="HS256")
        db.commit()
        return token, context

    def authenticate(self, db: Session, token: str) -> tuple[TenantContext, LoginSession]:
        try:
            claims = jwt.decode(token, self.secret, algorithms=["HS256"],
                                issuer=ISSUER, audience=AUDIENCE,
                                options={"require": ["sub", "tid", "jti", "iat", "exp", "iss", "aud"]})
            user_id, tenant_id, session_id = (UUID(claims[k]) for k in ("sub", "tid", "jti"))
        except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError):
            raise AuthenticationFailed() from None
        record = db.scalar(select(LoginSession).where(
            LoginSession.id == session_id, LoginSession.user_id == user_id,
            LoginSession.revoked_at.is_(None), LoginSession.expires_at > utcnow()))
        if record is None:
            raise AuthenticationFailed()
        context = resolve_context(db, user_id)
        if context.tenant_id != tenant_id:
            raise AuthenticationFailed()
        return context, record

    def logout(self, db: Session, token: str) -> None:
        _, record = self.authenticate(db, token)
        record.revoked_at = utcnow()
        db.commit()
