"""Versioned schema migrations, applied in order at startup.

Each ``NNNN_name.sql`` file runs once and is recorded in ``anchor_schema_migrations``.
Files are written to be safe to re-run, which lets a database created by a release
that predates this table adopt it without a separate baseline step.
"""

from __future__ import annotations

from importlib import resources

from psycopg import sql

from .core import Database

_LOCK = 74629302
_TENANT_TABLES = (
    "anchor_sources",
    "anchor_jobs",
    "anchor_snapshots",
    "anchor_workspace",
    "anchor_documents",
    "anchor_indexes",
)


def available() -> list[tuple[str, str]]:
    """``(version, sql)`` for every bundled migration, oldest first."""
    package = resources.files("anchor_server.store") / "migrations"
    files = sorted(
        (entry for entry in package.iterdir() if entry.name.endswith(".sql")),
        key=lambda entry: entry.name,
    )
    return [(entry.name.removesuffix(".sql"), entry.read_text(encoding="utf-8")) for entry in files]


def migrate(database: Database) -> list[str]:
    """Apply pending migrations. Returns the versions applied by this call."""
    applied: list[str] = []
    with database.transaction(scoped=False) as db:
        # Replicas start together; DDL must not interleave.
        db.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK,))
        db.execute(
            "CREATE TABLE IF NOT EXISTS anchor_schema_migrations ("
            "version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {
            row["version"] for row in db.execute("SELECT version FROM anchor_schema_migrations")
        }
        for version, statements in available():
            if version in done:
                continue
            db.execute(statements)
            db.execute("INSERT INTO anchor_schema_migrations (version) VALUES (%s)", (version,))
            applied.append(version)
        if database.role:
            role = sql.Identifier(database.role)
            if not db.execute(
                "SELECT 1 FROM pg_roles WHERE rolname = %s", (database.role,)
            ).fetchone():
                db.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(role))
            db.execute(
                sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON {} TO {}").format(
                    sql.SQL(", ").join(sql.Identifier(table) for table in _TENANT_TABLES), role
                )
            )
    return applied
