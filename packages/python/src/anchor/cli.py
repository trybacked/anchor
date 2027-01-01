"""``anchor``: manage a workspace from the terminal.

Secrets never travel as arguments. The workspace key, the database URL and model
provider keys are read from the environment, and output that would reveal one of
them is withheld.
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import sys
from collections.abc import Sequence
from typing import Any, NoReturn

from pydantic import BaseModel

from .client import Anchor
from .errors import AnchorError, APIError, ConfigurationError
from .models import Answer, Build

_SECRETS = (
    "ANCHOR_API_KEY",
    "DATABASE_URL",
    "ANCHOR_IDEMPOTENCY_KEY",
    "ANCHOR_LLM_API_KEY",
    "ANCHOR_EMBEDDING_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
)
_PROVIDER_KEYS = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
_PAGED = ("sources", "documents", "builds", "terms", "relationships", "metrics", "rules")
_BY_ID = ("source", "remove-source", "document", "remove-document", "cancel", "get")


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(2, "Invalid arguments. See --help; use environment variables for secrets.\n")


_HELP = {
    "ontology": "Print the published ontology as JSON",
    "readiness": "Show whether an ontology is published",
    "status": "Show a build (default: the published one)",
    "source": "Show a registered source",
    "remove-source": "Delete a source with its builds",
    "document": "Show an uploaded document",
    "remove-document": "Delete an uploaded document",
    "cancel": "Cancel a running build",
    "get": "Show a term with its attributes and metrics",
    "sources": "List registered sources",
    "documents": "List uploaded documents",
    "builds": "List builds, newest first",
    "terms": "List business terms",
    "relationships": "List relationships between terms",
    "metrics": "List metrics and their verified SQL",
    "rules": "List business rules",
    "overview": "Show the ontology at a glance, as an agent reads it",
    "context": "Show what an agent needs to know for a question",
    "search": "Find the terms that match a phrase",
    "ask": "Answer a question from the published ontology",
    "stream": "Answer a question, printing progress as it happens",
    "export": "Save the published ontology as checksummed YAML",
}


def _parser() -> Parser:
    parser = Parser(
        prog="anchor",
        description=(
            "Command line for an Anchor workspace. "
            "Reads ANCHOR_API_KEY and ANCHOR_BASE_URL from the environment."
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def add(name: str, help: str | None = None, **kwargs: Any) -> argparse.ArgumentParser:
        text = help or _HELP[name]
        return commands.add_parser(name, help=text, description=kwargs.pop("description", text))

    add("connect", "Register DATABASE_URL from the environment")
    add("doctor", "Check authenticated API access and readiness")

    upload = add("upload", "Upload documents to learn from")
    upload.add_argument("files", nargs="+", metavar="FILE")

    models = add(
        "models",
        "Show, set or reset the models this workspace uses",
        description=(
            "Choose the model that writes ontologies and answers questions. Provider keys "
            "are read from ANCHOR_LLM_API_KEY, or OPENAI_API_KEY / ANTHROPIC_API_KEY; the "
            "embedding key from ANCHOR_EMBEDDING_API_KEY. Keys are never accepted as arguments. "
            "`available --provider NAME` lists what a key can use before anything is saved; "
            "`set` checks the key and the model id before saving."
        ),
    )
    models.add_argument(
        "action", nargs="?", choices=("show", "set", "reset", "available"), default="show"
    )
    models.add_argument("--provider", choices=("openai", "anthropic", "openai-compatible"))
    models.add_argument("--model", help="Chat model id")
    models.add_argument("--base-url", help="Endpoint for openai-compatible providers")
    models.add_argument("--effort", help="Reasoning effort, for example low or high")
    models.add_argument("--embedding-model", help="Enables semantic search")
    models.add_argument("--embedding-provider", choices=("openai", "openai-compatible"))
    models.add_argument("--embedding-base-url")
    models.add_argument(
        "--no-verify",
        action="store_true",
        help="Save without checking the key and the model id with the provider",
    )

    build = add("build", "Build from the source, the documents or both")
    build.add_argument("source_id", nargs="?")
    build.add_argument("--mode", choices=("auto", "llm", "deterministic"))
    build.add_argument("--no-documents", action="store_true", help="Ignore uploaded documents")
    build.add_argument("--instructions", help="Business context for the model")
    build.add_argument("--language", help="Language for names and definitions")
    build.add_argument("--wait", action="store_true", help="Wait until the build finishes")
    build.add_argument("--timeout", type=float, default=300, help="Seconds to wait (default 300)")

    add("status").add_argument("id", nargs="?")
    for name in ("ask", "stream"):
        ask = add(name)
        ask.add_argument("question")
        ask.add_argument("--show-sql", action="store_true", help="Include the generated SQL")
        ask.add_argument("--show-rows", action="store_true", help="Include result rows")

    add("overview").add_argument("--budget", type=int, help="Longest text, in characters")
    context = add("context")
    context.add_argument("question")
    context.add_argument("--budget", type=int, help="Longest text, in characters")
    search = add("search")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=50)
    for name in _PAGED:
        page = add(name)
        page.add_argument("--skip", type=int, default=0)
        page.add_argument("--limit", type=int, default=50)
    for name in ("ontology", "readiness"):
        add(name)
    for name in _BY_ID:
        add(name).add_argument("id")

    export = add("export")
    export.add_argument(
        "output",
        nargs="?",
        default="ontology.yaml",
        help="New file in a private directory (default: ontology.yaml)",
    )
    export.add_argument("--digest", help="Fail unless the export has this SHA-256")
    return parser


def _emit(value: Any, args: argparse.Namespace) -> None:
    if isinstance(value, Answer):
        fields = {"type", "answer", "terms"}
        if args.show_sql:
            fields.add("sql")
        if args.show_rows:
            fields |= {"columns", "rows"}
        value = value.model_dump(include=fields)
    elif isinstance(value, BaseModel):
        value = value.model_dump(
            mode="json", exclude={"error"} if isinstance(value, Build) else None
        )
    output = json.dumps(value)
    for name in _SECRETS:
        secret = os.getenv(name)
        if secret and json.dumps(secret)[1:-1] in output:
            raise AnchorError("Output withheld because it contains a configured secret.")
    print(output, flush=True)


def _only_source(client: Anchor) -> str | None:
    """The workspace's source when it has exactly one, ``None`` when it has none."""
    sources = client.sources(limit=2)
    if sources.total == 0:
        return None
    if sources.total != 1 or len(sources.items) != 1:
        raise ConfigurationError("Run anchor sources, then anchor build SOURCE_ID.")
    return sources.items[0].id


