class AppError(Exception):
    """Base domain exception translated into a structured HTTP error response."""

    def __init__(self, detail: str, *, status_code: int, code: str) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code
        self.code = code


class NotFoundError(AppError):
    """Raised when a requested resource does not exist."""

    def __init__(self, detail: str = "Resource not found.") -> None:
        super().__init__(detail, status_code=404, code="not_found")


class ValidationAppError(AppError):
    """Raised for invalid query or domain parameters."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail, status_code=422, code="validation_error")


class ConflictError(AppError):
    """Raised when a request conflicts with existing persisted state."""

    def __init__(self, detail: str = "Resource conflict.") -> None:
        super().__init__(detail, status_code=409, code="conflict")


class UnauthorizedError(AppError):
    """Raised when authentication credentials are missing, invalid, or expired."""

    def __init__(self, detail: str = "Authentication required.") -> None:
        super().__init__(detail, status_code=401, code="unauthorized")


class ForbiddenError(AppError):
    """Raised when an authenticated principal lacks permission for an action."""

    def __init__(self, detail: str = "Access denied.") -> None:
        super().__init__(detail, status_code=403, code="forbidden")


class TooManyRequestsError(AppError):
    """Raised when a caller exceeds a configured rate limit."""

    def __init__(self, detail: str = "Too many requests. Please try again later.") -> None:
        super().__init__(detail, status_code=429, code="rate_limited")


class ServiceUnavailableError(AppError):
    """Raised when a required security dependency is temporarily unavailable."""

    def __init__(self, detail: str = "Service temporarily unavailable.") -> None:
        super().__init__(detail, status_code=503, code="service_unavailable")
