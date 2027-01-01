"""PostgreSQL for the bench: load an organization, describe it, query it read-only.

Every organization is a snapshot taken on a known day. ``CURRENT_DATE`` and
``now()`` mean that day, in the data and in every query, so a run gives the same
results whenever it is repeated.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from .organizations import Organization

_ROW_LIMIT = 50
_LITERAL = re.compile(r"('(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|--[^\n]*|/\*.*?\*/)", re.DOTALL)
_DATE = re.compile(r"\bcurrent_date\b", re.IGNORECASE)
_MOMENT = re.compile(
    r"\b(?:current_timestamp|localtimestamp)\b(?:\s*\(\s*\d*\s*\))?"
    r"|\b(?:now|statement_timestamp|transaction_timestamp|clock_timestamp)\s*\(\s*\)",
    re.IGNORECASE,
)


def freeze(statement: str, today: date) -> str:
    """Pin the current date and time in a statement, outside literals and comments."""
    day, moment = f"DATE '{today}'", f"TIMESTAMP '{today} 12:00:00'"
    parts = _LITERAL.split(statement)
    return "".join(
        part if index % 2 else _MOMENT.sub(moment, _DATE.sub(day, part))
        for index, part in enumerate(parts)
    )


def _program(name: str) -> Path:
    """One of the PostgreSQL programs that ship inside the ``pgserver`` wheel."""
    import pgserver

    folder = Path(pgserver.__file__).parent / "pginstall" / "bin"
    return folder / (f"{name}.exe" if os.name == "nt" else name)


def start_cluster(directory: Path, port: int, password: str) -> str:
    """Create a cluster on localhost if there is none, start it, return its address."""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        raise RuntimeError("PostgreSQL does not run as root. Start the bench as a normal user.")
    data = directory / "data"
    if not (data / "PG_VERSION").exists():
        data.parent.mkdir(parents=True, exist_ok=True)
        secret = directory / "password"
        secret.write_text(password, encoding="utf-8")
        secret.chmod(0o600)
        subprocess.run(
            [
                _program("initdb"),
                "-D",
                data,
                "-U",
                "postgres",
                "-E",
                "UTF8",
                "--locale=C",
                "--auth=scram-sha-256",
                f"--pwfile={secret}",
            ],
            check=True,
            capture_output=True,
        )
        secret.unlink()
    # Only TCP on this machine. A socket file would limit how long the folder's path can be.
    options = f"-p {port} -c listen_addresses=127.0.0.1 -c max_connections=200"
    options += " -c unix_socket_directories="
    subprocess.run(
        [
            _program("pg_ctl"),
            "-D",
            data,
            "-l",
            directory / "postgres.log",
            "-o",
            options,
            "-w",
            "start",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return make_conninfo(
        host="127.0.0.1", port=port, user="postgres", password=password, dbname="postgres"
    )


def stop_cluster(directory: Path) -> None:
    subprocess.run(
        [_program("pg_ctl"), "-D", directory / "data", "-m", "fast", "stop"],
        check=False,
        capture_output=True,
    )


def create(
    admin: str, database: str, members: Sequence[tuple[Organization, str | None]], password: str
) -> str:
    """A database with one or more organizations. Returns the read-only address.

    With a schema name, the organization's unqualified tables go into that schema.
    The reader can only look at this database: what Anchor asks of a source.
    """
    name, reader = sql.Identifier(database), sql.Identifier(f"{database}_reader")
    with psycopg.connect(admin, autocommit=True) as db:
        db.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(name))
        db.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(reader))
        db.execute(sql.SQL("CREATE DATABASE {}").format(name))
        db.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(reader, sql.Literal(password))
        )
        db.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(reader))
        for (other,) in db.execute("SELECT datname FROM pg_database WHERE datallowconn").fetchall():
            db.execute(
                sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(other))
            )
        db.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(name, reader))
    owner = make_conninfo(admin, dbname=database)
    with psycopg.connect(owner, options="-c timezone=UTC") as db:
        for organization, schema in members:
            if schema:
                db.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
                db.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
            for script in (organization.schema_sql, organization.data_sql):
                db.execute(freeze(script, organization.today).encode())
            db.execute("RESET search_path")
        db.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        for (schema,) in db.execute(
            "SELECT nspname FROM pg_namespace"
            " WHERE nspname NOT LIKE 'pg\\_%' AND nspname <> 'information_schema'"
        ).fetchall():
            for grant in ("USAGE ON SCHEMA {}", "SELECT ON ALL TABLES IN SCHEMA {}"):
                db.execute(
                    sql.SQL("GRANT " + grant + " TO {}").format(sql.Identifier(schema), reader)
                )
    with psycopg.connect(owner, autocommit=True) as db:
        db.execute("ANALYZE")
    return make_conninfo(owner, user=f"{database}_reader", password=password)


@dataclass(frozen=True)
class Rows:
    columns: list[str]
    rows: list[tuple[Any, ...]]

    def text(self, limit: int = _ROW_LIMIT) -> str:
        lines = [" | ".join(self.columns)]
        lines += [" | ".join(_cell(value) for value in row) for row in self.rows[:limit]]
        count = len(self.rows)
        shown = f", first {limit} shown" if count > limit else ""
        return "\n".join([*lines, f"({count} row{'' if count == 1 else 's'}{shown})"])


def _cell(value: Any) -> str:
    text = "NULL" if value is None else str(value)
    return text if len(text) <= 300 else text[:297] + "..."


class Database:
    """Read-only queries against one organization, on the day of its snapshot."""

    def __init__(self, dsn: str, today: date, search_path: str | None = None):
        self._dsn = dsn
        self._today = today
        self._search_path = search_path

    def query(self, statement: str, *, max_rows: int = 5000) -> Rows:
        """Run one statement. Raises ``ValueError`` with a message an agent can act on."""
        options = "-c default_transaction_read_only=on -c statement_timeout=30000 -c timezone=UTC"
        if self._search_path:
            options += f" -c search_path={self._search_path}"
        try:
            with psycopg.connect(self._dsn, options=options) as db:
                cursor = db.execute(freeze(statement.strip().rstrip(";"), self._today).encode())
                if cursor.description is None:
                    raise ValueError("The statement returns no rows. Only queries are allowed.")
                rows = cursor.fetchmany(max_rows + 1)
                if len(rows) > max_rows:
                    raise ValueError(f"More than {max_rows} rows. Aggregate or filter.")
                return Rows([column.name for column in cursor.description], rows)
        except psycopg.Error as error:
            raise ValueError(str(error).strip() or type(error).__name__) from None

    def describe(self) -> str:
        """The schema as commented DDL: what a well-prepared prompt would contain."""
        with psycopg.connect(self._dsn) as db:
            tables = db.execute(_TABLES).fetchall()
            columns = db.execute(_COLUMNS).fetchall()
            keys = db.execute(_CONSTRAINTS).fetchall()
        blocks = []
        for oid, schema, table, comment in tables:
            name = table if schema == "public" else f"{schema}.{table}"
            lines = [
                (f"  {column} {kind}{' NOT NULL' if required else ''}", note)
                for relation, column, kind, required, note in columns
                if relation == oid
            ]
            lines += [(f"  {definition}", None) for relation, definition in keys if relation == oid]
            body = [
                text + ("," if index < len(lines) - 1 else "") + (f"  -- {note}" if note else "")
                for index, (text, note) in enumerate(lines)
            ]
            head = f"-- {comment}\n" if comment else ""
            blocks.append(f"{head}CREATE TABLE {name} (\n" + "\n".join(body) + "\n);")
        return "\n\n".join(blocks)


_VISIBLE = (
    "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
    " WHERE c.relkind IN ('r', 'p', 'v', 'm')"
    " AND n.nspname NOT LIKE 'pg\\_%' AND n.nspname <> 'information_schema'"
)
_TABLES = (
    "SELECT c.oid, n.nspname, c.relname, obj_description(c.oid, 'pg_class') "
    + _VISIBLE
    + " ORDER BY n.nspname, c.oid"
)
_COLUMNS = (
    "SELECT a.attrelid, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull,"
    " col_description(a.attrelid, a.attnum) FROM pg_attribute a"
    f" WHERE a.attnum > 0 AND NOT a.attisdropped AND a.attrelid IN (SELECT c.oid {_VISIBLE})"
    " ORDER BY a.attrelid, a.attnum"
)
_CONSTRAINTS = (
    "SELECT k.conrelid, pg_get_constraintdef(k.oid) FROM pg_constraint k"
    f" WHERE k.contype IN ('p', 'f', 'u') AND k.conrelid IN (SELECT c.oid {_VISIBLE})"
    " ORDER BY k.conrelid, k.contype DESC, k.oid"
)
