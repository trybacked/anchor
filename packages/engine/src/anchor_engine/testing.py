"""Offline stand-ins for model providers.

Use these in tests and demos to exercise the whole engine without network access,
API keys or cost. They implement the same protocols as the real adapters.
"""

from __future__ import annotations

import json
import math
import threading
from collections.abc import Callable, Sequence
from hashlib import blake2b
from typing import Any

from .llm.base import ChatRequest, ChatResponse, Usage
from .ontology.naming import match_key, words

Responder = Callable[[ChatRequest], Any]


class ScriptedChat:
    """A chat model whose replies come from a function.

    ``responder`` receives each :class:`ChatRequest` and returns either a string or
    a JSON-serializable object. Dispatch on ``request.schema_name`` to answer each
    kind of structured request the engine makes.
    """

    provider = "scripted"
    supports_documents = False

    def __init__(self, responder: Responder, *, model: str = "scripted-1"):
        self.model = model
        self._responder = responder
        self._lock = threading.Lock()
        self.calls: list[ChatRequest] = []

    def complete(self, request: ChatRequest) -> ChatResponse:
        if request.checkpoint is not None:
            request.checkpoint()
        with self._lock:
            self.calls.append(request)
        reply = self._responder(request)
        text = reply if isinstance(reply, str) else json.dumps(reply)
        return ChatResponse(
            text=text,
            usage=Usage(
                requests=1,
                input_tokens=(len(request.system) + len(request.prompt)) // 4,
                output_tokens=len(text) // 4,
            ),
        )

    def requests(self, schema_name: str) -> list[ChatRequest]:
        return [call for call in self.calls if call.schema_name == schema_name]


class HashingEmbedder:
    """Deterministic bag-of-words vectors. Texts that share words are close."""

    provider = "hashing"

    def __init__(self, dimensions: int = 64, *, model: str = "hashing-1"):
        self.model = model
        self.dimensions = dimensions

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            vector = [0.0] * self.dimensions
            for word in words(text):
                bucket = blake2b(match_key(word).encode(), digest_size=4).digest()
                vector[int.from_bytes(bucket, "big") % self.dimensions] += 1.0
            norm = math.sqrt(math.sumprod(vector, vector)) or 1.0
            vectors.append([value / norm for value in vector])
        return vectors
