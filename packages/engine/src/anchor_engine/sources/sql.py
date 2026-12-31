"""Admit only single, read-only queries over tables the ontology knows.

Model-written SQL is untrusted input. Before any statement reaches a database it
is parsed and must be exactly one query that reads only cataloged tables and calls
no function able to write, wait, read files or reach another server. The database
login is expected to be read-only as well; this check is the second barrier, not
the only one.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from ..errors import UnsafeSqlError
from ..ontology.model import Catalog

# sqlglot logs a warning when it falls back to an opaque command; that is a rejection here.
logging.getLogger("sqlglot").setLevel(logging.ERROR)

_FORBIDDEN_NODES = frozenset(
    {
        "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "AlterTable",
        "TruncateTable", "Command", "Into", "Lock", "Copy", "Set", "Transaction", "Commit",
        "Rollback", "Grant", "Revoke", "Use", "Pragma", "Analyze", "Describe", "Attach",
        "Detach", "Export", "LoadData", "Kill", "Comment", "Refresh",
    }
)  # fmt: skip
_FORBIDDEN_FUNCTION = re.compile(
    r"^(pg_(sleep|read|ls|stat_file|terminate|cancel|reload|rotate|advisory|logical|create|"
    r"drop|switch|notify|export|import|replication|promote|wal|backup|file)|"
    r"lo_|dblink|set_config|query_to_xml|table_to_xml|schema_to_xml|database_to_xml|"
    r"cursor_to_xml|nextval|setval|currval|copy_|load_extension|readfile|writefile|edit$|"
    r"fts3_tokenizer|sqlite_)",
    re.IGNORECASE,
)
_TABLE_FUNCTIONS = frozenset(
    {"generate_series", "exploding_generate_series", "unnest", "json_each", "jsonb_array_elements"}
)


@dataclass(frozen=True)
class SqlInfo:
    sql: str
    tables: list[str]


def _function_name(node: exp.Func) -> str:
    return (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower()


def inspect_select(sql: str, *, dialect: str, catalog: Catalog | None = None) -> SqlInfo:
    """Validate one read-only query and return the catalog tables it reads.

    Raises :class:`UnsafeSqlError`; its message is safe to return to a model so it
    can correct the statement.
    """
    text = sql.strip().rstrip(";").strip()
    if not text:
        raise UnsafeSqlError("The query is empty.")
    try:
        statements = [s for s in sqlglot.parse(text, read=dialect) if s is not None]
    except SqlglotError:
        raise UnsafeSqlError("The query could not be parsed.") from None
    if len(statements) != 1:
        raise UnsafeSqlError("Exactly one statement is allowed.")
    statement = statements[0]
    if not isinstance(statement, exp.Query):
        raise UnsafeSqlError("Only SELECT queries are allowed.")

    aliases = {cte.alias for cte in statement.find_all(exp.CTE)}
    for node in statement.walk():
        if type(node).__name__ in _FORBIDDEN_NODES:
            raise UnsafeSqlError("Only read-only SELECT queries are allowed.")
        if isinstance(node, exp.Func) and _FORBIDDEN_FUNCTION.match(_function_name(node)):
            raise UnsafeSqlError(f"Function {_function_name(node)} is not allowed.")

    known: dict[tuple[str, str], str] = {}
    by_name: dict[str, list[str]] = {}
    if catalog is not None:
        for table in catalog.tables:
            known[(table.schema_name.lower(), table.name.lower())] = table.id
            by_name.setdefault(table.name.lower(), []).append(table.id)

    used: list[str] = []
    for reference in statement.find_all(exp.Table):
        if isinstance(reference.this, exp.Func):
            if _function_name(reference.this) not in _TABLE_FUNCTIONS:
                raise UnsafeSqlError("Table functions are not allowed.")
            continue
        name, schema = reference.name.lower(), reference.db.lower()
        if not schema and reference.name in aliases:
            continue
        if catalog is None:
            continue
        if reference.catalog:
            raise UnsafeSqlError("Cross-database references are not allowed.")
        if schema:
            table_id = known.get((schema, name))
        else:
            matches = by_name.get(name, [])
            if len(matches) > 1:
                raise UnsafeSqlError(f"Qualify table {reference.name} with its schema.")
            table_id = matches[0] if matches else None
        if table_id is None:
            label = f"{reference.db}.{reference.name}" if reference.db else reference.name
            raise UnsafeSqlError(f"Table {label} is not part of the ontology.")
        if table_id not in used:
            used.append(table_id)
    return SqlInfo(sql=text, tables=sorted(used))
