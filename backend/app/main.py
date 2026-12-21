import json

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.exceptions import AppError

ALLOWED_CORS_METHODS: list[str] = ["GET", "POST", "PATCH", "DELETE", "OPTIONS"]
ALLOWED_CORS_HEADERS: list[str] = [
    "Content-Type",
    "Authorization",
    "X-API-Key",
    "X-CSRF-Token",
    "X-Client-Type",
]


class _PayloadTooLargeError(Exception):
    """Internal signal raised when a streamed HTTP request exceeds size limit."""


class RequestSizeLimitMiddleware:
    """ASGI middleware enforcing a hard upper bound on HTTP request body size."""

    def __init__(self, app: ASGIApp, *, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def _send_413(self, send: Send) -> None:
        body = json.dumps(
            {
                "detail": "Request body exceeds maximum allowed size.",
                "code": "payload_too_large",
            }
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                    (b"x-content-type-options", b"nosniff"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        for name, value in scope.get("headers", []):
            if name.lower() == b"content-length":
                try:
                    if int(value.decode("ascii")) > self.max_bytes:
                        await self._send_413(send)
                        return
                except ValueError:
                    pass

        received_bytes = 0
        response_started = False

        async def bounded_receive() -> Message:
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                body_chunk = message.get("body", b"")
                received_bytes += len(body_chunk)
                if received_bytes > self.max_bytes:
                    raise _PayloadTooLargeError()
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, bounded_receive, tracking_send)
        except _PayloadTooLargeError:
            if not response_started:
                await self._send_413(send)


class SecurityHeadersMiddleware:
    """ASGI middleware attaching baseline security headers to HTTP responses."""

    def __init__(self, app: ASGIApp, *, api_prefix: str) -> None:
        self.app = app
        self.api_prefix = api_prefix

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers: list[tuple[bytes, bytes]] = list(message.get("headers", []))
                existing_names = {k.lower() for k, _ in headers}
                defaults: list[tuple[bytes, bytes]] = [
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"no-referrer"),
                ]
                if path.startswith(self.api_prefix):
                    defaults.append((b"cache-control", b"no-store"))
                for key, val in defaults:
                    if key not in existing_names:
                        headers.append((key, val))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


def register_exception_handlers(application: FastAPI) -> None:
    """Register centralized handlers for domain and database exceptions."""

    @application.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail, "code": exc.code},
        )

    @application.exception_handler(IntegrityError)
    async def handle_integrity_error(_request: Request, _exc: IntegrityError) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={
                "detail": "Request conflicts with database integrity constraints.",
                "code": "integrity_error",
            },
        )

    @application.exception_handler(SQLAlchemyError)
    async def handle_sqlalchemy_error(_request: Request, _exc: SQLAlchemyError) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content={
                "detail": "A database error occurred.",
                "code": "database_error",
            },
        )


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = get_settings()

    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Agent Evaluation, Observability & Governance Platform API",
    )

    if settings.cors_origins:
        # Never combine wildcard origins with allow_credentials=True.
        allow_creds = "*" not in settings.cors_origins
        application.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=allow_creds,
            allow_methods=ALLOWED_CORS_METHODS,
            allow_headers=ALLOWED_CORS_HEADERS,
        )

    application.add_middleware(
        RequestSizeLimitMiddleware,
        max_bytes=settings.max_request_body_bytes,
    )
    application.add_middleware(
        SecurityHeadersMiddleware,
        api_prefix=settings.api_v1_prefix,
    )

    register_exception_handlers(application)
    application.include_router(api_router, prefix=settings.api_v1_prefix)
    return application


app = create_app()
