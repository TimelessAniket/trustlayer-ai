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
