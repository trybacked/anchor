class AnchorError(Exception):
    """Safe to display: no request payload, credentials or server message."""


class ConfigurationError(AnchorError):
    pass


class APIError(AnchorError):
    def __init__(self, status: int, code: str | None, request_id: str | None):
        self.status = status
        self.code = code
        self.request_id = request_id
        super().__init__(f"Anchor request failed (HTTP {status}).")


class TransportError(AnchorError):
    pass


class AnchorTimeout(TransportError, TimeoutError):
    pass


class ProtocolError(AnchorError):
    pass


class IntegrityError(ProtocolError):
    pass