def _build(client: Anchor, args: argparse.Namespace) -> Build:
    source_id = args.source_id if args.source_id is not None else _only_source(client)
    if source_id is None and (args.no_documents or client.documents(limit=1).total == 0):
        raise ConfigurationError("Nothing to build. Run anchor connect or anchor upload first.")
    job = client.build(
        source_id,
        document_ids=[] if args.no_documents else None,
        mode=args.mode,
        instructions=args.instructions,
        language=args.language,
        idempotency_key=os.getenv("ANCHOR_IDEMPOTENCY_KEY"),
    )
    return job.wait(args.timeout) if args.wait else job


def _chat_provider(args: argparse.Namespace) -> str:
    if args.provider:
        return str(args.provider)
    if args.base_url:
        return "openai-compatible"
    return "anthropic" if (args.model or "").lower().startswith("claude") else "openai"


def _chat_key(provider: str) -> str | None:
    return os.getenv("ANCHOR_LLM_API_KEY") or os.getenv(_PROVIDER_KEYS.get(provider, ""))


def _verify(
    client: Anchor, provider: str, model: str, key: str | None, base_url: str | None
) -> None:
    """Refuse to save a key the provider rejects or a model id it does not offer.

    A mistyped model id is otherwise discovered minutes into the first build.
    Providers that cannot list models are saved unchecked, with a note.
    """
    try:
        offered = client.available_models(provider=provider, api_key=key, base_url=base_url)
    except APIError as error:
        if error.code == "model_authentication":
            raise ConfigurationError("The provider rejected the key. Nothing was saved.") from None
        if error.code in ("endpoint_not_allowed", "models_locked", "invalid_models"):
            raise
        sys.stderr.write("Could not list the provider's models; saving without checking the id.\n")
        return
    ids = [item.id for item in offered.models]
    if ids and model not in ids:
        close = difflib.get_close_matches(model, ids, n=3, cutoff=0.4)
        hint = f" Closest: {', '.join(close)}." if close else ""
        raise ConfigurationError(
            f"This key cannot use a model with that id.{hint} "
            "Run anchor models available --provider ... to list them, "
            "or pass --no-verify to save it anyway."
        )


