"""Engine errors.

``str(error)`` is always safe to show to a caller: it never contains credentials,
provider responses, SQL or document text. Private diagnostics live in ``detail``
and are meant for operators only.
"""

from __future__ import annotations


class EngineError(Exception):
    """Base class. ``code`` is a stable, machine-readable identifier."""

    code = "engine_error"

    def __init__(self, message: str, *, detail: str | None = None):
        super().__init__(message)
        self.detail = detail


class ConfigurationError(EngineError):
    code = "invalid_configuration"


class CancelledError(EngineError):
    code = "cancelled"

    def __init__(self, message: str = "Operation cancelled."):
        super().__init__(message)


class DeadlineExceeded(EngineError):
    code = "engine_timeout"

    def __init__(self, message: str = "Operation timed out."):
        super().__init__(message)


class SourceError(EngineError):
    """A database source could not be reached, inspected or queried."""

    code = "source_error"


class UnsafeSqlError(EngineError):
    """Generated SQL was rejected before it reached the database."""

    code = "unsafe_sql"


class DocumentError(EngineError):
    """A document could not be parsed or exceeds a configured limit."""

    code = "invalid_document"


class OntologyError(EngineError):
    """An ontology document is malformed or internally inconsistent."""

    code = "invalid_ontology"

    def __init__(self, message: str, *, issues: list[str] | None = None):
        super().__init__(message)
        self.issues = issues or []


class ModelError(EngineError):
    """A model provider call failed."""

    code = "model_error"

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        retryable: bool = False,
        detail: str | None = None,
    ):
        super().__init__(message, detail=detail)
        self.status = status
        self.retryable = retryable


class ModelsNotConfigured(ModelError):
    code = "models_disabled"

    def __init__(self, message: str = "Configure a model provider first."):
        super().__init__(message)


class ModelAuthenticationError(ModelError):
    code = "model_authentication"


class ModelRateLimited(ModelError):
    code = "model_rate_limited"


class ModelRefused(ModelError):
    code = "model_refused"


class StructuredOutputError(ModelError):
    """The model never produced output matching the requested schema."""

    code = "model_invalid_output"
