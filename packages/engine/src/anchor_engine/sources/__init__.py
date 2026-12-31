"""Read-only database sources."""

from pathlib import Path

from ..errors import SourceError
from .base import DataSource, ProfileOptions, QueryResult
from .postgres import PostgresSource
from .sql import SqlInfo, inspect_select
from .sqlite import SqliteSource

__all__ = [
    "DataSource",
    "PostgresSource",
    "ProfileOptions",
    "QueryResult",
    "SqlInfo",
    "SqliteSource",
    "connect",
    "inspect_select",
]


def connect(url: str) -> DataSource:
    """Open a source from a URL: ``postgresql://...``, ``sqlite:///path`` or a file path."""
    if url.startswith(("postgresql://", "postgres://")):
        return PostgresSource(url)
    if url.startswith("sqlite:///"):
        return SqliteSource(url.removeprefix("sqlite:///"))
    if "://" not in url and Path(url).suffix.lower() in (".db", ".sqlite", ".sqlite3"):
        return SqliteSource(url)
    raise SourceError("Unsupported database URL. Use postgresql:// or sqlite:///.")
