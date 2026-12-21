import hashlib
import hmac
import secrets
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import (
    CurrentUser,
    Settings,
    get_db,
    get_login_rate_limiter,
    get_settings,
)
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.schemas.auth import (
    LoginRequest,
    LoginResponse,
    LogoutAllResponse,
    LogoutRequest,
    LogoutResponse,
    RefreshTokenRequest,
    RegisterRequest,
    TokenPairResponse,
    UserResponse,
)
from app.schemas.common import ErrorResponse
from app.services import auth_service
from app.services.rate_limiter import LoginRateLimiter

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE_PATH = "/api/v1/auth"
CSRF_COOKIE_PATH = "/"
CSRF_HEADER_NAME = "X-CSRF-Token"
CLIENT_TYPE_HEADER_NAME = "X-Client-Type"


def _client_ip(request: Request) -> str:
    if request.client is not None and request.client.host:
        return request.client.host
    return "unknown"


def _is_browser_client(request: Request) -> bool:
    return request.headers.get(CLIENT_TYPE_HEADER_NAME, "").strip().lower() == "browser"


def _make_session_csrf_token(*, refresh_token: str, settings: Settings) -> str:
    """Create an HMAC-signed CSRF token bound to the current refresh-token session.

    Defeats sibling-subdomain cookie injection and cross-session token reuse
    without exposing the raw refresh token to JavaScript.
    """
    secret = settings.auth_jwt_secret_key.get_secret_value()
    nonce = secrets.token_urlsafe(24)
    rt_digest = hashlib.sha256(refresh_token.encode("utf-8")).hexdigest()
    msg = f"csrf:{rt_digest}:{nonce}".encode()
    sig = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return f"{nonce}.{sig}"


def _verify_session_csrf_token(
    token: str,
    *,
    refresh_token: str,
    settings: Settings,
) -> bool:
    if not token or "." not in token or not refresh_token:
        return False
    nonce, sig = token.split(".", 1)
    if not nonce or not sig:
        return False
    secret = settings.auth_jwt_secret_key.get_secret_value()
    if not secret:
        return False
    rt_digest = hashlib.sha256(refresh_token.encode("utf-8")).hexdigest()
    msg = f"csrf:{rt_digest}:{nonce}".encode()
    expected = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)


def _set_auth_cookies(
    response: Response,
    *,
    refresh_token: str,
    settings: Settings,
) -> None:
    max_age = settings.auth_refresh_token_ttl_days * 86400
    secure = bool(settings.auth_cookie_secure)
    samesite = settings.auth_cookie_samesite
    csrf_token = _make_session_csrf_token(refresh_token=refresh_token, settings=settings)
    response.set_cookie(
        key=settings.auth_refresh_cookie_name,
        value=refresh_token,
        max_age=max_age,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=secure,
        samesite=samesite,
    )
    response.set_cookie(
        key=settings.auth_csrf_cookie_name,
        value=csrf_token,
        max_age=max_age,
        path=CSRF_COOKIE_PATH,
        httponly=False,
        secure=secure,
        samesite=samesite,
    )


def _clear_auth_cookies(response: Response, *, settings: Settings) -> None:
    secure = bool(settings.auth_cookie_secure)
    samesite = settings.auth_cookie_samesite
    response.delete_cookie(
        key=settings.auth_refresh_cookie_name,
        path=REFRESH_COOKIE_PATH,
        secure=secure,
        samesite=samesite,
    )
    response.delete_cookie(
        key=settings.auth_csrf_cookie_name,
        path=CSRF_COOKIE_PATH,
        secure=secure,
        samesite=samesite,
    )


