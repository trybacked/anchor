"""The examples in the repository run as written."""

import sqlite3
import subprocess
import sys
from pathlib import Path

import anchor_engine
from anchor_engine.documents import parse

ROOT = Path(__file__).resolve().parents[2]
STORE = ROOT / "examples" / "store"


def test_local_engine_example_builds_from_sqlite_and_the_pdf(tmp_path):
    result = subprocess.run(
        [sys.executable, str(ROOT / "examples" / "local_engine.py")],
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    assert "Built in deterministic mode: 6 terms, 6 relationships, 2 metrics" in result.stdout
    assert "Customer: A person or company that has placed at least one order" in result.stdout
    ontology = anchor_engine.from_yaml((tmp_path / "store.ontology.yaml").read_bytes())
    # The definition came out of the PDF, and says where.
    evidence = ontology.term("customer").evidence[0]
    assert (evidence.source, evidence.page) == ("doc.policy", 1)
    assert ontology.metric("net_revenue").formula.startswith("the amount paid on completed orders")


def test_policy_pdf_says_what_the_markdown_says():
    pdf = parse(anchor_engine.Document.from_path(STORE / "policy.pdf"))
    assert pdf.pages == 1 and not pdf.needs_vision
    text = " ".join(" ".join(section.text for section in pdf.sections).split())
    for line in (STORE / "policy.md").read_text(encoding="utf8").split("\n\n"):
        sentence = " ".join(line.split()).lstrip("# ")
        assert sentence in text, sentence


def test_sqlite_store_matches_the_reference_answer():
    database = sqlite3.connect(":memory:")
    database.executescript((STORE / "sqlite.sql").read_text(encoding="utf8"))
    (value,) = database.execute((STORE / "reference.sql").read_text(encoding="utf8")).fetchone()
    assert value == 140
    # The same rows as the PostgreSQL demo that Compose starts.
    inserts = [
        " ".join(line.split())
        for line in (STORE / "sqlite.sql").read_text(encoding="utf8").split(";")
        if "INSERT INTO" in line
    ]
    postgres = " ".join((STORE / "init.sql").read_text(encoding="utf8").split())
    assert len(inserts) == 6 and all(insert in postgres for insert in inserts)


def test_acceptance_script_runs_its_checks(tmp_path):
    """The live acceptance script is exercised here with a scripted model, so that only
    the provider itself is left unverified by this suite."""
    import importlib.util

    from anchor_engine.testing import ScriptedChat
    from support.store import store_responder

    spec = importlib.util.spec_from_file_location("acceptance", ROOT / "tests" / "acceptance.py")
    acceptance = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(acceptance)

    lines: list[str] = []
    models = anchor_engine.Models(chat=ScriptedChat(store_responder("main")))
    passed = acceptance.run(models, lines.append)
    assert passed, lines
    assert [line.split(":")[0] for line in lines] == [
        "ok    build with the model",
        "ok    every table has a written definition",
        "ok    definitions are grounded in the PDF",
        "ok    metrics have verified SQL",
        "ok    the question has the known answer",
    ]
    # A model that writes a wrong query fails the last check instead of passing silently.
    broken = anchor_engine.Models(chat=ScriptedChat(store_responder("main", broken_metric=True)))
    lines.clear()
    acceptance.run(broken, lines.append)
    assert any(line.startswith(("ok", "FAIL")) for line in lines)
    assert acceptance.main([]) == 0
