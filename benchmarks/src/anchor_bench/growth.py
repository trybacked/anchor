"""What happens to a look-up when the organization grows a hundred times?

The large organization of the second round is copied again and again: every copy is eight
more companies with other names, the same tables, and the same words for the same and for
different things. The questions stay the ones about the original companies. That is harder
than real growth, where most of what is added has nothing to do with the question.

No model and no agent: a look-up is complete when its text holds the tables and the coded
values that the reference query needs.
"""

from __future__ import annotations

import json
import re
import statistics
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from itertools import product
from typing import Any

import sqlglot
from sqlglot import exp

from anchor_engine import Ontology, SearchIndex, look_up
from anchor_engine.llm.base import Embedder
from anchor_engine.ontology.codec import from_json, to_json
from anchor_engine.retrieval.embeddings import Embeddings, texts
from anchor_engine.retrieval.passages import Passage

from .organizations import Organization, Reference

_PERIOD = re.compile(
    r"^\d{4}-\d\d(-\d\d.*)?$|^\d+ ?(day|month|week|year|hour|minute)s?$"
    r"|^(day|week|month|quarter|year|hour|epoch|dow|YYYY.*|%Y.*)$",
    re.IGNORECASE,
)
_SYLLABLES = "bel cor dun fas gor hel jin kal lor mev nor pel rud sol tev vim wex yar zun".split()  # noqa: SIM905


@dataclass(frozen=True)
class Needs:
    """What a question cannot be answered without."""

    tables: frozenset[str]
    values: frozenset[str]
    texts: tuple[str, ...]

    @classmethod
    def of(cls, question: str, reference: Reference) -> Needs | None:
        if reference.kind == "undefined":
            return None
        if reference.kind == "text":
            return cls(frozenset(), frozenset(), reference.texts)
        found = [cls._query(question, sql) for sql in reference.sql]
        return min(found, key=lambda needs: len(needs.tables) + len(needs.values))

    @classmethod
    def _query(cls, question: str, sql: str) -> Needs:
        tree = sqlglot.parse_one(sql, dialect="postgres")
        inner = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
        tables = {t.name.lower() for t in tree.find_all(exp.Table) if t.name} - inner
        values = {
            literal.this.strip("%")
            for literal in tree.find_all(exp.Literal)
            if literal.is_string and literal.this.strip("% ") and not _PERIOD.match(literal.this)
        }
        asked = question.lower()
        return cls(
            frozenset(tables), frozenset(v for v in values if v.lower() not in asked), texts=()
        )

    def missing(self, text: str, tables: Sequence[str]) -> list[str]:
        page = text.lower()
        if self.texts:
            return [] if any(t.lower() in page for t in self.texts) else [self.texts[0]]
        shown = {table.rpartition(".")[2].lower() for table in tables}
        return sorted(self.tables - shown) + sorted(
            value
            for value in self.values
            if not re.search(rf"(?<!\w){re.escape(value.lower())}(?!\w)", page)
        )

    def __len__(self) -> int:
        return len(self.tables) + len(self.values) + bool(self.texts)


def _names() -> list[str]:
    """Names of companies that do not exist, enough for any run."""
    return ["".join(parts).capitalize() for parts in product(_SYLLABLES, repeat=3)]


def grow(
    original: Ontology, passages: Sequence[Passage], copies: int
) -> tuple[Ontology, list[Passage]]:
    """The ontology with ``copies`` more groups of companies next to the original one."""
    raw: dict[str, Any] = to_json(original)
    ontology, pages, names = json.loads(json.dumps(raw)), list(passages), iter(_names())
    # What holds for the whole group exists once, however many companies join it.
    own = {key: [e for e in raw[key] if e.get("domain")] for key in ("terms", "metrics", "rules")}
    own |= {"domains": raw["domains"], "catalog": raw["catalog"]}
    documents = {id for domain in raw["domains"] for id in domain["documents"]}
    # The first word of a company's name is the one its documents repeat.
    known = [domain["name"].split()[0] for domain in raw["domains"]]
    for number in range(1, copies + 1):
        renamed = {word: next(names) for word in known}
        pattern = re.compile(r"\b(" + "|".join(map(re.escape, renamed)) + r")\b")

        def other(
            text: str, words: dict[str, str] = renamed, names: re.Pattern[str] = pattern
        ) -> str:
            return names.sub(lambda match: words[match[1]], text)

        body = other(json.dumps(own, ensure_ascii=False))
        copy = _relabel(json.loads(body), raw, number)
        for key in ("domains", "terms", "metrics", "rules"):
            ontology[key] += copy[key]
        for key in ("tables", "foreign_keys"):
            ontology["catalog"][key] += copy["catalog"][key]
        ontology["sources"] += [
            {**s, "id": f"{s['id']}~{number}", "name": other(s["name"])}
            for s in raw["sources"]
            if s["id"] in documents
        ]
        pages += [
            replace(p, id=f"{p.id}~{number}", source=f"{p.source}~{number}", text=other(p.text))
            for p in passages
            if p.source in documents
        ]
    return from_json(ontology), pages


