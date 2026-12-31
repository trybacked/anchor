"""Build an ontology on your machine with the engine library. No server, no Docker.

    pip install "./packages/engine[pdf]"
    python examples/local_engine.py

Without a model the engine works deterministically: it reads the schema, checks
joins against the data and picks up the glossary lines of the policy document.
To let a model write the definitions, read the document and propose metrics:

    export ANTHROPIC_API_KEY=...          # or OPENAI_API_KEY
    export ANCHOR_LLM_MODEL=<model id>    # any chat model of that provider
    python examples/local_engine.py "What is our net revenue?"
"""

import sqlite3
import sys
import tempfile
from pathlib import Path

import anchor_engine as anchor

STORE = Path(__file__).parent / "store"


def main() -> None:
    question = sys.argv[1] if len(sys.argv) > 1 else None
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "store.db"
        database = sqlite3.connect(path)
        database.executescript((STORE / "sqlite.sql").read_text(encoding="utf8"))
        database.close()

        # Reads ANCHOR_LLM_* and ANCHOR_EMBEDDING_*; empty when nothing is configured.
        models = anchor.ModelSettings.from_env().build()
        source = anchor.SqliteSource(path)
        result = anchor.build(
            database=source,
            documents=[anchor.Document.from_path(STORE / "policy.pdf")],
            chat=models.chat,
            embedder=models.embedder,
            options=anchor.BuildOptions(instructions="Amounts are in euros."),
        )
        ontology = result.ontology
        print(
            f"Built in {result.mode} mode: {len(ontology.terms)} terms, "
            f"{len(ontology.relationships)} relationships, {len(ontology.metrics)} metrics, "
            f"{len(ontology.rules)} rules."
        )
        for term in ontology.terms:
            cited = f"  [{term.evidence[0].source}]" if term.evidence else ""
            print(f"  {term.name}: {term.description}{cited}")
        for metric in ontology.metrics:
            state = "verified SQL" if metric.verified else "formula only"
            print(f"  metric {metric.name} ({state}): {metric.formula or metric.description}")
        for warning in result.warnings:
            print(f"  warning: {warning}")

        if question and models.chat is not None:
            reply = anchor.answer(
                question,
                ontology=ontology,
                chat=models.chat,
                database=source,
                index=anchor.SearchIndex(ontology, result.embeddings),
                embedder=models.embedder,
            )
            print(f"\n{question}\n{reply.answer}\n{reply.sql or ''}")
        elif question:
            print("\nSet ANCHOR_LLM_MODEL and a provider key to ask questions.")
        models.close()

    out = Path("store.ontology.yaml")
    out.write_bytes(result.document)
    print(f"\nWrote {out} (sha256 {result.digest[:12]}…)")


if __name__ == "__main__":
    main()
