"""Acceptance check against a real model provider. Costs money; never run by the test suite.

    export ANTHROPIC_API_KEY=...      # or OPENAI_API_KEY
    export ANCHOR_LLM_MODEL=<model id>
    python tests/acceptance.py --live

Builds an ontology from the synthetic store and its policy PDF with the configured model,
then checks what a working provider integration must deliver. See docs/acceptance.md.
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

import anchor_engine as anchor

STORE = Path(__file__).resolve().parents[1] / "examples" / "store"
QUESTION = "What is net revenue for completed orders after refunds?"
EXPECTED = 140


def checks(
    models: anchor.Models, database: anchor.SqliteSource
) -> list[tuple[str, Callable[[], object]]]:
    """The acceptance steps, in order. Each returns a short description or raises."""
    state: dict[str, anchor.BuildResult] = {}

    def build() -> str:
        result = anchor.build(
            database=database,
            documents=[anchor.Document.from_path(STORE / "policy.pdf")],
            chat=models.chat,
            embedder=models.embedder,
            options=anchor.BuildOptions(mode="llm", instructions="Amounts are in euros."),
        )
        state["result"] = result
        return f"{result.usage.requests} requests, {len(result.warnings)} warnings"

    def described() -> str:
        terms = [t for t in state["result"].ontology.terms if t.tables]
        blank = [t.id for t in terms if not t.description.strip() or t.origin == "schema"]
        assert state["result"].mode == "llm", "the build did not use the model"
        assert len(terms) == 6 and not blank, f"terms without a written description: {blank}"
        return f"{len(terms)} terms described"

    def grounded() -> str:
        ontology = state["result"].ontology
        cited = [e for t in ontology.terms for e in t.evidence]
        cited += [e for m in ontology.metrics for e in m.evidence]
        cited += [e for r in ontology.rules for e in r.evidence]
        assert cited, "nothing was taken from the policy document"
        assert all(e.verified and e.source == "doc.policy" for e in cited), "unverified evidence"
        return f"{len(cited)} quotes found in the PDF"

    def metrics() -> str:
        verified = [m for m in state["result"].ontology.metrics if m.sql and m.verified]
        assert verified, "no metric has SQL that compiled"
        return f"{len(verified)} metrics with verified SQL"

    def answered() -> str:
        result = state["result"]
        reply = anchor.answer(
            QUESTION,
            ontology=result.ontology,
            chat=models.chat,
            database=database,
            index=anchor.SearchIndex(result.ontology, result.embeddings),
            embedder=models.embedder,
        )
        numbers = {float(n) for n in re.findall(r"\d+(?:\.\d+)?", reply.answer.replace(",", ""))}
        numbers |= {float(c) for row in reply.rows for c in row.values() if _number(c)}
        assert EXPECTED in numbers, f"expected {EXPECTED} in the answer"
        return f"answered {EXPECTED} with {'SQL' if reply.sql else 'definitions only'}"

    return [
        ("build with the model", build),
        ("every table has a written definition", described),
        ("definitions are grounded in the PDF", grounded),
        ("metrics have verified SQL", metrics),
        ("the question has the known answer", answered),
    ]


def _number(value: object) -> bool:
    try:
        float(str(value))
    except ValueError:
        return False
    return True


def run(models: anchor.Models, out: Callable[[str], None] = print) -> bool:
    """Run every check, reporting each. True when all pass."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "store.db"
        connection = sqlite3.connect(path)
        connection.executescript((STORE / "sqlite.sql").read_text(encoding="utf8"))
        connection.close()
        for name, check in checks(models, anchor.SqliteSource(path)):
            try:
                out(f"ok    {name}: {check()}")
            except (AssertionError, anchor.EngineError) as error:
                # Engine messages are safe to print; provider details stay in error.detail.
                out(f"FAIL  {name}: {error}")
                return False
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--live", action="store_true", help="Call the configured provider")
    args = parser.parse_args(argv)
    settings = anchor.ModelSettings.from_env()
    if not args.live:
        print("Dry run. Pass --live to call the provider configured by ANCHOR_LLM_MODEL.")
        print(f"Configured: {settings.describe()}")
        return 0
    if settings.chat is None:
        print("Set ANCHOR_LLM_MODEL and a provider key first.", file=sys.stderr)
        return 2
    try:
        offered = anchor.available_models(
            settings.chat.provider,
            api_key=settings.chat.api_key.get_secret_value() if settings.chat.api_key else None,
            base_url=settings.chat.base_url,
        )
        print(f"ok    the key is accepted: {len(offered)} models offered")
    except anchor.EngineError as error:
        print(f"FAIL  the key is accepted: {error}")
        return 1
    models = settings.build()
    try:
        return 0 if run(models) else 1
    finally:
        models.close()


if __name__ == "__main__":
    raise SystemExit(main())
