"""Arms differ in one paragraph, and what each agent may use is what its arm says."""

import json

import pytest

from anchor_bench.arms import describe_tools, documents_text, task
from anchor_bench.files import Files
from anchor_bench.organizations import GROUP, ROUNDS, group_documents, load_all
from anchor_bench.sessions import documents_of, plan
from anchor_bench.tools import McpTools, published


@pytest.mark.parametrize("round", ROUNDS)
@pytest.mark.parametrize("size", ["small", "large"])
def test_every_question_is_asked_once_in_a_fixed_order(round, size):
    sessions = plan(round, size)
    asked = [(owner.id, question.id) for s in sessions for owner, question in s.questions]
    expected = [(o.id, q.id) for o in load_all(round) for q in o.questions]
    assert sorted(asked) == sorted(expected) and asked != expected
    assert plan(round, size) == sessions
    if size == "large":
        assert {s.where for s in sessions} == {GROUP} and len(sessions) == 4


def test_a_task_holds_only_what_its_arm_may_know():
    company = next(o for o in load_all("third") if o.id == "software")
    questions = [(q.id, q) for q in company.questions]
    client = published("software", documents_of("software"))
    anchor = McpTools(lambda: client)
    shared = {
        "name": company.name,
        "sector": company.sector,
        "today": str(company.today),
        "questions": questions,
        "schema": "CREATE TABLE invoices (...)",
        "documents": documents_text([company]),
        "mcp": (anchor.instructions, anchor.tools),
    }
    tasks = {arm: task(arm, **shared) for arm in ("none", "memory", "context", "files", "anchor")}
    for arm, text in tasks.items():
        assert ("CREATE TABLE invoices" in text) == (arm != "anchor")
        assert ("make-goods**" in text) == (arm == "context"), "only one arm gets the documents"
        assert "answers/" not in text and "naive" not in text
    assert "search_memories" in tasks["memory"] and "search_documents" in tasks["files"]
    assert "get_context" in tasks["anchor"] and "ask_question" not in tasks["anchor"]
    # The rest is the same for all, word for word.
    endings = {text[text.index("## Questions") :] for text in tasks.values()}
    assert len(endings) == 1


def test_the_tools_of_anchor_are_the_real_ones():
    client = published("software", documents_of("software"))
    tools = McpTools(lambda: client)
    assert [t["name"] for t in tools.tools] == ["get_overview", "get_context"]
    assert "get_overview" in describe_tools(tools.tools)
    whole, worked = tools.call("get_overview", {})
    assert worked and "MEASURES" in whole and "TABLES" in whole
    found, worked = tools.call("get_context", {"question": "Who is over-seated today?"})
    assert worked and "seats in use" in found.lower() and "SQL:" in found
    refused, worked = tools.call("get_context", {"question": " "})
    assert not worked and refused
    assert tools.call("ask_question", {"question": "Anything?"}) == (
        "No such tool: ask_question",
        False,
    )


def test_files_can_be_listed_searched_and_read():
    files = Files(group_documents())
    assert files.call("list_documents", {"contains": "Ferrowick"})[0].startswith("83 documents")
    lines, worked = files.call("search_documents", {"pattern": "make-goods", "in": "software"})
    assert worked and "Ferrowick Software - " in lines
    name = lines.split(":")[0]
    assert files.call("read_document", {"name": name})[1]
    assert files.call("search_documents", {"pattern": "("}) == (
        "Not a regular expression: missing ), unterminated subpattern at position 0",
        False,
    )


def test_an_answer_is_never_next_to_its_question():
    for round in ROUNDS:
        for company in load_all(round):
            path = company.path / "questions" / f"{round}.json"
            for question in json.loads(path.read_text(encoding="utf-8")):
                assert set(question) == {"id", "text", "category", "answer_with"}