def _models(client: Anchor, args: argparse.Namespace) -> Any:
    if args.action == "show":
        return client.models()
    if args.action == "available":
        if not (args.provider or args.base_url):
            return client.available_models()
        provider = _chat_provider(args)
        return client.available_models(
            provider=provider, api_key=_chat_key(provider), base_url=args.base_url
        )
    if args.action == "reset":
        client.reset_models()
        return client.models()
    chat: dict[str, Any] | None = None
    if args.model:
        provider = _chat_provider(args)
        chat = {"provider": provider, "model": args.model}
        key = _chat_key(provider)
        for name, value in (("api_key", key), ("base_url", args.base_url), ("effort", args.effort)):
            if value:
                chat[name] = value
        if not args.no_verify:
            _verify(client, provider, args.model, key, args.base_url)
    embedding: dict[str, Any] | None = None
    if args.embedding_model:
        provider = args.embedding_provider or (
            "openai-compatible" if args.embedding_base_url else "openai"
        )
        embedding = {"provider": provider, "model": args.embedding_model}
        key = os.getenv("ANCHOR_EMBEDDING_API_KEY") or (
            os.getenv("OPENAI_API_KEY") if provider == "openai" else None
        )
        for name, value in (("api_key", key), ("base_url", args.embedding_base_url)):
            if value:
                embedding[name] = value
    if chat is None and embedding is None:
        raise ConfigurationError("Pass --model, --embedding-model or both.")
    return client.configure_models(chat=chat, embedding=embedding)


def _execute(client: Anchor, args: argparse.Namespace) -> int:
    command = args.command
    value: BaseModel | dict[str, Any] | list[Any] | None
    if command == "connect":
        url = os.getenv("DATABASE_URL")
        if not url:
            raise ConfigurationError("Set DATABASE_URL.")
        value = client.connect(url)
    elif command == "doctor":
        readiness = client.readiness()
        value = {"authenticated": True, "ready": readiness.ready}
    elif command == "status" and args.id is None:
        value = client.readiness()
    elif command == "upload":
        for file in args.files:
            _emit(client.upload(file), args)
        return 0
    elif command == "build":
        value = _build(client, args)
    elif command == "models":
        value = _models(client, args)
    elif command == "export":
        data = client.export(args.digest)
        with open(
            args.output, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)
        ) as file:
            file.write(data)
        return 0
    elif command == "stream":
        for event in client.stream(args.question):
            _emit(event, args)
        return 0
    elif command == "ask":
        value = client.ask(args.question)
    elif command == "overview":
        print(client.overview(args.budget).text)
        return 0
    elif command == "context":
        print(client.context(args.question, args.budget).text)
        return 0
    elif command == "search":
        value = client.search(args.query, args.limit)
    elif command in _PAGED:
        value = getattr(client, command)(skip=args.skip, limit=args.limit)
    elif command in ("ontology", "readiness"):
        value = getattr(client, command)()
    else:
        value = getattr(client, command.replace("-", "_"))(args.id)
    if value is not None:
        _emit(value, args)
    return int(
        isinstance(value, Build) and command == "build" and value.status in ("failed", "cancelled")
    )


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        with Anchor() as client:
            return _execute(client, args)
    except AnchorError as exc:
        print(exc, file=sys.stderr)
    except OSError:
        print("Cannot write output. Export requires a new writable file.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
