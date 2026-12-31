"""``anchor-server``: run the API, a dedicated worker, migrations or contract tooling."""

from __future__ import annotations

import argparse
import os
import secrets
import signal
import sys
from collections.abc import Sequence
from pathlib import Path

from cryptography.fernet import Fernet

from anchor_engine import EngineError

from .app import application, create_app
from .contract import serialize
from .runtime import Runtime
from .settings import Settings
from .store import Store
from .worker import Worker


def openapi_schema() -> str:
    """The contract as JSON. Needs no database, provider or configuration."""
    settings = Settings(
        dsn="",
        encryption_key=Fernet.generate_key(),
        api_key="anchor_local_" + secrets.token_urlsafe(32),
    )
    runtime = Runtime(settings, Store("", settings.encryption_key), env={})
    return serialize(create_app(runtime, worker=False))


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    app = application()
    settings: Settings = app.state.runtime.settings
    uvicorn.run(
        app,
        host=args.host,
        port=settings.port,
        access_log=False,
        proxy_headers=False,
        timeout_graceful_shutdown=max(1, settings.shutdown // 2),
    )
    return 0


def _runtime() -> Runtime:
    settings = Settings.from_env()
    store = Store(
        settings.dsn, settings.encryption_key, role=settings.app_role, pool_size=settings.pool_size
    )
    return Runtime(settings, store)


def _worker(args: argparse.Namespace) -> int:
    """Run builds only. Pair with API replicas started with ANCHOR_WORKERS=0."""
    runtime = _runtime()
    runtime.store.migrate()
    if runtime.settings.workers < 1:
        print("ANCHOR_WORKERS is 0: nothing to run.", file=sys.stderr)
        return 2
    worker = Worker(runtime)
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda *_: runtime.stop.set())
    worker.start()
    runtime.stop.wait()
    worker.join(timeout=runtime.settings.shutdown)
    runtime.close()
    return 0


def _migrate(args: argparse.Namespace) -> int:
    runtime = _runtime()
    try:
        applied = runtime.store.migrate()
    finally:
        runtime.close()
    print("applied: " + (", ".join(applied) or "nothing, schema is current"))
    return 0


def _openapi(args: argparse.Namespace) -> int:
    schema = openapi_schema()
    if args.check:
        if Path(args.check).read_text(encoding="utf-8") != schema:
            print(
                f"{args.check} is out of date. Run: anchor-server openapi --out {args.check}",
                file=sys.stderr,
            )
            return 1
        return 0
    if args.out:
        Path(args.out).write_text(schema, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(schema)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="anchor-server", description="The Anchor API and worker.")
    commands = parser.add_subparsers(dest="command")
    serve = commands.add_parser("serve", help="Run the API (and in-process workers)")
    # A container has to listen on every interface; the platform decides what is published.
    serve.add_argument("--host", default=os.environ.get("ANCHOR_HOST", "0.0.0.0"))  # noqa: S104
    serve.set_defaults(run=_serve)
    commands.add_parser("worker", help="Run build workers only").set_defaults(run=_worker)
    commands.add_parser("migrate", help="Apply schema migrations and exit").set_defaults(
        run=_migrate
    )
    openapi = commands.add_parser("openapi", help="Print or check the OpenAPI contract")
    openapi.add_argument("--out", help="Write the contract to this file")
    openapi.add_argument("--check", help="Exit 1 if this file differs from the contract")
    openapi.set_defaults(run=_openapi)
    args = parser.parse_args(argv)
    if args.command is None:
        args = parser.parse_args(["serve"])
    try:
        return int(args.run(args))
    except (RuntimeError, ValueError, EngineError) as error:
        # Settings report what is wrong in words an operator can act on; a traceback adds nothing.
        print(f"anchor-server: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
