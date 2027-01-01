"""Which agent gets which questions, and what each of them can look things up in."""

from __future__ import annotations

import random
import threading
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from .arms import Arm, documents_text, task
from .bench import Bench
from .files import Files
from .memory import Memory, facts
from .organizations import (
    GROUP,
    GROUP_NAME,
    GROUP_SECTOR,
    ROOT,
    Organization,
    Question,
    Round,
    group_documents,
    load_all,
)
from .provider import Provider
from .seats import Company, Knowledge, Seat, SeatBook, furnish, new_token
from .tools import ONTOLOGIES, McpTools, published

Size = Literal["small", "large"]
# Sessions into which the questions about the group are split.
_PARTS = 4


@dataclass(frozen=True)
class Session:
    """The questions one agent gets, about one company or about the group."""

    where: str
    name: str
    sector: str
    questions: tuple[tuple[Organization, Question], ...]


def plan(round: Round, size: Size, companies: Sequence[str] = ()) -> list[Session]:
    """Questions in a fixed random order, the same for every arm and model."""
    chosen = [o for o in load_all(round) if not companies or o.id in companies]
    if size == "small":
        sessions = []
        for organization in chosen:
            questions = [(organization, question) for question in organization.questions]
            random.Random(f"{organization.id}-{round}").shuffle(questions)
            sessions.append(
                Session(organization.id, organization.name, organization.sector, tuple(questions))
            )
        return sessions
    parts: list[list[tuple[Organization, Question]]] = [[] for _ in range(_PARTS)]
    for organization in chosen:
        questions = [(organization, question) for question in organization.questions]
        random.Random(f"{organization.id}-{round}-group").shuffle(questions)
        for position, question in enumerate(questions):
            parts[position % _PARTS].append(question)
    for number, part in enumerate(parts):
        random.Random(f"{round}-group-{number}").shuffle(part)
    return [Session(GROUP, GROUP_NAME, GROUP_SECTOR, tuple(part)) for part in parts if part]


class Library:
    """The databases and the sources of knowledge, each prepared the first time it is used."""

    def __init__(self, bench: Bench, provider: Provider, *, workspace: bool = False):
        self._bench = bench
        self._provider = provider
        # Read the Anchor workspace of the environment instead of the ontologies that come along.
        self._workspace = workspace
        self._companies: dict[str, Company] = {}
        self._lock = threading.Lock()

    def __call__(self, where: str) -> Company:
        with self._lock:
            if where not in self._companies:
                self._companies[where] = Company(self._bench.database(where), {})
            return self._companies[where]

    def knowledge(self, where: str, arm: Arm) -> Knowledge | None:
        company = self(where)
        with self._lock:
            tools = dict(company.knowledge)
            if arm not in tools and (made := self._make(where, arm)) is not None:
                tools[arm] = made
                self._companies[where] = Company(company.database, tools)
            return tools.get(arm)

    def _make(self, where: str, arm: Arm) -> Knowledge | None:
        if arm == "files":
            return Files(documents_of(where))
        if arm == "anchor":
            if self._workspace:
                return McpTools()
            if not (ONTOLOGIES / f"{where}.yaml.gz").exists():
                raise ValueError(f"No ontology of {where} comes with the bench.")
            client = published(where, documents_of(where))
            return McpTools(lambda: client)
        if arm == "memory":
            directory = self._bench.directory / "memory" / where
            new = not directory.exists()
            memory = Memory(
                directory, embeddings_url=self._provider.url, api_key=self._provider.key
            )
            if new:
                company = None if where == GROUP else _company(where).name
                memory.remember(facts(company, papers=where == GROUP))
            return memory
        return None


def _company(id: str) -> Organization:
    return next(organization for organization in load_all() if organization.id == id)


def documents_of(where: str) -> list[tuple[str, Path]]:
    if where == GROUP:
        return group_documents()
    return [(path.name, path) for path in _company(where).documents]


def seat(
    root: Path,
    run: Path,
    library: Library,
    session: Session,
    arm: Arm,
    model: str,
    port: int,
) -> Seat:
    """Prepare one agent: its task, its program and its place in the book."""
    grouped = session.where == GROUP
    pairs = [
        (
            f"q{number:02d}",
            replace(question, text=f"({owner.name}) {question.text}") if grouped else question,
        )
        for number, (owner, question) in enumerate(session.questions, start=1)
    ]
    everyone = load_all()
    members = everyone if grouped else [_company(session.where)]
    documents = documents_text(members)
    if grouped:
        note = (ROOT / "group-structure.md").read_text(encoding="utf-8").strip()
        documents = f'<document name="group-structure.md">\n{note}\n</document>\n\n{documents}'
    tools = library.knowledge(session.where, arm)
    text = task(
        arm,
        name=session.name,
        sector=session.sector,
        today=str(everyone[0].today),
        questions=pairs,
        schema=library(session.where).database.describe(),
        documents=documents,
        mcp=(tools.instructions, tools.tools) if isinstance(tools, McpTools) else ("", ()),
        companies=[organization.name for organization in everyone] if grouped else (),
    )
    placed = Seat(
        token=new_token(),
        organization=session.where,
        arm=arm,
        model=model,
        questions={
            public: (owner.id, question.id)
            for (public, _), (owner, question) in zip(pairs, session.questions, strict=True)
        },
        answer_with={public: question.answer_with for public, question in pairs},
        prompt=len(text),
    )
    SeatBook(run / "seats").add(placed)
    furnish(root, placed, text, port)
    return placed
