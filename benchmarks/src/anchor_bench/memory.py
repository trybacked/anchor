"""The opponent that remembers: the real open-source Mem0 with the same knowledge.

The facts come with the bench. Those of the official documents were extracted by Mem0 itself,
section by section, with Claude Sonnet as its model and an instruction to keep every
definition, formula, threshold, code, exception and date. Those of the everyday papers are the
notes of their authors, the same that Anchor was given. So a run needs no model for this arm.
"""

from __future__ import annotations

import gzip
import json
import os
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .embedding import DIMENSIONS, MODEL
from .organizations import ROOT

_USER = "organization"


def facts(company: str | None = None, *, papers: bool = True) -> list[tuple[str, str]]:
    """(company, fact) pairs: of one company, or of the whole group."""
    raw = json.loads(gzip.decompress((ROOT / "facts.json.gz").read_bytes()))
    return [
        (fact["company"], fact["text"])
        for fact in raw
        if company in (None, fact["company"]) and (papers or fact["from"] == "official")
    ]


class Memory:
    """One memory, on disk."""

    def __init__(self, directory: Path, *, embeddings_url: str, api_key: str):
        os.environ["MEM0_TELEMETRY"] = "False"
        os.environ.setdefault("MEM0_DIR", str(directory / "home"))
        directory.mkdir(parents=True, exist_ok=True)
        _enable_keywords(directory)
        from mem0 import Memory as Mem0

        # The embedded vector store serves one caller at a time.
        self._lock = threading.Lock()
        model = {"api_key": api_key, "openai_base_url": embeddings_url}
        self._memory: Any = Mem0.from_config(
            {
                # Never called: facts are stored as they are.
                "llm": {"provider": "openai", "config": {**model, "model": "none"}},
                "embedder": {
                    "provider": "openai",
                    "config": {**model, "model": MODEL, "embedding_dims": DIMENSIONS},
                },
                "vector_store": {
                    "provider": "qdrant",
                    "config": {
                        "path": str(directory / "qdrant"),
                        "on_disk": True,
                        "collection_name": "memories",
                        "embedding_model_dims": DIMENSIONS,
                    },
                },
                "history_db_path": str(directory / "history.db"),
            }
        )

    def remember(self, facts: Sequence[tuple[str, str]]) -> None:
        """Store facts as they are, each filed under the company it is about."""
        for company, fact in facts:
            self._memory.add(
                [{"role": "user", "content": fact}],
                user_id=_USER,
                metadata={"company": company},
                infer=False,
            )

    @staticmethod
    def _where(company: str | None) -> dict[str, Any]:
        return {"user_id": _USER, **({"company": company} if company else {})}

    def everything(self, company: str | None = None) -> list[str]:
        found = self._memory.get_all(filters=self._where(company), top_k=10_000)
        return [str(item["memory"]) for item in found["results"]]

    def search(
        self, query: str, limit: int = 10, company: str | None = None
    ) -> list[dict[str, Any]]:
        found = self._memory.search(query, filters=self._where(company), top_k=limit)
        return [
            {"memory": item["memory"], "score": round(item["score"], 3)}
            for item in found["results"]
        ]

    def call(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        """The two tools of a memory server: search, and list page by page."""
        company = str(arguments.get("company") or "").strip() or None
        with self._lock:
            if name == "search_memories":
                query = str(arguments.get("query") or "").strip()
                if not query:
                    return "query is required", False
                limit = min(max(int(arguments.get("limit", 10)), 1), 100)
                found: Any = self.search(query, limit, company)
            elif name == "list_memories":
                offset = max(int(arguments.get("offset", 0)), 0)
                limit = min(max(int(arguments.get("limit", 50)), 1), 100)
                memories = self.everything(company)
                found = {"total": len(memories), "memories": memories[offset : offset + limit]}
            else:
                return f"No such tool: {name}", False
        return json.dumps(found, ensure_ascii=False, indent=1), True

    def close(self) -> None:
        self._memory.close()


def _enable_keywords(directory: Path) -> None:
    """Turn on Mem0's keyword search, which is off unless its encoder can be downloaded.

    The download is only a list of common words, so the bench supplies one. Without
    this the opponent would run on vectors alone, which is not its best form.
    """
    from fastembed import SparseTextEmbedding
    from mem0.vector_stores.qdrant import Qdrant
    from spacy.lang.en.stop_words import STOP_WORDS

    encoder = SparseTextEmbedding(
        model_name="Qdrant/bm25", specific_model_path=str(directory), stopwords=set(STOP_WORDS)
    )
    Qdrant._get_bm25_encoder = lambda self: encoder
