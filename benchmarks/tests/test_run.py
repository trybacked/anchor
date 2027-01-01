"""A whole run with a model that is a script: from the questions to the verdicts."""

import json
import os
import subprocess
import sys
import threading

import pytest

from anchor_bench.analysis import tally
from anchor_bench.bench import Bench
from anchor_bench.organizations import load_all
from anchor_bench.provider import Provider
from anchor_bench.rebuild import rebuild, same
from anchor_bench.runner import Budget, work_all
from anchor_bench.scoring import Grader, score
from anchor_bench.seats import Journal, Room, SeatBook, serve
from anchor_bench.sessions import Library, plan, seat
from anchor_engine.testing import ScriptedChat

pytestmark = pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0, reason="PostgreSQL does not run as root"
)
ROUND = "third"


@pytest.fixture(scope="module")
def bench(tmp_path_factory):
    with Bench(tmp_path_factory.mktemp("bench")) as bench:
        yield bench


@pytest.fixture
def run(bench, tmp_path):
    """Two agents, one with the documents and one with Anchor, about one company."""
    with Provider() as provider:
        library = Library(bench, provider)
        room = Room(SeatBook(tmp_path / "seats"), library, Journal(tmp_path / "journal"))
        server = serve(room, 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        (session,) = plan(ROUND, "small", ["software"])
        seats = {
            arm: seat(
                tmp_path / "desks", tmp_path, library, session, arm, "script", server.server_port
            )
            for arm in ("context", "anchor")
        }
        yield tmp_path, room, seats
        server.shutdown()


def answers(placed, wrong=()):
    """The reference answers as an agent would send them, with some made wrong."""
    references = {o.id: o.references() for o in load_all(ROUND)}
    lines = []
    for public, (company, question) in placed.questions.items():
        reference = references[company][question]
        if public in wrong:
            lines.append({"question": public, "status": "not_defined"})
        elif reference.kind == "text":
            lines.append({"question": public, "status": "answered", "answer": reference.texts[0]})
        else:
            lines.append({"question": public, "status": "answered", "sql": reference.sql[0]})
    return "\n".join(map(json.dumps, lines))


def test_a_model_behind_an_api_works_in_a_seat(run, bench):
    path, room, seats = run
    context, anchor = seats["context"], seats["anchor"]

    def model(request):
        mine = anchor if "get_context" in request.prompt.split("## How to answer")[0] else context
        if ": received" in request.prompt:
            return {"calls": [], "finished": True}
        looked_up = "$ ./tool get_overview" in request.prompt
        if mine is anchor and not looked_up:
            return {"calls": [{"tool": "get_overview", "argument": "{}"}], "finished": False}
        wrong = ("q01", "q02") if mine is context else ()
        return {"calls": [{"tool": "submit", "argument": answers(mine, wrong)}], "finished": False}

    tasks = [
        (placed, (path / "desks" / placed.token / "TASK.md").read_text(encoding="utf-8"))
        for placed in seats.values()
    ]
    budget = Budget(10_000_000)
    ended = work_all(tasks, room, ScriptedChat(model), budget, parallel=2)
    assert set(ended.values()) == {"finished"} and budget.used > 0

    grader = Grader({o.id: o for o in load_all(ROUND)}, bench.database)
    scored, efforts = score(path, grader)
    found = {arm: tally([s for s in scored if s.arm == arm]) for arm in seats}
    assert (found["anchor"].right, found["anchor"].total) == (16, 16)
    assert (found["context"].right, found["context"].abstained) == (14, 2)
    read = {effort.arm: effort for effort in efforts}
    assert read["anchor"].knowledge_calls == 1 and read["anchor"].knowledge > 10_000
    assert read["context"].knowledge == 0 and read["context"].prompt > read["anchor"].prompt


def test_a_run_stops_when_its_tokens_are_used_up(run):
    _, room, seats = run
    chat = ScriptedChat(
        lambda request: {"calls": [{"tool": "sql", "argument": "SELECT 1"}], "finished": False}
    )
    ended = work_all([(seats["context"], "task")], room, chat, Budget(2_000), parallel=1)
    assert list(ended.values()) == ["token budget used up"]


def test_an_agent_with_a_shell_uses_the_program_in_its_seat(run):
    path, _, seats = run
    desk = path / "desks" / seats["anchor"].token
    assert (desk / "tool.cmd").exists()

    def tool(*arguments, **options):
        command = [sys.executable, "tool", *arguments]
        return subprocess.run(command, cwd=desk, capture_output=True, text=True, **options)

    assert "210" in tool("sql", "SELECT count(*) FROM accounts").stdout
    assert "MEASURES" in tool("get_overview", "{}").stdout
    for attempt in ("DELETE FROM accounts", "DROP TABLE accounts", "SELECT nothing"):
        refused = tool("sql", attempt)
        assert refused.returncode != 0 and "Error" in refused.stderr
    assert "No such tool" in tool("search_documents", '{"pattern": "seat"}').stderr
    sent = tool("submit", input='{"question": "q99", "status": "not_defined"}\nnonsense')
    assert sent.stdout.count("Not received") == 2


def test_a_published_ontology_can_be_built_again_without_a_key(bench):
    result = rebuild(bench, "software")
    assert same(result, "software") and not result.warnings
