import argparse
import json
import os
import sys
from collections.abc import Sequence
from typing import Any, NoReturn

from pydantic import BaseModel

from .client import Anchor
from .errors import AnchorError, ConfigurationError
from .models import Answer, Build


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(
            2, "Invalid arguments. See --help; use environment variables for secrets.\n"
        )


def _parser() -> Parser:
    parser = Parser(
        prog="anchor", description="Uses ANCHOR_API_KEY and ANCHOR_BASE_URL."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("connect", help="Register DATABASE_URL from the environment")
    for name in ("ontology", "readiness"):
        commands.add_parser(name)
    commands.add_parser("doctor", help="Check authenticated API access and readiness")
    commands.add_parser("status").add_argument("id", nargs="?")
    for name in ("source", "remove-source", "cancel", "get"):
        commands.add_parser(name).add_argument("id")
    for name in ("sources", "terms", "relationships", "search"):
        page = commands.add_parser(name)
        if name == "search":
            page.add_argument("query")
        else:
            page.add_argument("--skip", type=int, default=0)
        page.add_argument("--limit", type=int, default=50)
    build = commands.add_parser("build")
    build.add_argument("source_id", nargs="?")
    build.add_argument("--wait", action="store_true")
    build.add_argument("--timeout", type=float, default=300)
    for name in ("ask", "stream"):
        ask = commands.add_parser(name)
        ask.add_argument("question")
        ask.add_argument("--show-sql", action="store_true")
        ask.add_argument("--show-rows", action="store_true")
    export = commands.add_parser("export")
    export.add_argument(
        "output",
        nargs="?",
        default="ontology.yaml",
        help="New file in a private directory (default: ontology.yaml)",
    )
    export.add_argument("--digest")
    return parser


def _emit(value: Any, args: argparse.Namespace) -> None:
    if isinstance(value, Answer):
        fields = {"type", "answer"}
        if args.show_sql:
            fields.add("sql")
        if args.show_rows:
            fields.add("rows")
        value = value.model_dump(include=fields)
    elif isinstance(value, BaseModel):
        value = value.model_dump(
            exclude={"error"} if isinstance(value, Build) else None
        )
    output = json.dumps(value)
    for name in ("ANCHOR_API_KEY", "DATABASE_URL", "ANCHOR_IDEMPOTENCY_KEY"):
        secret = os.getenv(name)
        if secret and json.dumps(secret)[1:-1] in output:
            raise AnchorError(
                "Output withheld because it contains a configured secret."
            )
    print(output, flush=True)


def _only_source(client: Anchor) -> str:
    sources = client.sources(limit=2)
    if sources.total == 0:
        raise ConfigurationError("No sources. Run anchor connect first.")
    if sources.total != 1 or len(sources.items) != 1:
        raise ConfigurationError("Run anchor sources, then anchor build SOURCE_ID.")
    return sources.items[0].id


def _execute(client: Anchor, args: argparse.Namespace) -> int:
    command = args.command
    value: BaseModel | dict[str, Any] | None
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
    elif command == "build":
        job = client.build(
            args.source_id if args.source_id is not None else _only_source(client),
            idempotency_key=os.getenv("ANCHOR_IDEMPOTENCY_KEY"),
        )
        value = job.wait(args.timeout) if args.wait else job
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
    elif command == "search":
        value = client.search(args.query, args.limit)
    elif command in ("sources", "terms", "relationships"):
        value = getattr(client, command)(skip=args.skip, limit=args.limit)
    elif command in ("ontology", "readiness"):
        value = getattr(client, command)()
    else:
        value = getattr(client, command.replace("-", "_"))(args.id)
    if value is not None:
        _emit(value, args)
    return int(
        isinstance(value, Build)
        and command == "build"
        and value.status in ("failed", "cancelled")
    )


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        with Anchor() as client:
            return _execute(client, args)
    except AnchorError as exc:
        print(exc, file=sys.stderr)
    except OSError:
        print(
            "Cannot write output. Export requires a new writable file.", file=sys.stderr
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
