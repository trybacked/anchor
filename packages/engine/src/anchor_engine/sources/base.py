"""The contract every database source implements, plus dialect-neutral helpers."""

from __future__ import annotations

import datetime
import decimal
import math
import re
import uuid
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from ..llm.base import Checkpoint
from ..ontology.model import Catalog, Column, ColumnProfile

_MAX_CELL_CHARS = 2000
_EXAMPLE_CHARS = 60

# Column names that mark values Anchor must not sample, send to a model or export.
_SENSITIVE_NAME = re.compile(
    r"(passw|secret|token|api_?key|private_?key|credential|ssn|social_?sec|tax_?id|"
    r"fiscal_?code|codice_?fiscale|vat_?number|passport|iban|swift|card_?num|credit_?card|"
    r"cvv|cvc|e_?mail|phone|mobile|telefono|birth|dob$|street|address|indirizzo|zip_?code|"
    r"postal|ip_?addr)",
    re.IGNORECASE,
)
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[A-Za-z]{2,}$")
_IBAN = re.compile(r"^[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}$")
_PHONE = re.compile(r"^(?:\+|00)?[0-9(][0-9 ().-]{6,18}[0-9]$")
_CARD = re.compile(r"^(?:[0-9]{4}[ -]?){3}[0-9]{1,7}$")
# Dates and plain numbers are made of the same characters as phone numbers.
_DATE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[T ].*)?$|^[0-9]{1,2}[./-][0-9]{1,2}[./-][0-9]{2,4}$"
)
_NUMBER = re.compile(r"^-?[0-9]+(?:[.,][0-9]+)?$")
# Types whose values cannot be contact details, whatever they look like as text.
_NOT_TEXT = re.compile(
    r"int|serial|numeric|decimal|number|real|double|float|money|date|time|interval|bool|uuid|"
    r"json|bytea|blob|binary",
    re.IGNORECASE,
)


