"""PostgreSQL source.

Every connection is opened read-only with a statement timeout. Use a dedicated
reporting login with ``SELECT`` only: these session settings limit accidents, they
are not a permission system.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal
from urllib.parse import unquote, urlsplit

from ..errors import SourceError
from ..llm.base import Checkpoint
from ..ontology.model import Catalog, Column, ForeignKey, Table
from ..ontology.naming import slugify, unique
from .base import ProfileOptions, QueryResult, inclusion_sql, jsonable, profile_column, quote

_RELATION_KINDS: dict[str, Literal["table", "view"]] = {
    "r": "table",
    "p": "table",
    "f": "table",
    "v": "view",
    "m": "view",
}
# Types whose text form is large or meaningless as an example value.
_UNSAMPLED = ("bytea", "json", "xml", "tsvector", "tsquery", "vector", "geometry", "geography")
_COUNT_CAP = 1_000_000

_TABLES = """
SELECT c.oid, n.nspname, c.relname, c.relkind, c.reltuples::bigint,
       pg_catalog.obj_description(c.oid, 'pg_class')
FROM pg_catalog.pg_class c
JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f')
  AND NOT c.relispartition
  AND n.nspname NOT LIKE 'pg\\_%%' AND n.nspname <> 'information_schema'
  AND pg_catalog.has_schema_privilege(n.oid, 'USAGE')
  AND pg_catalog.has_table_privilege(c.oid, 'SELECT')
  AND (%(schemas)s::text[] IS NULL OR n.nspname = ANY(%(schemas)s))
ORDER BY n.nspname, c.relname
LIMIT %(limit)s
"""
_COLUMNS = """
SELECT a.attrelid, a.attname, pg_catalog.format_type(a.atttypid, a.atttypmod),
       NOT a.attnotnull, pg_catalog.col_description(a.attrelid, a.attnum)
FROM pg_catalog.pg_attribute a
WHERE a.attrelid = ANY(%(oids)s) AND a.attnum > 0 AND NOT a.attisdropped
ORDER BY a.attrelid, a.attnum
"""
_CONSTRAINTS = """
SELECT k.conrelid, k.contype, k.confrelid,
       ARRAY(SELECT a.attname FROM pg_catalog.pg_attribute a
             WHERE a.attrelid = k.conrelid AND a.attnum = ANY(k.conkey)
             ORDER BY pg_catalog.array_position(k.conkey, a.attnum)),
       ARRAY(SELECT a.attname FROM pg_catalog.pg_attribute a
             WHERE a.attrelid = k.confrelid AND a.attnum = ANY(k.confkey)
             ORDER BY pg_catalog.array_position(k.confkey, a.attnum))
