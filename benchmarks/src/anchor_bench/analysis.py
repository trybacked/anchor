"""From verdicts to findings: who does better, by how much, and how sure that is.

Reads the verdicts of a run. Nothing here is random except the bootstrap, whose
seed is fixed, so the same answers always give the same tables.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .answers import same_rows
from .scoring import Effort, Scored, as_rows, read
from .statistics import Paired, compare, holm, wilson

# Written in the protocol before the first round.
ABOUT_EQUAL, ROOM = 0.05, 0.10


@dataclass(frozen=True)
class Run:
    answers: list[Scored]
    sessions: list[Effort]

    @classmethod
    def read(cls, path: Path) -> Run:
        return cls(*read(path))

    def only(self, keep: Callable[[Scored | Effort], bool]) -> Run:
        """The part of a run whose sessions or answers pass a test on shared fields."""
        return Run([a for a in self.answers if keep(a)], [s for s in self.sessions if keep(s)])

    @property
    def arms(self) -> list[str]:
        return list(dict.fromkeys(a.arm for a in sorted(self.answers, key=lambda a: a.arm)))


@dataclass(frozen=True)
class Tally:
    total: int
    right: int
    wrong: int
    abstained: int
    low: float
    high: float

    @property
    def share(self) -> float:
        return self.right / self.total if self.total else 0.0


def tally(answers: Iterable[Scored], *, lenient: bool = False) -> Tally:
    counts = Counter(a.lenient if lenient else a.outcome for a in answers)
    total, right = sum(counts.values()), counts["correct"]
    low, high = wilson(right, total)
    # An answer that never came helped nobody, like an abstention.
    return Tally(total, right, counts["wrong"], counts["abstained"] + counts["missing"], low, high)


def by(answers: Sequence[Scored], key: Callable[[Scored], str]) -> dict[str, dict[str, Tally]]:
    """Value of ``key`` -> arm -> tally."""
    cells: dict[str, dict[str, list[Scored]]] = {}
    for answer in answers:
        cells.setdefault(key(answer), {}).setdefault(answer.arm, []).append(answer)
    return {
        value: {arm: tally(found) for arm, found in arms.items()}
        for value, arms in sorted(cells.items())
    }


@dataclass(frozen=True)
class Comparison:
    first: str
    second: str
    paired: Paired
    # Corrected for all comparisons asked of the same data.
    p_corrected: float

    @property
    def verdict(self) -> str:
        paired = self.paired
        if self.p_corrected < 0.05:
            return "better" if paired.difference > 0 else "worse"
        close = abs(paired.difference) <= ABOUT_EQUAL
        if close and paired.low >= -ROOM and paired.high <= ROOM:
            return "about equal"
        return "not settled"


def compare_arms(
    answers: Sequence[Scored], first: str, others: Sequence[str], *, lenient: bool = False
) -> list[Comparison]:
    """One arm against each of the others, on the questions both were asked."""
    outcomes: dict[str, dict[Hashable, bool]] = {}
    clusters: dict[Hashable, Hashable] = {}
    for a in answers:
        key = a.model, a.organization, a.question
        verdict = a.lenient if lenient else a.outcome
        outcomes.setdefault(a.arm, {})[key] = verdict == "correct"
        # The same questions are one session in every arm, with another agent in the seat.
        if a.arm == first:
            clusters[key] = a.seat
    pairs = {other: compare(outcomes[first], outcomes[other], clusters) for other in others}
    corrected = holm({other: pair.p_value for other, pair in pairs.items()})
    return [Comparison(first, other, pair, corrected[other]) for other, pair in pairs.items()]


def same_answer(one: Mapping[str, Any] | None, other: Mapping[str, Any] | None) -> bool:
    """Whether two agents told a colleague the same thing, right or wrong."""
    if one is None or other is None or one["status"] != other["status"]:
        return False
    if one["status"] == "not_defined":
        return True
    if "result" in one and "result" in other:
        left, right = as_rows(dict(one)), as_rows(dict(other))
        return same_rows(left, right, lenient=True) or same_rows(right, left, lenient=True)
    return " ".join(str(one.get("answer")).casefold().split()) == " ".join(
        str(other.get("answer")).casefold().split()
    )


def agreement(answers: Sequence[Scored]) -> dict[str, tuple[int, int]]:
    """Arm -> (questions on which the two models gave the same answer, questions)."""
    given: dict[tuple[str, str, str, str], dict[str, Scored]] = {}
    for a in answers:
        given.setdefault((a.arm, a.group, a.organization, a.question), {})[a.model] = a
    found: dict[str, tuple[int, int]] = {}
    for (arm, *_), models in sorted(given.items()):
        if len(models) == 2:
            one, other = models.values()
            # Two texts that both hold the accepted answer say the same in other words.
            same = same_answer(one.given, other.given) or (
                one.outcome == other.outcome == "correct"
            )
            equal, total = found.get(arm, (0, 0))
            found[arm] = equal + same, total + 1
    return found


@dataclass(frozen=True)
class Reading:
    """What one agent reads in one session, in characters, on average."""

    sessions: int
    questions: float
    prompt: float
    knowledge: float
    calls: float

    @property
    def total(self) -> float:
        return self.prompt + self.knowledge

    @property
    def per_question(self) -> float:
        return self.total / self.questions


def reading(sessions: Sequence[Effort]) -> dict[str, Reading]:
    found = {}
    for arm in sorted({s.arm for s in sessions}):
        mine = [s for s in sessions if s.arm == arm]
        size = len(mine)
        found[arm] = Reading(
            sessions=size,
            questions=sum(s.questions for s in mine) / size,
            prompt=sum(s.prompt for s in mine) / size,
            knowledge=sum(s.knowledge for s in mine) / size,
            calls=sum(s.knowledge_calls for s in mine) / size,
        )
    return found
