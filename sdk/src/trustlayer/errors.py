"""Public exception hierarchy for the TrustLayer Python SDK."""


class TrustLayerError(Exception):
    """Base exception for all TrustLayer SDK errors."""


class TrustLayerValidationError(TrustLayerError):
    """Raised when SDK configuration or record values fail validation."""


class TrustLayerStateError(TrustLayerError):
    """Raised when an operation is invoked in an invalid SDK lifecycle state."""


class TrustLayerTransportError(TrustLayerError):
    """Raised when a network or HTTP transport failure occurs."""


class TrustLayerAPIError(TrustLayerError):
    """Raised when the TrustLayer API returns a non-success HTTP status code."""

    def __init__(
        self,
        detail: str,
        *,
        status_code: int,
        code: str = "api_error",
    ) -> None:
        self.status_code = status_code
        self.code = code
        self.detail = detail
        super().__init__(f"HTTP {status_code} ({code}): {detail}")


class TrustLayerConflictError(TrustLayerAPIError):
    """Raised when the TrustLayer API responds with HTTP 409 Conflict."""

    def __init__(
        self,
        detail: str = "Resource conflict.",
        *,
        code: str = "conflict",
    ) -> None:
        super().__init__(detail, status_code=409, code=code)
