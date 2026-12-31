"""Fixtures shared by every test package.

Nothing here reaches a model provider or the public internet. PostgreSQL tests run
against a throwaway embedded server (``pgserver``) and are skipped when that wheel
is not available for the platform.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from anchor_engine.sources import SqliteSource
from support.store import ROWS, TABLES, create_sqlite

ROOT = Path(__file__).resolve().parents[1]

# No test may pick up a developer's real provider keys or workspace settings.
for name in list(os.environ):
    if name.startswith(("ANCHOR_", "OPENAI_", "ANTHROPIC_")) and name != "ANCHOR_LIVE_TESTS":
        del os.environ[name]


@pytest.fixture
def store(tmp_path: Path) -> SqliteSource:
    """The synthetic store as a SQLite source."""
    return SqliteSource(create_sqlite(tmp_path / "store.db"))


@pytest.fixture(scope="session")
def postgres_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[object]:
    """A throwaway embedded PostgreSQL server shared by the session."""
    pgserver = pytest.importorskip("pgserver")
    server = pgserver.get_server(tmp_path_factory.mktemp("postgres"))
    try:
        yield server
    finally:
        server.cleanup()


@pytest.fixture(scope="session")
def postgres(postgres_server) -> str:
    """URI of the server's default, empty database."""
    return postgres_server.get_uri()


@pytest.fixture(scope="session")
def store_url(postgres_server) -> str:
    """URI of a PostgreSQL database holding the synthetic store."""
    import psycopg

    with psycopg.connect(postgres_server.get_uri(), autocommit=True) as db:
        db.execute("CREATE DATABASE store")
    url = postgres_server.get_uri("store")
    with psycopg.connect(url) as db:
        db.execute(TABLES + ROWS)
        db.execute("COMMENT ON TABLE orders IS 'Customer purchases'")
        db.execute("ANALYZE")
    return url
