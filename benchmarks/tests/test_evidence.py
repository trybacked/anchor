"""What the documents say about the results is what the evidence says."""

import re
from pathlib import Path

import pytest

from anchor_bench import report
from anchor_bench.__main__ import RESULTS
from anchor_bench.analysis import Run, compare_arms, tally

ROUNDS = {"first": 992, "first-group": 384, "second": 768, "third": 512}


def right(run: Run, arm: str, **only: str) -> str:
    mine = [
        a
        for a in run.answers
        if a.arm == arm and all(getattr(a, name) == value for name, value in only.items())
    ]
    found = tally(mine)
    return f"{found.right}/{found.total}"


@pytest.mark.parametrize(("name", "answers"), ROUNDS.items())
def test_every_session_answered_every_question(name, answers):
    run = report.published(name)
    assert len(run.answers) == answers
    assert not [a for a in run.answers if a.outcome == "missing"]


def test_the_results_page_is_what_the_evidence_gives():
    assert RESULTS.read_text(encoding="utf-8") == report.results()


def test_the_headline_numbers():
    first, group = report.published("first"), report.published("first-group")
    second, third = report.published("second"), report.published("third")
    assert [right(first, arm) for arm in ("none", "context", "memory", "anchor")] == [
        "104/248",
        "236/248",
        "241/248",
        "237/248",
    ]
    # The version this work started from was worse than its opponents in a group.
    assert [right(group, arm) for arm in ("context", "memory", "anchor")] == [
        "123/128",
        "123/128",
        "117/128",
    ]
    large = second.only(lambda x: x.group == "large")
    both = Run([*large.answers, *third.answers], [])
    assert [right(both, arm) for arm in ("files", "anchor", "memory")] == [
        "253/256",
        "248/256",
        "239/256",
    ]
    assert right(both, "anchor", model="haiku") == "122/128"
    assert right(both, "memory", model="haiku") == "112/128"
    assert right(third, "context", category="everyday") == "0/64"
    (memory,) = compare_arms(both.answers, "anchor", ["memory"])
    assert memory.paired.only_first == 12 and memory.paired.only_second == 3


def test_numbers_quoted_in_the_readme_come_from_the_results():
    page = RESULTS.read_text(encoding="utf-8")
    readme = (Path(RESULTS).parent / "README.md").read_text(encoding="utf-8")
    quoted = set(re.findall(r"\b\d+/\d{3}\b", readme))
    assert quoted, "the page should show its numbers"
    assert not [number for number in quoted if number not in page]
