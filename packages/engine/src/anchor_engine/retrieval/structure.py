"""What belongs to what in an ontology, worked out once and shared by every look-up."""

from __future__ import annotations

import re
from collections import defaultdict

from ..ontology.model import Column, ForeignKey, Ontology, Rule, Term

# A column with more different values holds data, not codes.
_CODED = 24
_NOT_A_CODE = re.compile(r"[\d.,:\-+ TZ]+|true|false", re.IGNORECASE)


def coded(column: Column, rows: int | None = None) -> list[str]:
    """The values of a column that holds codes or categories, as far as they are known."""
    profile = column.profile
    if profile is None or profile.distinct is None or profile.distinct > _CODED:
        return []
    # A different value on every row is a name or an identifier, unless the table itself is
    # a short list: the code of each sales channel, for example.
    if rows is not None and rows > _CODED and profile.distinct >= rows:
        return []
    values = [value for value in profile.examples if value]
    plain = all(_NOT_A_CODE.fullmatch(value) for value in values)
    return [] if plain or any(len(value) > 40 for value in values) else values


class Structure:
    """What belongs to what in one ontology. Worked out once, shared by every look-up."""

    def __init__(self, ontology: Ontology):
        self.ontology = ontology
        self.sources = {source.id: source.name for source in ontology.sources}
        self.domains = {domain.id: domain for domain in ontology.domains}
        self.tables = {table.id: table for table in ontology.catalog.tables}
        self._home = {schema: domain.id for domain in ontology.domains for schema in domain.schemas}
        self.rules = {rule.id: rule for rule in ontology.rules}
        # Rules in force that hold for every figure, by the part of the organization.
        self.always: defaultdict[str | None, list[Rule]] = defaultdict(list)
        for rule in ontology.rules:
            if rule.always and rule.superseded_by is None:
                self.always[rule.domain].append(rule)
        self.tables_of = {term.id: term.tables for term in ontology.terms}
        self.owner: dict[str, Term] = {}
        for term in ontology.terms:
            for table in term.tables:
                self.owner.setdefault(table, term)
        self.keys: defaultdict[str, list[ForeignKey]] = defaultdict(list)
        self.neighbors: defaultdict[str, set[str]] = defaultdict(set)
        for fk in ontology.catalog.foreign_keys:
            self.keys[fk.table].append(fk)
            self.neighbors[fk.table].add(fk.references)
            self.neighbors[fk.references].add(fk.table)

    def domain_of(self, table: str) -> str | None:
        """The part of the organization whose schema holds a table."""
        return self._home.get(table.rpartition(".")[0])
