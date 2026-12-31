class AnchorError(Exception):
    """Safe to display: no request payload, credentials or server message."""


class ConfigurationError(AnchorError):
    pass


class APIError(AnchorError):
    hint = "Check the endpoint and request."

    def __init__(self, status: int, code: str | None, request_id: str | None):
        self.status = status
        self.code = code
        self.request_id = request_id
        super().__init__(f"Anchor request failed (HTTP {status}). {self.hint}")


class BadRequestError(APIError):
    hint = "Check the request parameters."


class AuthenticationError(APIError):
    hint = "Check ANCHOR_API_KEY and its environment."


class PaymentRequiredError(APIError):
    hint = "Check workspace billing."


class PermissionDeniedError(APIError):
    hint = "Check workspace permissions."


class NotFoundError(APIError):
    hint = "Check the resource ID and endpoint."


class ConflictError(APIError):
    hint = "Check the current resource or build state before retrying."


class ValidationError(BadRequestError):
    hint = "Check required fields and their formats."


class PayloadTooLargeError(BadRequestError):
    hint = "The upload exceeds the server's size limit."


class RateLimitError(APIError):
    hint = "Rate limit reached. Wait before retrying."


class ServerError(APIError):
    hint = "Anchor server error. Check service status before retrying."


class ModelsDisabledError(ServerError):
    hint = "No model is configured. Run anchor models set, or build with mode deterministic."


class UsageLimitExceededError(RateLimitError):
    hint = "Usage limit exceeded. Check workspace limits and reset time."


class InsufficientCreditsError(PaymentRequiredError):
    hint = "Insufficient credits. Check the workspace balance."


class WorkspaceUnavailableError(APIError):
    hint = "Workspace unavailable. Check workspace status with your administrator."


_BY_STATUS = {
    400: BadRequestError,
    401: AuthenticationError,
    402: PaymentRequiredError,
    403: PermissionDeniedError,
    404: NotFoundError,
    409: ConflictError,
    413: PayloadTooLargeError,
    422: ValidationError,
    429: RateLimitError,
}
_BY_CODE = {
    "usage_limit_exceeded": UsageLimitExceededError,
    "insufficient_credits": InsufficientCreditsError,
    "workspace_unavailable": WorkspaceUnavailableError,
    "models_disabled": ModelsDisabledError,
}


def api_error(status: int, code: str | None, request_id: str | None) -> APIError:
    default = ServerError if 500 <= status < 600 else APIError
    error = _BY_CODE.get(code or "") or _BY_STATUS.get(status, default)
    return error(status, code, request_id)


class TransportError(AnchorError):
    pass


class AnchorTimeout(TransportError, TimeoutError):
    pass


class ProtocolError(AnchorError):
    pass


class IntegrityError(ProtocolError):
    pass


class StreamError(AnchorError):
    """The server reported a failure after streaming had started."""

    def __init__(self, code: str | None = None):
        self.code = code
        super().__init__("Anchor stream reported an error.")