def _validate_csrf(request: Request, *, settings: Settings) -> None:
    cookie_token = request.cookies.get(settings.auth_csrf_cookie_name, "")
    header_token = request.headers.get(CSRF_HEADER_NAME, "")
    refresh_token = request.cookies.get(settings.auth_refresh_cookie_name, "")
    if not cookie_token or not header_token or not hmac.compare_digest(cookie_token, header_token):
        raise ForbiddenError("Invalid or missing CSRF token.")
    if not _verify_session_csrf_token(
        cookie_token,
        refresh_token=refresh_token,
        settings=settings,
    ):
        raise ForbiddenError("Invalid or missing CSRF token.")


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user account",
    responses={
        403: {"model": ErrorResponse, "description": "Registration disabled"},
        409: {"model": ErrorResponse, "description": "Email already registered"},
        422: {"model": ErrorResponse, "description": "Invalid email or password policy"},
    },
)
def register(
    payload: RegisterRequest,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> UserResponse:
    """Create a user account when ``AUTH_REGISTRATION_ENABLED`` is true."""
    user = auth_service.register_user(db, payload, settings)
    return UserResponse.model_validate(user)


@router.post(
    "/login",
    response_model=LoginResponse,
    response_model_exclude_none=True,
    summary="Authenticate user credentials",
    responses={
        401: {"model": ErrorResponse, "description": "Invalid credentials"},
        429: {"model": ErrorResponse, "description": "Rate limit exceeded"},
        503: {"model": ErrorResponse, "description": "Rate limiter unavailable"},
    },
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    rate_limiter: Annotated[LoginRateLimiter, Depends(get_login_rate_limiter)],
) -> LoginResponse:
    """Validate credentials and issue access JWT + refresh token (cookie for browser clients)."""
    user, token_pair = auth_service.login_user(
        db,
        email=payload.email,
        password=payload.password,
        settings=settings,
        rate_limiter=rate_limiter,
        client_ip=_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    if _is_browser_client(request):
        _set_auth_cookies(response, refresh_token=token_pair.refresh_token, settings=settings)
        return LoginResponse(
            access_token=token_pair.access_token,
            refresh_token=None,
            expires_in=token_pair.expires_in,
            user=UserResponse.model_validate(user),
        )
    return LoginResponse(
        access_token=token_pair.access_token,
        refresh_token=token_pair.refresh_token,
        expires_in=token_pair.expires_in,
        user=UserResponse.model_validate(user),
    )


@router.post(
    "/refresh",
    response_model=TokenPairResponse,
    response_model_exclude_none=True,
    summary="Rotate a refresh token",
    responses={
        401: {"model": ErrorResponse, "description": "Invalid, expired, or reused token"},
        403: {"model": ErrorResponse, "description": "Invalid or missing CSRF token"},
    },
)
def refresh(
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    payload: Annotated[RefreshTokenRequest | None, Body()] = None,
) -> TokenPairResponse:
    """Rotate refresh token from JSON body (non-browser) or CSRF-protected HttpOnly cookie."""
    body_token = payload.refresh_token if payload is not None else None
    using_cookie = body_token is None

    if using_cookie:
        _validate_csrf(request, settings=settings)
        raw_token = request.cookies.get(settings.auth_refresh_cookie_name)
        if not raw_token:
            _clear_auth_cookies(response, settings=settings)
            raise UnauthorizedError("Invalid refresh token.")
    else:
        raw_token = body_token

    try:
        token_pair = auth_service.rotate_refresh_token(
            db,
            raw_refresh_token=raw_token,
            settings=settings,
            user_agent=request.headers.get("user-agent"),
        )
    except UnauthorizedError:
        if using_cookie:
            _clear_auth_cookies(response, settings=settings)
        raise

    if using_cookie:
        _set_auth_cookies(response, refresh_token=token_pair.refresh_token, settings=settings)
        return TokenPairResponse(
            access_token=token_pair.access_token,
            refresh_token=None,
            expires_in=token_pair.expires_in,
        )
    return TokenPairResponse(
        access_token=token_pair.access_token,
        refresh_token=token_pair.refresh_token,
        expires_in=token_pair.expires_in,
    )


@router.post(
    "/logout",
    response_model=LogoutResponse,
    summary="Revoke a single refresh token",
    responses={
        403: {"model": ErrorResponse, "description": "Invalid or missing CSRF token"},
    },
)
def logout(
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    payload: Annotated[LogoutRequest | None, Body()] = None,
) -> LogoutResponse:
    """Idempotently revoke refresh token from JSON body or CSRF-protected HttpOnly cookie."""
    body_token = payload.refresh_token if payload is not None else None
    if body_token is None:
        _validate_csrf(request, settings=settings)
        raw_token = request.cookies.get(settings.auth_refresh_cookie_name) or ""
        revoked = (
            auth_service.logout_refresh_token(db, raw_refresh_token=raw_token)
            if raw_token
            else False
        )
        _clear_auth_cookies(response, settings=settings)
        return LogoutResponse(revoked=revoked)

    revoked = auth_service.logout_refresh_token(db, raw_refresh_token=body_token)
    return LogoutResponse(revoked=revoked)


@router.post(
    "/logout-all",
    response_model=LogoutAllResponse,
    summary="Revoke all active refresh tokens for the current user",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
    },
)
def logout_all(
    request: Request,
    response: Response,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> LogoutAllResponse:
    """Revoke every active refresh token owned by the authenticated user."""
    count = auth_service.logout_all_sessions(db, user_id=current_user.id)
    if _is_browser_client(request) or settings.auth_refresh_cookie_name in request.cookies:
        _clear_auth_cookies(response, settings=settings)
    return LogoutAllResponse(revoked_count=count)


@router.get(
    "/me",
    response_model=UserResponse,
    summary="Retrieve the authenticated user profile",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
    },
)
def me(current_user: CurrentUser) -> UserResponse:
    """Return safe profile details for the authenticated user."""
    return UserResponse.model_validate(current_user)
