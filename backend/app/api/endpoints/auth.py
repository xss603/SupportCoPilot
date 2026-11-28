from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPBearer

from app.api.deps import require_reviewer
from app.core.auth import (
    AuthPrincipal,
    authenticate_user,
    cookie_secure_flag,
    create_access_token,
)
from app.core.config import settings
from app.schemas.auth import AuthUser, LoginRequest, LoginResponse

router = APIRouter(prefix="/auth", tags=["Auth & RBAC"])
# Kept for OpenAPI: the HTTPBearer security scheme documents the Bearer transport.
bearer_scheme = HTTPBearer(auto_error=False)


@router.post("/login", response_model=LoginResponse)
async def login(payload: LoginRequest, request: Request, response: Response):
    """Authenticate a reviewer/admin user and issue a signed JWT + HttpOnly cookie."""
    user = authenticate_user(payload.username, payload.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token, expires_in = create_access_token(user)

    response.set_cookie(
        key=settings.AUTH_SESSION_COOKIE,
        value=access_token,
        max_age=expires_in,
        httponly=True,
        samesite="lax",
        secure=cookie_secure_flag(request),
        path=settings.AUTH_COOKIE_PATH or "/api/v1",
    )

    return LoginResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=expires_in,
        user=AuthUser(**user.as_public_dict()),
    )


@router.get("/me", response_model=AuthUser)
async def get_current_user_profile(
    user: AuthPrincipal = Depends(require_reviewer),
):
    """Return the authenticated user profile and RBAC role."""
    return AuthUser(**user.as_public_dict())
