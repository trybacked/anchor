"""The published results as Markdown, computed from the evidence every time."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

from .analysis import Comparison, Reading, Run, agreement, by, compare_arms, reading, tally
from .organizations import GROUP
from .scoring import Scored

EVIDENCE = Path(__file__).resolve().parents[2] / "evidence"
NAMES = {
    "none": "Schema only",
    "context": "Documents in the prompt",
    "memory": "Memory (Mem0)",
    "files": "Files to search",
    "anchor": "Anchor",
}
_ORDER = tuple(NAMES)


def published(name: str) -> Run:
    return Run.read(EVIDENCE / name / "verdicts.json.gz")


def _table(head: Sequence[str], rows: Iterable[Sequence[str]]) -> str:
    lines = [head, ["---", *["--:"] * (len(head) - 1)], *rows]
    return "\n".join("| " + " | ".join(line) + " |" for line in lines)


def _percent(share: float) -> str:
    return f"{100 * share:.1f}%"


def accuracy(answers: Sequence[Scored]) -> str:
    rows = []
    for arm in _ORDER:
        mine = [a for a in answers if a.arm == arm]
        if mine:
            strict, lenient = tally(mine), tally(mine, lenient=True)
            rows.append(
                [
                    NAMES[arm],
                    f"{strict.right}/{strict.total}",
                    f"**{_percent(strict.share)}**",
                    f"{_percent(strict.low)} to {_percent(strict.high)}",
                    str(strict.wrong),
                    str(strict.abstained),
                    _percent(lenient.share),
                ]
            )
    return _table(["", "Right", "Accuracy", "95% interval", "Wrong", "No answer", "Lenient"], rows)


def comparisons(found: Sequence[Comparison]) -> str:
    rows = [
        [
            f"{NAMES[c.first]} against {NAMES[c.second][0].lower() + NAMES[c.second][1:]}",
            f"{100 * c.paired.difference:+.1f}",
            f"{100 * c.paired.low:+.1f} to {100 * c.paired.high:+.1f}",
            f"{c.paired.only_first} / {c.paired.only_second}",
            f"{c.paired.p_value:.2g}",
            f"{c.p_corrected:.2g}",
            c.verdict,
        ]
        for c in found
    ]
    head = ["", "Points", "95% interval", "Only one right", "p", "p corrected", "Verdict"]
    return _table(head, rows)


def breakdown(answers: Sequence[Scored], title: str, key: Callable[[Scored], str]) -> str:
    cells = by(answers, key)
    arms = [arm for arm in _ORDER if any(arm in row for row in cells.values())]
    rows = [
        [value, *(f"{row[arm].right}/{row[arm].total}" if arm in row else "" for arm in arms)]
        for value, row in cells.items()
    ]
    return _table([title, *(NAMES[arm] for arm in arms)], rows)


def costs(found: dict[str, Reading]) -> str:
    rows = [
        [
            NAMES[arm],
            f"{found[arm].prompt:,.0f}",
            f"{found[arm].knowledge:,.0f}",
            f"{found[arm].calls:.1f}",
            f"**{found[arm].total:,.0f}**",
            f"{found[arm].per_question:,.0f}",
        ]
        for arm in _ORDER
        if arm in found
    ]
    return _table(["", "Prompt", "Looked up", "Look-ups", "Session", "Per question"], rows)


def same(answers: Sequence[Scored]) -> str:
    found = agreement(answers)
    rows = [
        [NAMES[arm], f"{found[arm][0]}/{found[arm][1]}", _percent(found[arm][0] / found[arm][1])]
        for arm in _ORDER
        if arm in found
    ]
    return _table(["", "Same answer", "Share"], rows)


def _section(run: Run, others: Sequence[str], *, details: bool = True) -> list[str]:
    parts = [accuracy(run.answers), comparisons(compare_arms(run.answers, "anchor", others))]
    if details:
        parts += [
            breakdown(run.answers, "Model", lambda a: a.model),
            breakdown(run.answers, "Kind of question", lambda a: a.category),
            breakdown(run.answers, "Company", lambda a: a.organization),
        ]
    parts += [
        "What one agent reads in a session of about 16 questions, in characters:",
        costs(reading(run.sessions)),
        "How often the small and the large model gave the same answer:",
        same(run.answers),
    ]
    return parts


def results() -> str:
    first, group, second, third = map(published, ("first", "first-group", "second", "third"))
    small = second.only(lambda x: x.group != GROUP and x.group != "large")
    large = second.only(lambda x: x.group in (GROUP, "large"))
    both = Run([*large.answers, *third.answers], [*large.sessions, *third.sessions])
    official = [a for a in both.answers if a.category != "everyday"]
    everyday = [a for a in third.answers if a.category == "everyday"]
    combined = [a for a in third.answers if a.category == "combined"]
    compared = ["context", "memory", "files"]
    growth = json.loads((EVIDENCE / "growth.json").read_text(encoding="utf-8"))
    load = json.loads((EVIDENCE / "load.json").read_text(encoding="utf-8"))
    parts = [
        "# Results",
        "Written by `anchor-bench report` from the files in [`evidence/`](evidence). "
        "[README.md](README.md) says what they mean, [PROTOCOL.md](PROTOCOL.md) what was "
        "decided before each round.",
        "*Lenient* forgives presentation: NULL instead of zero, rows of zeros listed or left out, "
        "a text in another language. *Only one right* counts the questions that one of the two "
        "got right and the other did not. Verdicts follow the rule of the protocol.",
        "## First round: eight companies, one at a time (Anchor 0.3)",
        *_section(first, ["none", "memory", "context"]),
        "## First round: the eight companies as one group (Anchor 0.3)",
        *_section(group, ["memory", "context"], details=False),
        "## Second round: small companies (Anchor 0.4, before its last changes)",
        *_section(small, ["context"], details=False),
        "## Second round: one large organization",
        *_section(large, compared),
        "## Third round: harder questions, final version",
        *_section(third, compared),
        "### Combined questions",
        accuracy(combined),
        comparisons(compare_arms(combined, "anchor", compared)),
        "### Everyday questions",
        "The curated context cannot know these: nobody put the everyday papers in it.",
        accuracy(everyday),
        comparisons(compare_arms(everyday, "anchor", ["memory", "files"])),
        "## Second and third round together: the large organization",
        *_section(both, ["memory", "files"], details=False),
        "### On what the official documents say",
        accuracy(official),
        comparisons(compare_arms(official, "anchor", compared)),
    ]
    for model in ("haiku", "sonnet"):
        mine = [a for a in both.answers if a.model == model]
        parts += [
            f"### {model.capitalize()} alone",
            accuracy(mine),
            comparisons(compare_arms(mine, "anchor", ["memory", "files"])),
        ]
    parts += [
        "## Growth, without agents",
        "One look-up for each question while more and more companies join the group. *Found* "
        "counts the tables and codes that the reference query needs.",
        _table(
            ["Companies", "Entries", "Complete", "Found", "Characters", "Median", "95th"],
            [
                [
                    str(g["companies"]),
                    f"{g['entries']:,}",
                    f"{g['complete']}/{g['questions']}",
                    f"{g['found']}/{g['pieces']}",
                    f"{g['characters']:,.0f}",
                    f"{g['median_ms']:.0f} ms",
                    f"{g['slow_ms']:.0f} ms",
                ]
                for g in growth
            ],
        ),
        "## Load, without agents",
        "One server process on two shared virtual CPUs, with the database, the embedding model "
        "and the clients on the same machine. Each simulated agent asks without ever pausing.",
        _table(
            ["Agents", "Look-ups", "Failed", "Per second", "Median", "95th"],
            [
                [
                    str(x["agents"]),
                    str(x["requests"]),
                    str(x["failed"]),
                    f"{x['per_second']:.0f}",
                    f"{x['median_ms']:.0f} ms",
                    f"{x['slow_ms']:.0f} ms",
                ]
                for x in load
            ],
        ),
    ]
    return "\n\n".join(parts) + "\n"
