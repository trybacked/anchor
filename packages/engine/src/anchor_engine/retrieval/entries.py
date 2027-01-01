"""Ontology entries written for an agent: complete, sourced and as short as possible.

Every character is read again on each later turn of an agent's conversation, so what a
name already says is not repeated, and schemas and file names are written once.
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Collection, Iterable, Sequence

from ..ontology.model import Column, ForeignKey, Metric, Rule, Table, Term
from ..ontology.naming import match_key, words
from ..ontology.render import join_condition
from .structure import Structure, coded

_NOTE = 80
_VALUES, _VALUES_LENGTH = 16, 80
_MAX_HOPS = 3
# A quote adds nothing when the definition already uses this share of its words.
_TOLD = 0.6
_SPACE = re.compile(r"\s+")
_TYPES = {
    "timestamp without time zone": "timestamp",
    "timestamp with time zone": "timestamptz",
    "double precision": "float",
}
# What a column holds is a number or a text far more often than not: only the rest is said.
_USUAL = frozenset(
    ["text", "character varying", "character", "integer", "bigint", "smallint", "uuid", "varchar"]
)


def flat(text: str) -> str:
    return _SPACE.sub(" ", text).strip()


def short(text: str, limit: int) -> str:
    text = flat(text)
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def also(names: Sequence[str]) -> str:
    return f" (also: {', '.join(names)})" if names else ""


class Entries:
    """Writes the entries of one ontology and knows how its tables connect."""

    def __init__(self, structure: Structure):
        self.ontology = structure.ontology
        self.sources = structure.sources
        self.domains = structure.domains
        self.tables = structure.tables
        self.rules = structure.rules
        self.owner = structure.owner
        self.structure = structure
        # Files cited so far, each with the short mark that stands for it.
        self.marks: dict[str, str] = {}
        # The part of the organization the text is about, when it is about just one.
        self.home: str | None = None

    # --- Writing -----------------------------------------------------------------

    def cited(self, domain: str | None, evidence: Iterable[object]) -> str:
        """Where an entry holds, and marks for the documents it is written in."""
        files = dict.fromkeys(
            self.sources.get(source, source)
            for item in evidence
            if (source := getattr(item, "source", None))
        )
        marks = [self.marks.setdefault(name, _mark(len(self.marks))) for name in files]
        elsewhere = domain in self.domains and domain != self.home
        return ", ".join([*([self.domains[domain].name] if domain and elsewhere else []), *marks])

    def legend(self, text: str) -> str:
        """The documents behind the marks that made it into the text."""
        used = [f"{mark} = {name}" for name, mark in self.marks.items() if _uses(text, mark)]
        return f"SOURCES: {'; '.join(used)}" if used else ""

    def term(self, term: Term) -> str:
        line = f"- {term.name}{also(term.synonyms)}"
        if term.description:
            line += f": {flat(term.description)}"
        if term.tables:
            line += f" Table: {', '.join(term.tables)}."
        if cited := self.cited(term.domain, term.evidence):
            line += f" [{cited}]"
        # Two documents can each hold a part of the definition: show what it leaves out.
        said = set(match_key(term.description).split())
        if len({item.source for item in term.evidence}) > 1:
            for quote in dict.fromkeys(flat(item.quote) for item in term.evidence):
                told = match_key(quote).split()
                if sum(word in said for word in told) < _TOLD * len(told):
                    line += f'\n  "{quote}"'
        return line

    def metric(self, metric: Metric, *, brief: bool = False) -> str:
        line = f"- {metric.name}{also(metric.synonyms)}"
        if metric.unit:
            line += f" ({metric.unit})"
        if metric.description:
            line += f": {flat(metric.description)}"
        cited = self.cited(metric.domain, metric.evidence)
        official = metric.origin == "document"
        line += f" [{'official' if official else 'suggested'}{f', {cited}' if cited else ''}]"
        if brief:
            return line
        if metric.formula and match_key(metric.formula) not in match_key(metric.description):
            line += f"\n  Formula: {flat(metric.formula)}"
        if metric.sql:
            line += f"\n  SQL: {flat(metric.sql)}"
        return line

    def rule(self, rule: Rule, number: int, numbers: dict[str, int]) -> str:
        """A numbered rule. An older one points to the rule that changed it."""
        cited = self.cited(rule.domain, rule.evidence)
        line = f"{number}. {flat(rule.statement)}" + (f" [{cited}]" if cited else "")
        if newer := numbers.get(rule.superseded_by or ""):
            line += f" (OLDER: changed by rule {newer})"
        return line

    def table(self, table: Table, *, brief: bool = False) -> str:
        """A table as a query writer needs it: columns, joins and the spelling of codes."""
        term = self.owner.get(table.id)
        about = (term.description if term else "") or table.description
        size = f" ({table.rows} rows)" if table.rows is not None else ""
        line = f"- {table.name}{size}" + (
            f": {short(about, 60 if brief else 140)}" if about else ""
        )
        notes = {
            attribute.column: attribute
            for attribute in (term.attributes if term else ())
            if attribute.table == table.id
        }
        targets = {
            column: self._target(table, column, fk, position)
            for fk in self.structure.keys.get(table.id, ())
            for position, column in enumerate(fk.columns)
        }
        parts = []
        for column in table.columns:
            names = [column.name, table.name, term.name if term else "", *(coded(column))]
            text = column.name
            if column.name in table.primary_key:
                text += " key"
            if target := targets.get(column.name):
                parts.append(f"{text} -> {target}")
                continue
            if kind := _type(column.type):
                text += f" {kind}"
            if column.name not in table.primary_key and (values := _values(column, table)):
                text += f" {values}"
            note = notes.get(column.name)
            meaning = column.description or (note.description if note else "")
            if not brief and column.name not in table.primary_key and _tells(meaning, names):
                text += f" ({short(meaning, _NOTE).rstrip('.')})"
            parts.append(text)
        return f"{line}\n  " + ", ".join(parts)

    @staticmethod
    def _target(table: Table, column: str, fk: ForeignKey, position: int) -> str:
        schema, _, name = fk.references.rpartition(".")
        shown = name if schema == table.schema_name else fk.references
        key = fk.referenced_columns[position]
        return shown if key == column else f"{shown}.{key}"

    # --- Connections ---------------------------------------------------------------

    def composite_joins(self, tables: Collection[str]) -> list[str]:
        """Joins on several columns, which the column list cannot show."""
        return [
            f"- {join_condition(fk)}"
            for fk in self.ontology.catalog.foreign_keys
            if len(fk.columns) > 1 and fk.table in tables and fk.references in tables
        ]

    def connect(self, tables: Sequence[str]) -> list[str]:
        """The tables plus those on the shortest paths between them."""
        result = dict.fromkeys(tables)
        for position, start in enumerate(tables):
            for end in tables[position + 1 :]:
                result.update(dict.fromkeys(self.path(start, end)))
        return list(result)

    def path(self, start: str, end: str) -> list[str]:
        previous: dict[str, str | None] = {start: None}
        queue = deque([(start, 0)])
        while queue:
            table, hops = queue.popleft()
            if table == end:
                path = []
                step: str | None = table
                while step is not None:
                    path.append(step)
                    step = previous[step]
                return path[::-1]
            if hops < _MAX_HOPS:
                for neighbor in sorted(self.structure.neighbors.get(table, ())):
                    if neighbor not in previous:
                        previous[neighbor] = table
                        queue.append((neighbor, hops + 1))
        return []

    def around(self, tables: Sequence[str]) -> list[str]:
        """Every table reachable from these, nearest first, without the tables themselves."""
        seen = dict.fromkeys(tables)
        queue = deque(tables)
        while queue:
            for neighbor in sorted(self.structure.neighbors.get(queue.popleft(), ())):
                if neighbor not in seen:
                    seen[neighbor] = None
                    queue.append(neighbor)
        return list(seen)[len(dict.fromkeys(tables)) :]


def _type(name: str) -> str:
    """``timestamp without time zone`` -> ``timestamp``, and nothing for plain text or ids."""
    base = name.partition("(")[0].strip().casefold()
    return "" if base in _USUAL else _TYPES.get(base, base)


def _mark(position: int) -> str:
    """a, b, ... z, a1, b1, ..."""
    turn, letter = divmod(position, 26)
    return chr(ord("a") + letter) + (str(turn) if turn else "")


def _uses(text: str, mark: str) -> bool:
    return re.search(rf"[\[,] ?{mark}[\],]", text) is not None


def _values(column: Column, table: Table) -> str:
    """The values of a coded column, so that nobody has to guess how a status is spelled."""
    values = coded(column, table.rows)
    if not values:
        return ""
    known = column.profile.distinct if column.profile and column.profile.distinct else len(values)
    shown: list[str] = []
    for value in values[:_VALUES]:
        if shown and len(", ".join([*shown, value])) > _VALUES_LENGTH:
            break
        shown.append(value)
    return "{" + ", ".join(shown) + (", …}" if known > len(shown) else "}")


def _tells(meaning: str, names: Iterable[str]) -> bool:
    """Whether a description says more than the names and codes next to it do."""
    known = {match_key(word) for name in names for word in words(name)}
    said = {match_key(word) for word in words(meaning) if len(word) > 2}
    return len({word for word in said - known - _FILLER if not _like(word, known)}) > 1


def _like(word: str, known: Collection[str]) -> bool:
    """``cust`` stands for ``customer``, ``sbcuststate`` contains ``state``."""
    return any(len(k) > 2 and (word.startswith(k) or word in k) for k in known)


_FILLER = frozenset(
    match_key(word)
    for word in """the and for when was that this with from was were date time code type name
    value record field column identifier number amount unique which whether each one any its
    del della dei delle che data codice tipo nome valore campo numero""".split()  # noqa: SIM905 - a word list
)
