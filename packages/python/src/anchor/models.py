"""Response models. Unknown fields are kept, so a newer server never breaks a client."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from math import isfinite
from time import monotonic, sleep
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from .errors import AnchorTimeout, ConfigurationError

T = TypeVar("T")
Json = dict[str, Any]


class Model(BaseModel):
    model_config = ConfigDict(extra="allow")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    skip: int
    limit: int


class Source(Model):
    id: str
    kind: str = "postgres"
    host: str
    port: int
    database: str
    status: str


class Document(Model):
    """An uploaded file the engine learns definitions, metrics and rules from."""

    id: str
    name: str
    media_type: str
    bytes: int
    sha256: str
    pages: int | None = None
    created_at: datetime | None = None


class BuildProgress(Model):
    stage: str
    step: str
    completed: int
    total: int


class Usage(Model):
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


class Build(Model):
    id: str
    source_id: str | None = None
    status: Literal[
        "queued", "ingesting", "compiling", "validating", "ready", "failed", "cancelled"
    ]
    error: str | None = Field(default=None, repr=False)
    digest: str | None = None
    # deterministic or llm, once the worker has started.
    mode: str | None = None
    document_ids: list[str] = []
    progress: BuildProgress | None = None
    usage: Usage | None = None
    warnings: list[str] = []
    created_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    _poll: Callable[[str, float], Build] = PrivateAttr()

    def wait(self, timeout: float = 300) -> Build:
        """Poll until the build is ready, failed or cancelled.

        A timeout stops waiting, not the build: check ``status(id)`` before retrying.
        """
        if not isfinite(timeout) or timeout < 0:
            raise ConfigurationError("Expected a finite, nonnegative timeout.")
        deadline = monotonic() + timeout
        job = self
        while job.status not in ("ready", "failed", "cancelled"):
            if job is not self:
                sleep(min(1, max(0, deadline - monotonic())))
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise AnchorTimeout("Timed out waiting for build.")
            job = self._poll(self.id, remaining)
            if monotonic() > deadline:
                raise AnchorTimeout("Timed out waiting for build.")
        return job


class Readiness(Model):
    ready: bool
    build_id: str | None


class Evidence(Model):
    """A verbatim passage of a document that supports a definition."""

    source: str
    quote: str
    page: int | None = None
    section: str | None = None
    verified: bool = True


class Attribute(Model):
    id: str
    name: str
    description: str = ""
    table: str
    column: str
    role: str = "other"
    unit: str | None = None


class Metric(Model):
    id: str
    name: str
    synonyms: list[str] = []
    description: str = ""
    term: str | None = None
    formula: str | None = None
    sql: str | None = Field(default=None, repr=False)
    tables: list[str] = []
    unit: str | None = None
    # The part of the organization where it holds. ``None`` is all of it.
    domain: str | None = None
    verified: bool = False
    evidence: list[Evidence] = []
    origin: str = "model"


class Term(Model):
    id: str
    name: str
    kind: str = "entity"
    description: str = ""
    synonyms: list[str] = []
    tables: list[str] = []
    attributes: list[Attribute] = []
    domain: str | None = None
    evidence: list[Evidence] = []
    origin: str = "schema"
    metrics: list[Metric] = []
    # Relative rank, set on search results only.
    score: float | None = None


class Relationship(Model):
    id: str
    name: str
    description: str = ""
    from_term: str
    to_term: str
    cardinality: str
    foreign_keys: list[str] = []
    through: str | None = None
    evidence: list[Evidence] = []
    origin: str = "schema"


class Rule(Model):
    id: str
    statement: str
    terms: list[str] = []
    domain: str | None = None
    # Holds for every figure about its data, even when a question does not mention it.
    always: bool = False
    evidence: list[Evidence] = []
    # Id of the rule that replaces this one, when a newer document says so.
    superseded_by: str | None = None


class Context(Model):
    """What the ontology says about a question. ``text`` is ready to show to a model."""

    text: str
    terms: list[str] = []
    metrics: list[str] = []
    rules: list[str] = []
    tables: list[str] = []
    passages: list[str] = []
    # Parts of the organization the question names. Nothing from the others is shown.
    domains: list[str] = []
    named: list[str] = []
    # Words of the question found nowhere: the organization has not defined them.
    unknown: list[str] = []
    truncated: bool = False
    build_id: str


class Overview(Model):
    """The ontology at a glance. ``text`` is ready to show to a model."""

    text: str
    # Whether the text holds the whole ontology. If not, it is a map of it.
    complete: bool
    build_id: str


class Answer(Model):
    answer: str
    sql: str | None = Field(default=None, repr=False)
    columns: list[str] = []
    rows: list[Any] = Field(default_factory=list, repr=False)
    terms: list[str] = []
    sources: list[str] = []
    metadata: Json = {}


class Progress(Model):
    type: Literal["progress"]
    stage: str


class Result(Answer):
    type: Literal["result"]


class ChatModel(Model):
    provider: str
    model: str
    base_url: str | None = None
    effort: str | None = None
    api_key_set: bool = False


class EmbeddingModel(Model):
    provider: str
    model: str
    base_url: str | None = None
    dimensions: int | None = None
    api_key_set: bool = False


class ModelSettings(Model):
    """The models a workspace uses. Keys are never returned, only whether one is set."""

    chat: ChatModel | None = None
    embedding: EmbeddingModel | None = None
    # workspace: stored through the API. server: the operator's defaults. none: no model.
    source: str = "none"


class ModelChoice(Model):
    id: str
    name: str | None = None


class AvailableModels(Model):
    provider: str
    models: list[ModelChoice]
