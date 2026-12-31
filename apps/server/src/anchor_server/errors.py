"""Errors the API returns, and how engine failures map onto them.

Every message that leaves the server is written here or in the engine's error
classes. Driver, provider and database diagnostics never reach a response body.
"""

from __future__ import annotations

from anchor_engine import errors as engine
from anchor_engine.ask import AskFailed
from anchor_engine.pipeline import NothingToBuild


class ApiError(Exception):
    """An error with a public HTTP status, a stable code and a safe message."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


def not_found(what: str = "Resource") -> ApiError:
    return ApiError(404, "not_found", f"{what} not found.")


_STATUS: dict[type[engine.EngineError], int] = {
    engine.ModelsNotConfigured: 503,
    engine.ModelAuthenticationError: 502,
    engine.ModelRateLimited: 429,
    engine.ModelRefused: 422,
    engine.StructuredOutputError: 502,
    engine.ModelError: 502,
    engine.DeadlineExceeded: 504,
    engine.CancelledError: 409,
    engine.SourceError: 502,
    engine.UnsafeSqlError: 422,
    engine.DocumentError: 422,
    engine.ConfigurationError: 422,
    engine.OntologyError: 409,
    AskFailed: 422,
    NothingToBuild: 422,
}


def from_engine(error: engine.EngineError) -> ApiError:
    """The public form of an engine error. Its message is safe by construction."""
    if isinstance(error, engine.OntologyError):
        return ApiError(
            409,
            "rebuild_required",
            "The published ontology was made by an earlier engine. Start a new build.",
        )
    for kind in type(error).__mro__:
        if kind in _STATUS:
            return ApiError(_STATUS[kind], error.code, str(error))
    return ApiError(502, "engine_failed", "Engine operation failed.")
