"""Search over an ontology: BM25 always, fused with vectors when they exist.

Lexical search needs no model and no external service, so a published ontology is
searchable the moment it exists. When the build stored embeddings and the same
embedding model is available at query time, both rankings are combined with
reciprocal rank fusion, which needs no score calibration between the two.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from typing import Literal

from ..errors import ModelError
from ..llm.base import Embedder
from ..ontology.model import Ontology, Term
from ..ontology.naming import match_key, words
from .embeddings import Embeddings

_K1, _B = 1.5, 0.75
_RRF = 60
_STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "how",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "to",
        "what",
        "which",
        "who",
        "with",
        "il",
        "lo",
        "la",
        "i",
        "gli",
        "le",
        "un",
        "una",
        "di",
        "del",
        "della",
        "dei",
        "delle",
        "e",
        "o",
        "che",
        "per",
        "con",
        "su",
        "da",
        "in",
        "come",
        "quale",
        "quali",
        "many",
        "much",
        "does",
        "do",
    ]
)


def tokenize(text: str) -> list[str]:
    return [key for word in words(text) if word not in _STOPWORDS and (key := match_key(word))]


@dataclass(frozen=True)
class Hit:
    kind: Literal["term", "metric"]
    id: str
    # Relative to the best hit of the same query: the top hit scores 1.0.
    score: float

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.id}"


class SearchIndex:
    """An immutable index over one ontology. Build once per published digest."""

    def __init__(self, ontology: Ontology, embeddings: Embeddings | None = None):
        self.ontology = ontology
        self.embeddings = embeddings
        self._keys: list[str] = []
        self._tokens: list[Counter[str]] = []
        self._lengths: list[int] = []
        for term in ontology.terms:
            fields = [
                (term.name, 4),
                (" ".join(term.synonyms), 3),
                (" ".join(table.rsplit(".", 1)[-1] for table in term.tables), 2),
                (" ".join(f"{a.name} {a.column}" for a in term.attributes), 1),
                (term.description, 1),
            ]
            self._add(f"term:{term.id}", fields)
        for metric in ontology.metrics:
            self._add(
                f"metric:{metric.id}",
                [(metric.name, 4), (metric.description, 1), (metric.formula or "", 1)],
            )
        count = len(self._keys)
        self._average = (sum(self._lengths) / count) if count else 0.0
        frequency: Counter[str] = Counter()
        for tokens in self._tokens:
            frequency.update(tokens.keys())
        self._idf = {
            token: math.log(1 + (count - n + 0.5) / (n + 0.5)) for token, n in frequency.items()
        }

    def _add(self, key: str, fields: list[tuple[str, int]]) -> None:
        tokens: Counter[str] = Counter()
        for text, weight in fields:
            for token in tokenize(text):
                tokens[token] += weight
        self._keys.append(key)
        self._tokens.append(tokens)
        self._lengths.append(sum(tokens.values()))

    def _lexical(self, query: str) -> dict[str, float]:
        terms = tokenize(query)
        scores: dict[str, float] = {}
        for key, tokens, length in zip(self._keys, self._tokens, self._lengths, strict=True):
            score = 0.0
            for token in terms:
                frequency = tokens.get(token, 0)
                if frequency:
                    norm = frequency + _K1 * (1 - _B + _B * length / (self._average or 1.0))
                    score += self._idf[token] * frequency * (_K1 + 1) / norm
            if score > 0:
                scores[key] = score
        return scores

    def _semantic(self, query: str, embedder: Embedder | None) -> dict[str, float]:
        stored = self.embeddings
        if stored is None or embedder is None or embedder.model != stored.model:
            return {}
        try:
            vector = embedder.embed([query])[0]
        except (ModelError, IndexError):
            # Search must keep working when the embedding provider is down.
            return {}
        return {key: score for key, score in stored.scores(vector).items() if score > 0}

    def search(self, query: str, *, limit: int = 10, embedder: Embedder | None = None) -> list[Hit]:
        if limit < 1 or not query.strip():
            return []
        lexical = self._lexical(query)
        semantic = self._semantic(query, embedder)
        if semantic:
            fused: dict[str, float] = {}
            # Vectors always rank everything; only their best matches carry meaning.
            cutoff = max(limit * 3, 10)
            for ranking in (lexical, dict(_top(semantic, cutoff))):
                for rank, (key, _) in enumerate(_top(ranking, len(ranking)), start=1):
                    fused[key] = fused.get(key, 0.0) + 1.0 / (_RRF + rank)
            scores = fused
        else:
            scores = lexical
        ranked = _top(scores, limit)
        best = ranked[0][1] if ranked else 1.0
        hits = []
        for key, score in ranked:
            kind, _, entry = key.partition(":")
            hits.append(
                Hit(kind="metric" if kind == "metric" else "term", id=entry, score=score / best)
            )
        return hits

    def terms(
        self, query: str, *, limit: int = 10, embedder: Embedder | None = None
    ) -> list[tuple[Term, float]]:
        """Ranked terms. A metric hit counts for the term that owns the metric."""
        result: dict[str, tuple[Term, float]] = {}
        for hit in self.search(query, limit=limit * 2, embedder=embedder):
            term_id: str | None = hit.id
            if hit.kind == "metric":
                metric = self.ontology.metric(hit.id)
                term_id = metric.term if metric else None
            term = self.ontology.term(term_id) if term_id else None
            if term is not None and term.id not in result:
                result[term.id] = (term, hit.score)
            if len(result) == limit:
                break
        return list(result.values())


def _top(scores: dict[str, float], limit: int) -> list[tuple[str, float]]:
    # Ties break on the key so results are stable across runs.
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:limit]
