"""SQLite source: zero-infrastructure databases for local work, demos and tests."""

from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from pathlib import Path

from ..errors import SourceError
from ..llm.base import Checkpoint
from ..ontology.model import Catalog, Column, ForeignKey, Table
from ..ontology.naming import slugify, unique
from .base import ProfileOptions, QueryResult, inclusion_sql, jsonable, profile_column, quote

SCHEMA = "main"


class SqliteSource:
    dialect = "sqlite"

    def __init__(self, path: str | Path, *, name: str | None = None):
        self.path = Path(path)
        if not self.path.is_file():
            raise SourceError("SQLite database file not found.")
        self.name = name or self.path.stem
        self.id = "db." + slugify(self.name, fallback="database")

    def close(self) -> None:
        """Connections are opened per operation; nothing is held open."""

    def _connect(self, timeout: float | None = None) -> sqlite3.Connection:
        try:
            connection = sqlite3.connect(
                self.path.resolve().as_uri() + "?mode=ro", uri=True, check_same_thread=False
            )
            connection.execute("PRAGMA query_only = ON")
        except sqlite3.Error:
            raise SourceError("Cannot open the SQLite database.") from None
        if timeout is not None:
            deadline = time.monotonic() + timeout
            connection.set_progress_handler(lambda: time.monotonic() > deadline, 5000)
        return connection

    def catalog(
        self, options: ProfileOptions | None = None, checkpoint: Checkpoint | None = None
    ) -> Catalog:
        options = options or ProfileOptions()
        tables: list[Table] = []
        foreign_keys: list[ForeignKey] = []
        try:
            with closing(self._connect(timeout=120)) as db:
                objects = db.execute(
                    "SELECT name, type FROM sqlite_master WHERE type IN ('table', 'view') "
                    "AND name NOT LIKE 'sqlite_%' ORDER BY name"
                ).fetchall()[: options.max_tables]
                for name, kind in objects:
                    if checkpoint is not None:
                        checkpoint()
                    tables.append(self._table(db, name, kind, options))
                known = {table.name: table for table in tables}
                for table in tables:
                    foreign_keys += self._foreign_keys(db, table, known, foreign_keys)
        except sqlite3.Error:
            raise SourceError("Cannot read the SQLite schema.") from None
        return Catalog(tables=tables, foreign_keys=foreign_keys)

    def _table(
        self, db: sqlite3.Connection, name: str, kind: str, options: ProfileOptions
    ) -> Table:
        info = db.execute(f"PRAGMA table_info({quote(name)})").fetchall()
        columns = [
            Column(name=row[1], type=(row[2] or "any").lower(), nullable=not (row[3] or row[5]))
            for row in info
        ]
        primary_key = [row[1] for row in sorted((r for r in info if r[5]), key=lambda r: r[5])]
        rows = db.execute(f"SELECT count(*) FROM {quote(name)}").fetchone()[0]
        if options.sample_rows:
            sample = db.execute(
                f"SELECT * FROM {quote(name)} LIMIT {int(options.sample_rows)}"
            ).fetchall()
            complete = rows <= len(sample)
            columns = [
                profile_column(
                    column,
                    [
                        None if row[i] is None or isinstance(row[i], bytes) else str(row[i])
                        for row in sample
                    ],
                    complete=complete,
                    examples=options.examples,
                )
                for i, column in enumerate(columns)
            ]
        return Table(
            id=f"{SCHEMA}.{name}",
            source=self.id,
            schema=SCHEMA,
            name=name,
            kind="view" if kind == "view" else "table",
            rows=rows,
            primary_key=primary_key,
            columns=columns,
        )

    def _foreign_keys(
        self,
        db: sqlite3.Connection,
        table: Table,
        known: dict[str, Table],
        existing: list[ForeignKey],
    ) -> list[ForeignKey]:
        grouped: dict[int, list[tuple[int, str, str, str | None]]] = {}
        for row in db.execute(f"PRAGMA foreign_key_list({quote(table.name)})").fetchall():
            grouped.setdefault(row[0], []).append((row[1], row[2], row[3], row[4]))
        result: list[ForeignKey] = []
        taken = {fk.id for fk in existing}
        for parts in grouped.values():
            parts.sort()
            parent = known.get(parts[0][1])
            if parent is None:
                continue
            columns = [part[2] for part in parts]
            referenced = [part[3] for part in parts]
            if any(column is None for column in referenced):
                referenced = list(parent.primary_key)
            if len(referenced) != len(columns):
                continue
            fk_id = unique(f"{table.id}.{'+'.join(columns)}", taken)
            taken.add(fk_id)
            result.append(
                ForeignKey(
                    id=fk_id,
                    table=table.id,
                    columns=columns,
                    references=parent.id,
                    referenced_columns=[str(column) for column in referenced],
                )
            )
        return result

    def query(self, sql: str, *, max_rows: int = 200, timeout: float = 30.0) -> QueryResult:
        try:
            with closing(self._connect(timeout)) as db:
                cursor = db.execute(sql)
                rows = cursor.fetchmany(max_rows + 1)
                columns = [item[0] for item in cursor.description or ()]
        except sqlite3.Error as error:
            message = "Query timed out." if "interrupted" in str(error) else "Query failed."
            raise SourceError(message, detail=str(error)) from None
        return QueryResult(
            columns=columns,
            rows=[[jsonable(value) for value in row] for row in rows[:max_rows]],
            truncated=len(rows) > max_rows,
        )

    def explain(self, sql: str, *, timeout: float = 10.0) -> None:
        try:
            with closing(self._connect(timeout)) as db:
                db.execute(f"EXPLAIN QUERY PLAN {sql}").fetchall()
        except sqlite3.Error as error:
            raise SourceError("Query is not valid.", detail=str(error)) from None

    def inclusion(
        self,
        child: tuple[str, str, str],
        parent: tuple[str, str, str],
        *,
        sample: int = 500,
    ) -> tuple[int, int] | None:
        try:
            with closing(self._connect(timeout=10)) as db:
                total, found = db.execute(inclusion_sql(child, parent, sample)).fetchone()
        except sqlite3.Error:
            return None
        return int(total), int(found)
