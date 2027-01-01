"""``anchor-engine``: build and query an ontology locally, without a server.

Credentials never travel as arguments. The database URL is read from
``DATABASE_URL`` and model keys from the environment (see ``ModelSettings.from_env``).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import __version__
from .ask import Answer, AskOptions, ask
from .documents import EXTENSIONS, Document, parse
from .errors import ConfigurationError, EngineError
from .llm import Models, ModelSettings, available_models, infer_provider
from .ontology import check, from_yaml
from .pipeline import BuildOptions, build
from .retrieval import Embeddings, SearchIndex, look_up, overview
from .retrieval.lookup import DEFAULT_BUDGET
from .retrieval.overview import DEFAULT_OVERVIEW
from .retrieval.passages import from_bytes, to_bytes
from .sources import DataSource, ProfileOptions, connect


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="anchor-engine",
        description="Build and query business ontologies from databases and documents.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)

    def models(command: argparse.ArgumentParser) -> None:
        command.add_argument("--provider", choices=("openai", "anthropic", "openai-compatible"))
        command.add_argument("--model", help="Chat model id. Overrides ANCHOR_LLM_MODEL.")

    def database(command: argparse.ArgumentParser) -> None:
        command.add_argument(
            "--database",
            help="SQLite path or sqlite:/// URL. For PostgreSQL set DATABASE_URL instead.",
        )

    build_command = commands.add_parser("build", help="Build an ontology")
    database(build_command)
    models(build_command)
    build_command.add_argument(
        "--documents", nargs="*", default=[], metavar="PATH", help="Files or directories"
    )
    build_command.add_argument("--mode", choices=("auto", "deterministic", "llm"), default="auto")
    build_command.add_argument("--out", default="ontology.yaml")
    build_command.add_argument("--force", action="store_true", help="Overwrite --out")
    build_command.add_argument("--name", default="")
    build_command.add_argument("--instructions", default="", help="Business context for the model")
    build_command.add_argument("--language", help="Language for names and definitions")
    build_command.add_argument(
        "--no-samples", action="store_true", help="Keep data values out of prompts and output"
    )

    ask_command = commands.add_parser("ask", help="Answer a question from an ontology")
    ask_command.add_argument("ontology")
    ask_command.add_argument("question")
    database(ask_command)
    models(ask_command)
    ask_command.add_argument("--show-sql", action="store_true")
    ask_command.add_argument("--show-rows", action="store_true")

    overview_command = commands.add_parser(
        "overview", help="Show an ontology at a glance, as an agent reads it"
    )
    overview_command.add_argument("ontology")
    overview_command.add_argument(
        "--budget", type=int, default=DEFAULT_OVERVIEW, help="Longest text, in characters"
    )

    context_command = commands.add_parser(
        "context", help="Show what an agent needs to know for a question"
    )
    context_command.add_argument("ontology")
    context_command.add_argument("question")
    context_command.add_argument(
        "--budget", type=int, default=DEFAULT_BUDGET, help="Longest text, in characters"
    )

    search_command = commands.add_parser("search", help="Search terms and metrics")
    search_command.add_argument("ontology")
    search_command.add_argument("query")
    search_command.add_argument("--limit", type=int, default=10)

    commands.add_parser("inspect", help="Summarize and validate an ontology").add_argument(
        "ontology"
    )
    commands.add_parser("parse", help="Show the text extracted from a document").add_argument(
        "file"
    )
    models(commands.add_parser("models", help="List models available to the configured key"))
    return parser


def _settings(args: argparse.Namespace) -> ModelSettings:
    env = dict(os.environ)
    if getattr(args, "model", None):
        env["ANCHOR_LLM_MODEL"] = args.model
    if getattr(args, "provider", None):
        env["ANCHOR_LLM_PROVIDER"] = args.provider
    return ModelSettings.from_env(env)


def _source(args: argparse.Namespace) -> DataSource | None:
    url = args.database or os.environ.get("DATABASE_URL")
    return connect(url) if url else None


def _documents(paths: Sequence[str]) -> list[Document]:
    files: list[Path] = []
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            files += sorted(
                p for p in path.rglob("*") if p.is_file() and p.suffix.lower() in EXTENSIONS
            )
        elif path.is_file():
            files.append(path)
        else:
            raise ConfigurationError(f"No such file or directory: {raw}")
    return [Document.from_path(file) for file in files]


def _emit(value: Any) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False))


def _note(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _load(path: str) -> SearchIndex:
    """The ontology with the vectors and passages that were written next to it."""
    file = Path(path)
    vectors, passages = file.with_suffix(".vectors"), file.with_suffix(".passages")
    return SearchIndex(
        from_yaml(file.read_bytes()),
        Embeddings.from_bytes(vectors.read_bytes()) if vectors.is_file() else None,
        from_bytes(passages.read_bytes()) if passages.is_file() else (),
    )


def _build(args: argparse.Namespace) -> int:
    out = Path(args.out)
    if out.exists() and not args.force:
        raise ConfigurationError(f"{out} already exists. Pass --force to overwrite it.")
    models = _settings(args).build() if args.mode != "deterministic" else Models()
    source = _source(args)
    last = ""

    def progress(stage: str, step: str, completed: int, total: int) -> None:
        nonlocal last
        line = f"{stage}: {step} {completed}/{total}"
        if line != last and (completed in (0, total) or completed % 5 == 0):
            last = line
            _note(line)

    try:
        result = build(
            database=source,
            documents=_documents(args.documents),
            options=BuildOptions(
                mode=args.mode,
                name=args.name,
                instructions=args.instructions,
                language=args.language,
                profile=ProfileOptions(examples=0) if args.no_samples else ProfileOptions(),
            ),
            chat=models.chat,
            embedder=models.embedder,
            progress=progress,
        )
    finally:
        models.close()
    out.write_bytes(result.document)
    if result.embeddings is not None:
        out.with_suffix(".vectors").write_bytes(result.embeddings.to_bytes())
    if result.passages:
        out.with_suffix(".passages").write_bytes(to_bytes(result.passages))
    for warning in result.warnings:
        _note(f"warning: {warning}")
    ontology = result.ontology
    _emit(
        {
            "output": str(out),
            "digest": result.digest,
            "mode": result.mode,
            "tables": len(ontology.catalog.tables),
            "terms": len(ontology.terms),
            "relationships": len(ontology.relationships),
            "metrics": len(ontology.metrics),
            "rules": len(ontology.rules),
            "usage": result.usage.as_dict(),
        }
    )
    return 0


def _ask(args: argparse.Namespace) -> int:
    index = _load(args.ontology)
    models = _settings(args).build()
    try:
        for event in ask(
            args.question,
            ontology=index.ontology,
            chat=models.chat,
            database=_source(args),
            index=index,
            embedder=models.embedder,
            options=AskOptions(),
        ):
            if not isinstance(event, Answer):
                _note(event.stage)
                continue
            output: dict[str, Any] = {"answer": event.answer, "terms": event.terms}
            if args.show_sql:
                output["sql"] = event.sql
            if args.show_rows:
                output["rows"] = event.rows
            _emit(output)
    finally:
        models.close()
    return 0


def _overview(args: argparse.Namespace) -> int:
    print(overview(_load(args.ontology).ontology, budget=args.budget).text)
    return 0


def _context(args: argparse.Namespace) -> int:
    index = _load(args.ontology)
    models = ModelSettings.from_env(os.environ).build() if index.embeddings else Models()
    try:
        found = look_up(
            args.question,
            ontology=index.ontology,
            index=index,
            embedder=models.embedder,
            budget=args.budget,
        )
    finally:
        models.close()
    print(found.text)
    return 0


def _search(args: argparse.Namespace) -> int:
    index = _load(args.ontology)
    ontology = index.ontology
    models = ModelSettings.from_env(os.environ).build() if index.embeddings else Models()
    try:
        hits = index.search(args.query, limit=args.limit, embedder=models.embedder)
    finally:
        models.close()
    names = {f"term:{t.id}": t.name for t in ontology.terms}
    names.update({f"metric:{m.id}": m.name for m in ontology.metrics})
    _emit(
        [
            {"kind": h.kind, "id": h.id, "name": names[h.key], "score": round(h.score, 4)}
            for h in hits
        ]
    )
    return 0


def _inspect(args: argparse.Namespace) -> int:
    index = _load(args.ontology)
    ontology = index.ontology
    check(ontology)
    _emit(
        {
            "format": ontology.format,
            "name": ontology.name,
            "generated_at": ontology.generated_at,
            "generator": ontology.generator.model_dump(exclude_none=True),
            "sources": [f"{s.kind}: {s.name}" for s in ontology.sources],
            "tables": len(ontology.catalog.tables),
            "foreign_keys": len(ontology.catalog.foreign_keys),
            "terms": [f"{t.id}: {t.name}" for t in ontology.terms],
            "relationships": len(ontology.relationships),
            "metrics": [f"{m.id}: {m.name}" for m in ontology.metrics],
            "rules": len(ontology.rules),
            "passages": len(index.passages),
            "embeddings": index.embeddings.model if index.embeddings else None,
            "valid": True,
        }
    )
    return 0


def _parse(args: argparse.Namespace) -> int:
    document = parse(Document.from_path(args.file))
    _emit(
        {
            "name": document.name,
            "media_type": document.media_type,
            "pages": document.pages,
            "characters": document.chars,
            "needs_vision": document.needs_vision,
            "sections": [
                {"title": s.title, "page": s.page, "text": s.text[:400]} for s in document.sections
            ],
        }
    )
    return 0


def _models(args: argparse.Namespace) -> int:
    """List the models a key can use. Works before a model has been chosen."""
    env = os.environ
    provider = args.provider or env.get("ANCHOR_LLM_PROVIDER")
    if not provider and env.get("ANCHOR_LLM_BASE_URL"):
        provider = "openai-compatible"
    if not provider:
        named = args.model or env.get("ANCHOR_LLM_MODEL") or ""
        provider = infer_provider(named) or (
            "anthropic" if env.get("ANTHROPIC_API_KEY") else "openai"
        )
    native = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}
    models = available_models(
        provider,  # type: ignore[arg-type]
        api_key=env.get("ANCHOR_LLM_API_KEY") or env.get(native.get(provider, "")) or None,
        base_url=env.get("ANCHOR_LLM_BASE_URL") or None,
        api_version=env.get("ANCHOR_ANTHROPIC_VERSION") or None,
    )
    _emit([model.id for model in models])
    return 0


_COMMANDS = {
    "build": _build,
    "ask": _ask,
    "overview": _overview,
    "context": _context,
    "search": _search,
    "inspect": _inspect,
    "parse": _parse,
    "models": _models,
}


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _COMMANDS[args.command](args)
    except EngineError as error:
        _note(f"error: {error}")
        for issue in getattr(error, "issues", [])[:20]:
            _note(f"  - {issue}")
    except OSError as error:
        _note(f"error: {error.strerror or 'file operation failed'}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
