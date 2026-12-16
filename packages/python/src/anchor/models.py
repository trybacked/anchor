from __future__ import annotations

from collections.abc import Callable
from math import isfinite
from time import monotonic, sleep
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from .errors import AnchorTimeout, ConfigurationError

T = TypeVar("T")
Document = dict[str, Any]


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    skip: int
    limit: int


class Source(BaseModel):
    id: str
    host: str
    port: int
    database: str
    status: str


class Build(BaseModel):
    id: str
    source_id: str
    status: Literal[
        "queued", "ingesting", "compiling", "validating", "ready", "failed", "cancelled"
    ]
    error: str | None = Field(default=None, repr=False)
    digest: str | None = None
    _poll: Callable[[str, float], Build] = PrivateAttr()

    def wait(self, timeout: float = 300) -> Build:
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


class Readiness(BaseModel):
    ready: bool
    build_id: str | None


class Term(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    name: str
    description: str | None = None
    represents: list[str] = []
    columns_attributes: list[Document] = []
    metrics: list[Document] = []
    generation_status: str | None = None


class Relationship(BaseModel):
    model_config = ConfigDict(extra="allow")
    kind: str


class Answer(BaseModel):
    answer: str
    sql: str | None = Field(default=None, repr=False)
    rows: list[Any] = Field(default_factory=list, repr=False)
    terms: list[Any] = []
    sources: list[Any] = []
    metadata: Document = {}


class Progress(BaseModel):
    type: Literal["progress"]
    stage: str


class Result(Answer):
    type: Literal["result"]
