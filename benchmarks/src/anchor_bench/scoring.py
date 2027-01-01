"""From the journal of a run to verdicts, one for each question of each seat."""

from __future__ import annotations

import gzip
import json
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from .answers import same_rows, same_text
from .database import Database, Rows
from .organizations import Organization, Reference
from .seats import Seat, SeatBook

Outcome = Literal["correct", "wrong", "abstained", "missing"]


@dataclass(frozen=True)
class Scored:
    """What one agent did with one question."""

    seat: str
    group: str
    arm: str
    model: str
    organization: str
    question: str
    category: str
    outcome: Outcome
    # The same verdict when differences of presentation are forgiven. See ``same_rows``.
    lenient: Outcome
    given: dict[str, Any] | None


@dataclass(frozen=True)
class Effort:
    """What one session cost, in characters the model had to read."""

    seat: str
    group: str
    arm: str
    model: str
    questions: int
    prompt: int
    knowledge: int
    knowledge_calls: int
    data: int
    data_calls: int
    failed_calls: int


class Grader:
    """Decides outcomes against reference results computed once per question."""

    def __init__(
        self, organizations: Mapping[str, Organization], database: Callable[[str], Database]
    ):
        self._organizations = organizations
        self._database = database
        self._known: dict[tuple[str, str], tuple[Reference, list[Rows]]] = {}

    def _reference(self, organization: str, question: str) -> tuple[Reference, list[Rows]]:
        key = organization, question
        if key not in self._known:
            reference = self._organizations[organization].references()[question]
            database = self._database(organization)
            self._known[key] = reference, [database.query(sql) for sql in reference.sql]
        return self._known[key]

    def outcome(
        self,
        organization: str,
        question: str,
        given: dict[str, Any] | None,
        *,
        lenient: bool = False,
    ) -> Outcome:
        if given is None:
            return "missing"
        reference, results = self._reference(organization, question)
        if given["status"] == "not_defined":
            return "correct" if reference.kind == "undefined" else "abstained"
        if reference.kind == "undefined":
            return "wrong"
        if reference.kind == "text":
            accepted = (*reference.texts, *(reference.translated if lenient else ()))
            right = same_text(given["answer"], accepted, reference.rejected)
            return "correct" if right else "wrong"
        actual = as_rows(given)
        optional = reference.empty_periods_optional
        right = any(
            same_rows(rows, actual, empty_periods_optional=optional, lenient=lenient)
            for rows in results
        )
        return "correct" if right else "wrong"

    def category(self, organization: str, question: str) -> str:
        found = next(q for q in self._organizations[organization].questions if q.id == question)
        return found.category


def as_rows(given: dict[str, Any]) -> Rows:
    return Rows(given["result"]["columns"], [tuple(row) for row in given["result"]["rows"]])


def journal(run: Path, token: str) -> list[dict[str, Any]]:
    path = run / "journal" / f"{token}.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def score(run: Path, grader: Grader) -> tuple[list[Scored], list[Effort]]:
    scored: list[Scored] = []
    efforts: list[Effort] = []
    for seat in SeatBook(run / "seats").all():
        calls = journal(run, seat.token)
        last = {answer["question"]: answer for call in calls for answer in call.get("accepted", ())}
        for public, (organization, question) in seat.questions.items():
            given = last.get(public)
            scored.append(
                Scored(
                    seat=seat.token,
                    group=seat.organization,
                    arm=seat.arm,
                    model=seat.model,
                    organization=organization,
                    question=question,
                    category=grader.category(organization, question),
                    outcome=grader.outcome(organization, question, given),
                    lenient=grader.outcome(organization, question, given, lenient=True),
                    given=given,
                )
            )
        efforts.append(_effort(seat, calls))
    return scored, efforts


def _effort(seat: Seat, calls: list[dict[str, Any]]) -> Effort:
    lookups = [call for call in calls if call["tool"] not in {"sql", "submit"}]
    queries = [call for call in calls if call["tool"] == "sql"]
    return Effort(
        seat=seat.token,
        group=seat.organization,
        arm=seat.arm,
        model=seat.model,
        questions=len(seat.questions),
        prompt=seat.prompt,
        knowledge=sum(len(call["output"]) for call in lookups),
        knowledge_calls=len(lookups),
        data=sum(len(call["output"]) for call in queries),
        data_calls=len(queries),
        failed_calls=sum(not call["ok"] for call in calls),
    )


def save(path: Path, scored: list[Scored], efforts: list[Effort]) -> None:
    """Write verdicts, compressed when the name ends in ``.gz``."""
    body = {"answers": [asdict(s) for s in scored], "sessions": [asdict(e) for e in efforts]}
    data = (json.dumps(body, ensure_ascii=False, indent=1, default=str) + "\n").encode()
    # No time stamp inside: the same verdicts give the same file.
    path.write_bytes(gzip.compress(data, mtime=0) if path.suffix == ".gz" else data)


def read(path: Path) -> tuple[list[Scored], list[Effort]]:
    data = path.read_bytes()
    raw = json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)
    return [Scored(**a) for a in raw["answers"]], [Effort(**s) for s in raw["sessions"]]
