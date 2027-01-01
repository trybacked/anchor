"""The v1 wire contract: every request and response body.

Ontology shapes (terms, relationships, metrics, rules, evidence) are the engine's
own document models, so the API, the YAML export and the SDKs describe the same
objects with the same field names.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

from anchor_engine.llm.settings import ChatProvider, Effort, EmbeddingProvider
from anchor_engine.ontology import Metric, Ontology, Relationship, Rule, Term
from anchor_engine.retrieval.lookup import DEFAULT_BUDGET, MAX_BUDGET, MIN_BUDGET

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8192)]
BuildStatus = Literal[
    "queued", "ingesting", "compiling", "validating", "ready", "failed", "cancelled"
]

__all__ = [
    "Answer",
    "AvailableModels",
    "Build",
    "BuildRequest",
    "Connect",
    "ContextRequest",
    "ContextView",
    "Document",
    "ErrorEvent",
    "Export",
    "Failure",
    "Health",
    "Metric",
    "ModelsUpdate",
    "ModelsView",
    "Ontology",
    "Page",
    "ProgressEvent",
    "Question",
    "Readiness",
    "Relationship",
    "ResultEvent",
    "Rule",
    "Search",
    "Source",
    "TermView",
]


class Input(BaseModel):
    """Request bodies reject unknown fields, so a typo never passes silently."""

    model_config = ConfigDict(extra="forbid")


class Page[T](BaseModel):
    items: list[T]
    total: int
    skip: int
    limit: int


class Health(BaseModel):
    status: Literal["ok"] = "ok"


class Readiness(BaseModel):
    ready: bool
    build_id: str | None


class ErrorDetail(BaseModel):
    code: str
    message: str
    request_id: str


class Failure(BaseModel):
    error: ErrorDetail


# --- Sources and documents ---------------------------------------------------


class Connect(Input):
    url: SecretStr


class Source(BaseModel):
    id: str
    kind: Literal["postgres"] = "postgres"
    host: str
    port: int
    database: str
    status: str


class Document(BaseModel):
    id: str
    name: str
    media_type: str
    bytes: int
    sha256: str
    pages: int | None
    created_at: datetime


# --- Builds ------------------------------------------------------------------


class BuildRequest(Input):
    source_id: str | None = None
    # Omitted: every document in the workspace. An empty list: no documents.
    document_ids: list[str] | None = Field(default=None, max_length=1000)
    # auto uses the configured model when there is one and heuristics otherwise.
    mode: Literal["auto", "deterministic", "llm"] = "auto"
    # Business context for the model, for example the industry or the currency.
    instructions: Annotated[str, StringConstraints(max_length=4000)] | None = None
    language: Annotated[str, StringConstraints(max_length=40)] | None = None


class BuildProgress(BaseModel):
    stage: str
    step: str
    completed: int
    total: int


class Usage(BaseModel):
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


class Build(BaseModel):
    id: str
    source_id: str | None
    status: BuildStatus
    error: str | None
    digest: str | None
    # The mode that ran: deterministic or llm. Null until the worker starts.
    mode: Literal["deterministic", "llm"] | None = None
    document_ids: list[str] = []
    progress: BuildProgress | None = None
    usage: Usage | None = None
    warnings: list[str] = []
    created_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> Build:
        report, request = row.get("report") or {}, row.get("request") or {}
        return cls(
            id=row["id"],
            source_id=row["source_id"],
            status=row["status"],
            error=row["error"],
            digest=row["digest"],
            mode=report.get("mode"),
            document_ids=request.get("document_ids") or [],
            progress=report.get("progress"),
            usage=report.get("usage"),
            warnings=report.get("warnings") or [],
            created_at=row.get("created_at"),
            started_at=row.get("started_at"),
            finished_at=row.get("finished_at"),
        )


# --- Ontology ----------------------------------------------------------------


class TermView(Term):
    """A term with the metrics it owns. ``score`` is set on search results."""

    metrics: list[Metric] = Field(default_factory=list)
    score: float | None = None


class Search(Input):
    query: Text
    limit: int = Field(50, ge=1, le=100)


class ContextRequest(Input):
    question: Text
    # Longest text to return, in characters. Four characters are about one token.
    budget: int = Field(DEFAULT_BUDGET, ge=MIN_BUDGET, le=MAX_BUDGET)


class ContextView(BaseModel):
    """What the ontology says about a question, as text ready to show to a model."""

    text: str
    # Ids of the entries the text contains.
    terms: list[str]
    metrics: list[str]
    rules: list[str]
    tables: list[str]
    passages: list[str]
    # Parts of the organization the question names. Nothing from the others is shown.
    domains: list[str]
    # Terms and metrics the question mentions by name, as ``term:<id>`` or ``metric:<id>``.
    named: list[str]
    # Words found nowhere in the ontology, its documents or its data.
    unknown: list[str]
    # Whether something relevant was left out to respect the budget.
    truncated: bool
    build_id: str


class OverviewView(BaseModel):
    """The ontology at a glance, as text ready to show to a model."""

    text: str
    # Whether the text holds the whole ontology. If not, it is a map of it.
    complete: bool
    build_id: str


class Question(Input):
    question: Text
    stream: bool = False


class Export(Input):
    digest: str | None = Field(None, pattern="^[a-f0-9]{64}$")


class Answer(BaseModel):
    answer: str
    sql: str | None
    columns: list[str] = []
    rows: list[dict[str, Any]]
    # Ids of the ontology terms the answer relies on.
    terms: list[str]
    # Ids of the registered sources that were queried.
    sources: list[str]
    metadata: dict[str, Any]


class ProgressEvent(BaseModel):
    type: Literal["progress"]
    stage: str


class ResultEvent(Answer):
    type: Literal["result"]


class ErrorEvent(BaseModel):
    type: Literal["error"]
    message: str


# --- Model settings ----------------------------------------------------------


class ChatView(BaseModel):
    provider: str
    model: str
    base_url: str | None = None
    effort: str | None = None
    max_output_tokens: int | None = None
    api_version: str | None = None
    api_key_set: bool


class EmbeddingView(BaseModel):
    provider: str
    model: str
    base_url: str | None = None
    dimensions: int | None = None
    api_key_set: bool


class ModelsView(BaseModel):
    """The models in effect. API keys are never returned, only whether one is set."""

    chat: ChatView | None
    embedding: EmbeddingView | None
    # workspace: stored through this API. server: the operator's environment.
    source: Literal["workspace", "server", "none"]


class ChatUpdate(Input):
    provider: ChatProvider
    model: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    # Omit to keep the key already stored for the same provider and endpoint.
    api_key: SecretStr | None = None
    base_url: str | None = None
    effort: Effort | None = None
    max_output_tokens: int | None = None
    api_version: str | None = None


class ProviderProbe(Input):
    """A provider and key to list models for, before any setting is stored."""

    provider: ChatProvider
    # Omit to use the key already stored for the same provider and endpoint.
    api_key: SecretStr | None = None
    base_url: str | None = None
    api_version: str | None = None


class EmbeddingUpdate(Input):
    provider: EmbeddingProvider = "openai"
    model: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    # Omit to keep the stored key, or to reuse the chat key of the same provider.
    api_key: SecretStr | None = None
    base_url: str | None = None
    dimensions: int | None = None


class ModelsUpdate(Input):
    """Replaces the workspace's model settings. An omitted section is removed."""

    chat: ChatUpdate | None = None
    embedding: EmbeddingUpdate | None = None


class ModelChoice(BaseModel):
    id: str
    name: str | None = None


class AvailableModels(BaseModel):
    provider: str
    models: list[ModelChoice]
