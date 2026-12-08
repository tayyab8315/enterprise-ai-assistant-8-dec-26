from collections.abc import Iterator
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy.orm import Session

from .contracts import TenantContext
from .security import AuthenticationFailed, AuthorizationFailed, TokenService

router = APIRouter(prefix="/auth", tags=["authentication"])
bearer = HTTPBearer(auto_error=False)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=254)
    password: SecretStr = Field(min_length=1, max_length=1024)


class IdentityResponse(BaseModel):
    user_id: UUID
    tenant_id: UUID
    permissions: tuple[str, ...]


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    identity: IdentityResponse


def identity(context: TenantContext) -> IdentityResponse:
    return IdentityResponse(user_id=context.user_id, tenant_id=context.tenant_id,
                            permissions=context.permissions)


def get_db(request: Request) -> Iterator[Session]:
    factory = request.app.state.session_factory
    if factory is None:
        raise HTTPException(503, "Authentication service unavailable")
    with factory() as db:
        yield db


def get_tokens(request: Request) -> TokenService:
    service = request.app.state.token_service
    if service is None:
        raise HTTPException(503, "Authentication service unavailable")
    return service


def unauthorized():
    return HTTPException(401, "Invalid credentials or session",
                         headers={"WWW-Authenticate": "Bearer"})


def get_token(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> str:
    if credentials is None or len(credentials.credentials) > 8192:
        raise unauthorized()
    return credentials.credentials


def current_context(request: Request, token: str = Depends(get_token), db: Session = Depends(get_db),
                    service: TokenService = Depends(get_tokens)) -> TenantContext:
    try:
        ctx = service.authenticate(db, token)[0]
        limiter = request.app.state.rate_limiter
        if limiter is not None:
            limiter.check("user", str(ctx.user_id), request.app.state.rate_settings.user_requests_per_minute)
        return ctx
    except AuthenticationFailed:
        raise unauthorized() from None
    except AuthorizationFailed:
        raise HTTPException(403, "Access denied") from None


@router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest, response: Response, request: Request, db: Session = Depends(get_db),
          service: TokenService = Depends(get_tokens)):
    limiter = request.app.state.rate_limiter
    if limiter is not None:
        limiter.check("login", request.client.host if request.client else "unknown", request.app.state.rate_settings.login_requests_per_minute)
    try:
        token, context = service.login(db, body.username, body.password.get_secret_value())
    except (AuthenticationFailed, AuthorizationFailed):
        raise unauthorized() from None
    response.headers["Cache-Control"] = "no-store"
    return LoginResponse(access_token=token, expires_in=service.ttl_minutes * 60,
                         identity=identity(context))


@router.get("/me", response_model=IdentityResponse)
def me(response: Response, context: TenantContext = Depends(current_context)):
    response.headers["Cache-Control"] = "no-store"
    return identity(context)


@router.post("/logout", status_code=204)
def logout(token: str = Depends(get_token), db: Session = Depends(get_db),
           service: TokenService = Depends(get_tokens)):
    try:
        service.logout(db, token)
    except (AuthenticationFailed, AuthorizationFailed):
        raise unauthorized() from None
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