FROM pg_catalog.pg_constraint k
WHERE k.conrelid = ANY(%(oids)s) AND k.contype IN ('p', 'f')
ORDER BY k.conrelid, k.conname
"""
_STATISTICS = """
SELECT schemaname, tablename, attname, null_frac, n_distinct
FROM pg_catalog.pg_stats
WHERE schemaname = ANY(%(schemas)s)
"""


def _psycopg() -> Any:
    try:
        import psycopg
    except ImportError:
        raise SourceError(
            "PostgreSQL support is not installed. Install anchor-engine[postgres]."
        ) from None
    return psycopg


class PostgresSource:
    dialect = "postgres"

    def __init__(
        self,
        url: str,
        *,
        name: str | None = None,
        schemas: Sequence[str] | None = None,
    ):
        self._url = url
        self._schemas = list(schemas) if schemas else None
        database = unquote(urlsplit(url).path.lstrip("/")) if "://" in url else ""
        self.name = name or database or "postgres"
        self.id = "db." + slugify(self.name, fallback="database")

    def close(self) -> None:
        """Connections are opened per operation; nothing is held open."""

    def _connect(self, timeout: float) -> Any:
        psycopg = _psycopg()
        options = (
            "-c default_transaction_read_only=on "
            f"-c statement_timeout={int(timeout * 1000)} "
            "-c lock_timeout=2000"
        )
        try:
            return psycopg.connect(self._url, options=options, connect_timeout=5)
        except psycopg.Error:
            # Driver messages can include the connection string.
            raise SourceError("Cannot connect to the PostgreSQL source.") from None

    def catalog(
        self, options: ProfileOptions | None = None, checkpoint: Checkpoint | None = None
    ) -> Catalog:
        options = options or ProfileOptions()
        psycopg = _psycopg()
        try:
            with self._connect(timeout=30) as db:
                relations = db.execute(
                    _TABLES, {"schemas": self._schemas, "limit": options.max_tables}
                ).fetchall()
                oids = [row[0] for row in relations]
                columns: dict[int, list[Column]] = {oid: [] for oid in oids}
                for oid, column, type_name, nullable, comment in db.execute(
                    _COLUMNS, {"oids": oids}
                ):
                    columns[oid].append(
                        Column(
                            name=column,
                            type=type_name,
                            nullable=nullable,
                            description=comment or "",
                        )
                    )
                constraints = db.execute(_CONSTRAINTS, {"oids": oids}).fetchall()
                statistics = {
                    (schema, table, column): (null_fraction, distinct)
                    for schema, table, column, null_fraction, distinct in db.execute(
                        _STATISTICS, {"schemas": sorted({row[1] for row in relations})}
                    )
                }
        except psycopg.Error:
            raise SourceError("Cannot read the PostgreSQL catalog.") from None

        ids = {oid: f"{schema}.{name}" for oid, schema, name, *_ in relations}
        primary_keys = {row[0]: list(row[3]) for row in constraints if row[1] == "p"}
        tables: list[Table] = []
        for oid, schema, name, kind, estimate, comment in relations:
            if checkpoint is not None:
                checkpoint()
            if not columns[oid] or "." in name or "." in schema:
                continue
            rows, profiled = self._profile(
                schema, name, kind, estimate, columns[oid], statistics, options
            )
            tables.append(
                Table(
                    id=ids[oid],
                    source=self.id,
                    schema=schema,
                    name=name,
                    kind=_RELATION_KINDS[kind],
                    description=comment or "",
                    rows=rows,
                    primary_key=primary_keys.get(oid, []),
                    columns=profiled,
                )
            )
        kept = {table.id for table in tables}
        foreign_keys: list[ForeignKey] = []
        taken: set[str] = set()
        for oid, kind, parent, child_columns, parent_columns in constraints:
            if kind != "f" or ids.get(oid) not in kept or ids.get(parent) not in kept:
                continue
            fk_id = unique(f"{ids[oid]}.{'+'.join(child_columns)}", taken)
            taken.add(fk_id)
            foreign_keys.append(
                ForeignKey(
                    id=fk_id,
                    table=ids[oid],
                    columns=list(child_columns),
                    references=ids[parent],
                    referenced_columns=list(parent_columns),
                )
            )
        return Catalog(tables=tables, foreign_keys=foreign_keys)

    def _profile(
        self,
        schema: str,
        name: str,
        kind: str,
        estimate: int,
        columns: list[Column],
        statistics: dict[tuple[str, str, str], tuple[float, float]],
        options: ProfileOptions,
    ) -> tuple[int | None, list[Column]]:
        """Row count and column profiles. A table that cannot be sampled keeps its
        structure: profiling is best effort and never fails a catalog."""
        psycopg = _psycopg()
        relation = f"{quote(schema)}.{quote(name)}"
        rows: int | None = estimate if estimate > 0 else None
        sample: list[tuple[str | None, ...]] = []
        try:
            with self._connect(timeout=15) as db:
                if rows is None and kind in ("r", "p"):
                    rows = db.execute(
                        f"SELECT count(*) FROM (SELECT 1 FROM {relation} LIMIT {_COUNT_CAP}) s"
                    ).fetchone()[0]
                if options.sample_rows:
                    selected = ", ".join(
                        "NULL::text"
                        if column.type.startswith(_UNSAMPLED) or column.type.endswith("[]")
                        else f"left({quote(column.name)}::text, 200)"
                        for column in columns
                    )
                    sample = db.execute(
                        f"SELECT {selected} FROM {relation} LIMIT {int(options.sample_rows)}"
                    ).fetchall()
        except (psycopg.Error, SourceError):
            return rows, columns
        if not options.sample_rows:
            return rows, columns
        complete = rows is not None and rows <= len(sample)
        profiled = []
        for index, column in enumerate(columns):
            null_fraction = distinct = None
            known = statistics.get((schema, name, column.name))
            if known is not None and not complete:
                null_fraction = round(float(known[0]), 4)
                if known[1] > 0:
                    distinct = int(known[1])
                elif known[1] < 0 and rows:
                    distinct = max(1, round(-known[1] * rows))
            profiled.append(
                profile_column(
                    column,
                    [row[index] for row in sample],
                    complete=complete,
                    examples=options.examples,
                    null_fraction=null_fraction,
                    distinct=distinct,
                )
            )
        return rows, profiled

    def query(self, sql: str, *, max_rows: int = 200, timeout: float = 30.0) -> QueryResult:
        psycopg = _psycopg()
        try:
            # A server-side cursor accepts only queries and never buffers the full result.
            with self._connect(timeout) as db, db.cursor(name="anchor_query") as cursor:
                cursor.execute(sql)
                rows = cursor.fetchmany(max_rows + 1)
                columns = [item.name for item in cursor.description or ()]
        except psycopg.errors.QueryCanceled:
            raise SourceError("Query timed out.", detail="statement timeout") from None
        except psycopg.Error as error:
            raise SourceError("Query failed.", detail=_diagnostic(error)) from None
        return QueryResult(
            columns=columns,
            rows=[[jsonable(value) for value in row] for row in rows[:max_rows]],
            truncated=len(rows) > max_rows,
        )

    def explain(self, sql: str, *, timeout: float = 10.0) -> None:
        psycopg = _psycopg()
        try:
            with self._connect(timeout) as db:
                db.execute(f"EXPLAIN {sql}").fetchall()
        except psycopg.Error as error:
            raise SourceError("Query is not valid.", detail=_diagnostic(error)) from None

    def inclusion(
        self,
        child: tuple[str, str, str],
        parent: tuple[str, str, str],
        *,
        sample: int = 500,
    ) -> tuple[int, int] | None:
        psycopg = _psycopg()
        try:
            with self._connect(timeout=10) as db:
                total, found = db.execute(inclusion_sql(child, parent, sample)).fetchone()
        except (psycopg.Error, SourceError):
            return None
        return int(total), int(found)


def _diagnostic(error: Exception) -> str:
    """The server's primary message: enough to fix SQL, without connection details."""
    diag = getattr(error, "diag", None)
    primary = getattr(diag, "message_primary", None)
    hint = getattr(diag, "message_hint", None)
    return " ".join(part for part in (primary, f"Hint: {hint}" if hint else None) if part) or (
        type(error).__name__
    )
