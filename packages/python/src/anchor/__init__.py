"""Anchor: the ontology layer for AI agents.

from anchor import Anchor

with Anchor() as anchor:
    anchor.upload("revenue-policy.pdf")
    build = anchor.build(source_id).wait()
    print(anchor.ask("What is net revenue this month?").answer)
"""

from .client import Anchor
from .errors import (
    AnchorError,
    AnchorTimeout,
    APIError,
    AuthenticationError,
    BadRequestError,
    ConfigurationError,
    ConflictError,
    InsufficientCreditsError,
    IntegrityError,
    ModelsDisabledError,
    NotFoundError,
    PayloadTooLargeError,
    PaymentRequiredError,
    PermissionDeniedError,
    ProtocolError,
    RateLimitError,
    ServerError,
    StreamError,
    TransportError,
    UsageLimitExceededError,
    ValidationError,
    WorkspaceUnavailableError,
)
from .models import (
    Answer,
    Attribute,
    AvailableModels,
    Build,
    BuildProgress,
    Document,
    Evidence,
    Metric,
    ModelSettings,
    Page,
    Progress,
    Readiness,
    Relationship,
    Result,
    Rule,
    Source,
    Term,
    Usage,
)

__version__ = "1.0.0rc2"

__all__ = [
    "APIError",
    "Anchor",
    "AnchorError",
    "AnchorTimeout",
    "Answer",
    "Attribute",
    "AuthenticationError",
    "AvailableModels",
    "BadRequestError",
    "Build",
    "BuildProgress",
    "ConfigurationError",
    "ConflictError",
    "Document",
    "Evidence",
    "InsufficientCreditsError",
    "IntegrityError",
    "Metric",
    "ModelSettings",
    "ModelsDisabledError",
    "NotFoundError",
    "Page",
    "PayloadTooLargeError",
    "PaymentRequiredError",
    "PermissionDeniedError",
    "Progress",
    "ProtocolError",
    "RateLimitError",
    "Readiness",
    "Relationship",
    "Result",
    "Rule",
    "ServerError",
    "Source",
    "StreamError",
    "Term",
    "TransportError",
    "Usage",
    "UsageLimitExceededError",
    "ValidationError",
    "WorkspaceUnavailableError",
    "__version__",
]