def _luhn(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        digit = int(char)
        if index % 2:
            digit = digit * 2 - 9 if digit > 4 else digit * 2
        total += digit
    return total % 10 == 0


def _is_phone(value: str) -> bool:
    if not _PHONE.match(value) or _DATE.match(value):
        return False
    # Bare digits are far more often identifiers than phone numbers.
    if _NUMBER.match(value):
        return False
    return 8 <= sum(char.isdigit() for char in value) <= 15


def _is_card(value: str) -> bool:
    return bool(_CARD.match(value)) and _luhn(re.sub(r"[ -]", "", value))


_SENSITIVE_VALUE: tuple[Callable[[str], object], ...] = (
    _EMAIL.match,
    _IBAN.match,
    _is_phone,
    _is_card,
)


@dataclass(frozen=True)
class ProfileOptions:
    """How much of the data itself the catalog may look at."""

    # Rows read per table to estimate null rates and distinct counts.
    sample_rows: int = 2000
    # Example values kept per column. Zero keeps every data value out of the ontology.
    examples: int = 5
    max_tables: int = 500


@dataclass(frozen=True)
class QueryResult:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool = False

    def records(self) -> list[dict[str, Any]]:
        return [dict(zip(self.columns, row, strict=False)) for row in self.rows]


@runtime_checkable
class DataSource(Protocol):
    """A read-only relational source. Implementations never write."""

    id: str
    name: str
    dialect: str

    def catalog(
        self, options: ProfileOptions | None = None, checkpoint: Checkpoint | None = None
    ) -> Catalog:
        """Tables, columns, keys and bounded profiles."""
        ...

    def query(self, sql: str, *, max_rows: int = 200, timeout: float = 30.0) -> QueryResult:
        """Run one read-only query. Raises :class:`SourceError` with the database's
        own message in ``detail`` so a model can correct the SQL."""
        ...

    def explain(self, sql: str, *, timeout: float = 10.0) -> None:
        """Check that a query compiles, without running it."""
        ...

    def inclusion(
        self,
        child: tuple[str, str, str],
        parent: tuple[str, str, str],
        *,
        sample: int = 500,
    ) -> tuple[int, int] | None:
        """How many of up to ``sample`` distinct child values exist in the parent.

        Arguments are ``(schema, table, column)``. Returns ``(sampled, found)``, or
        ``None`` when the comparison is impossible (for example mismatched types).
        """
        ...

    def close(self) -> None: ...


def quote(identifier: str) -> str:
    """Standard SQL identifier quoting, valid for PostgreSQL and SQLite."""
    return '"' + identifier.replace('"', '""') + '"'


def inclusion_sql(child: tuple[str, str, str], parent: tuple[str, str, str], sample: int) -> str:
    child_table = f"{quote(child[0])}.{quote(child[1])}"
    parent_table = f"{quote(parent[0])}.{quote(parent[1])}"
    return (
        "SELECT count(*), coalesce(sum(CASE WHEN EXISTS ("
        f"SELECT 1 FROM {parent_table} p WHERE p.{quote(parent[2])} = c.k"
        ") THEN 1 ELSE 0 END), 0) FROM ("
        f"SELECT DISTINCT {quote(child[2])} AS k FROM {child_table} "
        f"WHERE {quote(child[2])} IS NOT NULL LIMIT {int(sample)}) c"
    )


def jsonable(value: Any) -> Any:
    """A JSON-safe value that keeps exact decimals and timestamps as strings."""
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, str):
        return value if len(value) <= _MAX_CELL_CHARS else value[:_MAX_CELL_CHARS] + "…"
    if isinstance(value, decimal.Decimal):
        return str(value)
    if isinstance(value, datetime.datetime | datetime.date | datetime.time):
        return value.isoformat()
    if isinstance(value, datetime.timedelta | uuid.UUID):
        return str(value)
    if isinstance(value, bytes | bytearray | memoryview):
        return "\\x" + bytes(value)[:32].hex()
    if isinstance(value, list | tuple):
        return [jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    return jsonable(str(value))


def is_sensitive(name: str, values: Sequence[str] = (), type: str = "") -> bool:
    """True when a column's name or most of its values look like personal data.

    Values are only judged in columns that hold text: a date or an amount can look
    like a phone number without being one.
    """
    if _SENSITIVE_NAME.search(name):
        return True
    if type and _NOT_TEXT.search(type):
        return False
    sample = [value.strip() for value in values if value and value.strip()][:200]
    if len(sample) < 3:
        return False
    return any(
        sum(1 for value in sample if matches(value)) >= 0.8 * len(sample)
        for matches in _SENSITIVE_VALUE
    )


# Columns with at most this many different values keep all of them as examples.
_ENUMERATED = 12


def profile_column(
    column: Column,
    values: Sequence[str | None],
    *,
    complete: bool,
    examples: int,
    null_fraction: float | None = None,
    distinct: int | None = None,
) -> Column:
    """Attach a profile computed from sampled values (already rendered as text).

    ``complete`` means the sample is the whole table, so counts are exact. Database
    statistics, when given, win over estimates from a partial sample.
    """
    present = [value for value in values if value is not None]
    sensitive = column.sensitive or is_sensitive(column.name, present, column.type)
    if values and null_fraction is None:
        null_fraction = round(1 - len(present) / len(values), 4)
    counts = Counter(present)
    if distinct is None and complete:
        distinct = len(counts)
    kept: list[str] = []
    if examples and distinct is not None and distinct <= _ENUMERATED:
        # A short list of codes is only useful complete.
        examples = max(examples, distinct)
    if examples and not sensitive:
        for value, _ in counts.most_common():
            if len(value) <= _EXAMPLE_CHARS and "\n" not in value:
                kept.append(value)
            if len(kept) == examples:
                break
    profile = ColumnProfile(null_fraction=null_fraction, distinct=distinct, examples=kept)
    empty = profile == ColumnProfile()
    return column.model_copy(update={"sensitive": sensitive, "profile": None if empty else profile})
