"""The local command line: build, inspect and search without a server or a model."""

import json

from anchor_engine import from_yaml
from anchor_engine.cli import main
from support.store import POLICY, create_sqlite


def run(capsys, *argv: str) -> tuple[int, object, str]:
    code = main(list(argv))
    captured = capsys.readouterr()
    return code, json.loads(captured.out) if captured.out.strip() else None, captured.err


def test_build_inspect_search_and_parse(tmp_path, capsys, monkeypatch):
    database = create_sqlite(tmp_path / "store.db")
    documents = tmp_path / "docs"
    documents.mkdir()
    (documents / "policy.md").write_text(POLICY, encoding="utf8")
    (documents / "ignored.bin").write_bytes(b"\x00\x01")
    out = tmp_path / "ontology.yaml"

    code, summary, log = run(
        capsys,
        "build",
        "--database",
        str(database),
        "--documents",
        str(documents),
        "--out",
        str(out),
    )
    assert code == 0 and "ingesting: catalog" in log
    assert summary["mode"] == "deterministic" and summary["tables"] == 6 and summary["terms"] == 6
    assert summary["usage"] == {"requests": 0, "input_tokens": 0, "output_tokens": 0}
    ontology = from_yaml(out.read_bytes())
    assert ontology.sources[1].name == "policy.md" and len(ontology.sources) == 2

    code, _, log = run(capsys, "build", "--database", str(database), "--out", str(out))
    assert code == 1 and "already exists" in log
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{database}")
    code, summary, _ = run(
        capsys, "build", "--out", str(out), "--force", "--no-samples", "--name", "Shop"
    )
    assert code == 0 and summary["terms"] == 6
    rebuilt = from_yaml(out.read_bytes())
    assert rebuilt.name == "Shop"
    assert all(
        not c.profile.examples for t in rebuilt.catalog.tables for c in t.columns if c.profile
    )

    code, report, _ = run(capsys, "inspect", str(out))
    assert (
        code == 0
        and report["valid"]
        and report["tables"] == 6
        and "order: Order" in report["terms"]
    )
    code, hits, _ = run(capsys, "search", str(out), "customers", "--limit", "2")
    assert code == 0 and hits[0] == {
        "kind": "term",
        "id": "customer",
        "name": "Customer",
        "score": 1.0,
    }
    code, parsed, _ = run(capsys, "parse", str(documents / "policy.md"))
    assert code == 0 and parsed["media_type"] == "text/markdown" and len(parsed["sections"]) == 3


def test_errors_are_short_and_never_tracebacks(tmp_path, capsys):
    code, _, log = run(capsys, "build", "--out", str(tmp_path / "o.yaml"))
    assert code == 1 and log.strip() == "error: Provide a database source, documents or both."
    code, _, log = run(
        capsys,
        "build",
        "--mode",
        "llm",
        "--documents",
        str(tmp_path),
        "--out",
        str(tmp_path / "o.yaml"),
    )
    assert code == 1 and "Configure a model provider first." in log
    code, _, log = run(
        capsys, "build", "--documents", str(tmp_path / "absent"), "--out", str(tmp_path / "o.yaml")
    )
    assert code == 1 and "No such file or directory" in log
    broken = tmp_path / "broken.yaml"
    broken.write_text("format: something-else\n")
    code, _, log = run(capsys, "inspect", str(broken))
    assert code == 1 and "Unsupported ontology format" in log
    code, _, log = run(capsys, "ask", str(broken), "anything")
    assert code == 1 and "Traceback" not in log
    code, _, log = run(capsys, "models", "--provider", "openai")
    assert code == 1 and "requires an API key" in log
