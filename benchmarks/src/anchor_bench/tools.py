"""The knowledge tools an agent can be given, one class for each kind.

``Files`` is in :mod:`anchor_bench.files` and ``Memory`` in :mod:`anchor_bench.memory`. This
is Anchor: the real tools of ``anchor-mcp``, called in this process.
"""

from __future__ import annotations

import asyncio
import gzip
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Self

from mcp.server.fastmcp.exceptions import ToolError

from anchor import Anchor
from anchor_engine import Context, Ontology, Overview, SearchIndex, from_yaml, look_up, overview
from anchor_engine.documents import Document, parse
from anchor_engine.llm.base import Embedder
from anchor_engine.retrieval.embeddings import Embeddings, texts
from anchor_engine.retrieval.passages import Passage, cut
from anchor_mcp import INSTRUCTIONS, build_server

from .embedding import LocalEmbedder

ONTOLOGIES = Path(__file__).resolve().parents[2] / "ontologies"
# Answered by a model on the server. The bench compares sources of knowledge for one and the
# same agent, so agents write their own SQL instead.
_LEFT_OUT = frozenset({"ask_question"})


class McpTools:
    """What a client of ``anchor-mcp`` sees. By default it reads the Anchor workspace that
    ``ANCHOR_BASE_URL`` and ``ANCHOR_API_KEY`` point at."""

    def __init__(self, client: Callable[[], Any] = Anchor):
        self._server = build_server(client)
        self.instructions = INSTRUCTIONS
        self.tools: list[dict[str, Any]] = [
            {"name": t.name, "description": t.description or "", "arguments": t.inputSchema}
            for t in asyncio.run(self._server.list_tools())
            if t.name not in _LEFT_OUT
        ]

    def call(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        if name not in {tool["name"] for tool in self.tools}:
            return f"No such tool: {name}", False
        try:
            found: Any = asyncio.run(self._server.call_tool(name, arguments))
        except ToolError as error:
            return str(error), False
        blocks = found[0] if isinstance(found, tuple) else found
        return "\n".join(block.text for block in blocks), True


class Published:
    """An ontology in memory that answers like the client of a workspace does."""

    def __init__(self, ontology: Ontology, passages: Sequence[Passage], embedder: Embedder):
        entries = texts(ontology, passages)
        vectors = embedder.embed([text for _, text in entries])
        keys = [key for key, _ in entries]
        stored = Embeddings.from_vectors(embedder.provider, embedder.model, keys, vectors)
        self.index = SearchIndex(ontology, stored, passages)
        self._embedder = embedder

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def overview(self) -> Overview:
        return overview(self.index.ontology)

    def context(self, question: str, budget: int) -> Context:
        ontology = self.index.ontology
        return look_up(
            question, ontology=ontology, index=self.index, embedder=self._embedder, budget=budget
        )


def published(name: str, documents: Sequence[tuple[str, Path]]) -> Published:
    """An ontology that comes with the bench, with the passages of its documents."""
    ontology = from_yaml(gzip.decompress((ONTOLOGIES / f"{name}.yaml.gz").read_bytes()))
    return Published(ontology, passages(ontology, documents), LocalEmbedder())


def passages(ontology: Ontology, documents: Sequence[tuple[str, Path]]) -> list[Passage]:
    ids = {source.name: source.id for source in ontology.sources if source.kind == "document"}
    parsed = []
    for name, path in documents:
        found = parse(Document(name=name, data=path.read_bytes(), media_type="text/markdown"))
        parsed.append(type(found)(**{**found.__dict__, "id": ids[name]}))
    return cut(parsed)
