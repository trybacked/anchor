"""The organizations under test: their data, their documents and their questions.

Each one is a directory:

    organization.json     name, sector, who wrote it, the day the data was taken
    schema.sql            tables, keys and comments
    data.sql              rows
    documents/*.md        what the organization wrote down about itself, officially
    papers/*.md           its everyday papers, for the four that have them
    questions/<round>.json   what the agents are asked
    answers/<round>.json     reference SQL and accepted texts, never shown to an agent

All eight together are one group, with a schema for each company.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal, get_args

ROOT = Path(__file__).resolve().parents[2] / "organizations"
GROUP, GROUP_NAME = "group", "Meridian Group"
GROUP_SECTOR = "a group of eight companies in eight businesses"
# This one brings a schema of its own.
_OWN_SCHEMA = {"ewallet": "consumer_div"}

Round = Literal["first", "second", "third"]
ROUNDS: tuple[Round, ...] = get_args(Round)
Kind = Literal["sql", "text", "undefined"]
Category = Literal[
    "generic",
    "definition",
    "jargon",
    "relation",
    "policy",
    "superseded",
    "undefined",
    # Third round: two facts written in different places, and a fact from an everyday paper.
    "combined",
    "everyday",
]
CATEGORIES: tuple[Category, ...] = get_args(Category)


@dataclass(frozen=True)
class Reference:
    """The right answer to one question."""

    kind: Kind
    # Any of these queries gives an accepted result.
    sql: tuple[str, ...] = ()
    # Any of these short texts is accepted.
    texts: tuple[str, ...] = ()
    rejected: tuple[str, ...] = ()
    # The same answer in another language, seen while scoring: only the lenient reading takes it.
    translated: tuple[str, ...] = ()
    # What someone who does not know the organization would run. Never accepted.
    naive_sql: str | None = None
    # Weeks or months without data may be listed as zeros or left out.
    empty_periods_optional: bool = False
    # Where the organization says so.
    source: str = ""


@dataclass(frozen=True)
class Question:
    id: str
    text: str
    category: Category
    # Whether to answer with a query or with a short text.
    answer_with: Literal["sql", "text"]


@dataclass(frozen=True)
class Organization:
    id: str
    name: str
    sector: str
    origin: str
    today: date
    path: Path
    round: Round
    questions: tuple[Question, ...]

    @property
    def schema_sql(self) -> str:
        return (self.path / "schema.sql").read_text(encoding="utf-8")

    @property
    def data_sql(self) -> str:
        return (self.path / "data.sql").read_text(encoding="utf-8")

    @property
    def group_schema(self) -> str | None:
        """The schema its tables get in the group's database, unless they name one."""
        return None if self.id in _OWN_SCHEMA else self.id

    @property
    def documents(self) -> list[Path]:
        return sorted((self.path / "documents").glob("*.md"))

    @property
    def papers(self) -> list[Path]:
        return sorted((self.path / "papers").glob("*.md"))

    def references(self) -> dict[str, Reference]:
        raw: dict[str, dict[str, Any]] = json.loads(
            (self.path / "answers" / f"{self.round}.json").read_text(encoding="utf-8")
        )
        return {
            key: Reference(
                kind=value["kind"],
                sql=tuple(value.get("sql", ())),
                texts=tuple(value.get("texts", ())),
                rejected=tuple(value.get("rejected", ())),
                translated=tuple(value.get("translated", ())),
                naive_sql=value.get("naive_sql"),
                empty_periods_optional=value.get("empty_periods") == "optional",
                source=value.get("source", ""),
            )
            for key, value in raw.items()
        }


def load(path: Path, round: Round = "first") -> Organization:
    meta = json.loads((path / "organization.json").read_text(encoding="utf-8"))
    questions = json.loads((path / "questions" / f"{round}.json").read_text(encoding="utf-8"))
    return Organization(
        id=path.name,
        name=meta["name"],
        sector=meta["sector"],
        origin=meta["origin"],
        today=date.fromisoformat(meta["today"]),
        path=path,
        round=round,
        questions=tuple(
            Question(q["id"], q["text"], q["category"], q["answer_with"]) for q in questions
        ),
    )


def load_all(round: Round = "first", root: Path = ROOT) -> list[Organization]:
    """The organizations that have questions in a round."""
    found = sorted(root.glob(f"*/questions/{round}.json"))
    return [load(path.parents[1], round) for path in found]


def group_documents() -> list[tuple[str, Path]]:
    """Every document of the group with the name it is filed under: company and file."""
    found = [("group-structure.md", ROOT / "group-structure.md")]
    for organization in load_all():
        label = organization.name.replace(".", "")
        papers = [*organization.documents, *organization.papers]
        found += [(f"{label} - {path.name}", path) for path in papers]
    return sorted(found)
