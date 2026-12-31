"""Provider-neutral contracts for chat and embedding models.

The engine only ever talks to these protocols. A provider adapter turns a
:class:`ChatRequest` into one HTTP call and returns plain text plus token usage;
schema validation, repair and retries above the transport live in
:mod:`anchor_engine.llm.structured`.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

Checkpoint = Callable[[], None]
Finish = Literal["stop", "length", "refusal", "invalid"]


@dataclass(frozen=True)
class Usage:
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            self.requests + other.requests,
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
        )

    def as_dict(self) -> dict[str, int]:
        return {
            "requests": self.requests,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
        }


class UsageLedger:
    """Thread-safe running total of model usage for one operation."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._total = Usage()

    def add(self, usage: Usage) -> None:
        with self._lock:
            self._total = self._total + usage

    def total(self) -> Usage:
        with self._lock:
            return self._total


@dataclass(frozen=True)
class Attachment:
    """A file handed to a model that can read it natively (for example a scanned PDF)."""

    name: str
    media_type: str
    data: bytes = field(repr=False)


@dataclass(frozen=True)
class ChatRequest:
    system: str
    prompt: str
    # A strict JSON Schema. When set, the reply must be one JSON object matching it.
    schema: dict[str, Any] | None = None
    schema_name: str = "response"
    attachments: tuple[Attachment, ...] = ()
    max_output_tokens: int | None = None
    checkpoint: Checkpoint | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class ChatResponse:
    text: str
    usage: Usage
    finish: Finish = "stop"


@dataclass(frozen=True)
class ModelInfo:
    id: str
    name: str | None = None


@runtime_checkable
class ChatModel(Protocol):
    provider: str
    model: str
    supports_documents: bool

    def complete(self, request: ChatRequest) -> ChatResponse: ...


@runtime_checkable
class Embedder(Protocol):
    provider: str
    model: str

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...