def _relabel(copy: dict[str, Any], raw: dict[str, Any], number: int) -> dict[str, Any]:
    """Give every id of a copy a suffix, and its schemas too."""
    ids = {entry["id"] for key in ("domains", "terms", "metrics", "rules") for entry in raw[key]}
    ids |= {table["id"] for table in raw["catalog"]["tables"]}
    ids |= {key["id"] for key in raw["catalog"]["foreign_keys"]}
    ids |= {source["id"] for source in raw["sources"] if source["kind"] == "document"}
    schemas = {table["schema"] for table in raw["catalog"]["tables"]}

    def move(value: Any, field: str = "") -> Any:
        if isinstance(value, dict):
            return {key: move(item, key) for key, item in value.items()}
        if isinstance(value, list):
            return [move(item, field) for item in value]
        if not isinstance(value, str) or field in {"name", "description", "statement", "quote"}:
            return value
        if field in {"schema", "schemas"} and value in schemas:
            return f"{value}_{number}"
        if value in ids:
            schema, dot, table = value.partition(".")
            moved = dot and schema in schemas
            return f"{schema}_{number}.{table}" if moved else f"{value}~{number}"
        return value

    moved: dict[str, Any] = move(copy)
    return moved


def index_of(ontology: Ontology, passages: Sequence[Passage], embedder: Embedder) -> SearchIndex:
    entries = texts(ontology, passages)
    vectors: list[list[float]] = []
    for start in range(0, len(entries), 2048):
        vectors += embedder.embed([text for _, text in entries[start : start + 2048]])
    keys = [key for key, _ in entries]
    stored = Embeddings.from_vectors(embedder.provider, embedder.model, keys, vectors)
    return SearchIndex(ontology, stored, passages)


@dataclass(frozen=True)
class Measured:
    companies: int
    entries: int
    questions: int
    complete: int
    pieces: int
    found: int
    characters: float
    longest: int
    median_ms: float
    slow_ms: float


def measure(
    index: SearchIndex, organizations: Sequence[Organization], embedder: Embedder
) -> Measured:
    """Look up every question once and see what came back."""
    lengths, seconds, missing, needed = [], [], [], []
    for organization in organizations:
        references = organization.references()
        for question in organization.questions:
            needs = Needs.of(question.text, references[question.id])
            if needs is None:
                continue
            query = f"({organization.name}) {question.text}"
            started = time.perf_counter()
            found = look_up(query, ontology=index.ontology, index=index, embedder=embedder)
            seconds.append(time.perf_counter() - started)
            lengths.append(len(found.text))
            missing.append(len(needs.missing(found.text, found.tables)))
            needed.append(len(needs))
    ontology = index.ontology
    counts = [len(ontology.terms), len(ontology.metrics), len(ontology.rules), len(index.passages)]
    ordered = sorted(seconds)
    return Measured(
        companies=len(ontology.domains),
        entries=sum(counts),
        questions=len(lengths),
        complete=sum(not lost for lost in missing),
        pieces=sum(needed),
        found=sum(needed) - sum(missing),
        characters=statistics.mean(lengths),
        longest=max(lengths),
        median_ms=1000 * statistics.median(ordered),
        slow_ms=1000 * ordered[int(0.95 * (len(ordered) - 1))],
    )
