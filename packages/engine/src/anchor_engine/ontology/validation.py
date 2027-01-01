"""Referential integrity of an ontology document.

Validation never calls a model or a database. It answers one question: does
every identifier in the document point at something that exists?
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

from ..errors import OntologyError
from .model import Evidence, Ontology


def _duplicates(kind: str, ids: Iterable[str]) -> list[str]:
    counts = Counter(ids)
    blank = [f"{kind} has an empty id" for id in counts if not id.strip()]
    return blank + [f"duplicate {kind} id: {id}" for id, n in counts.items() if n > 1]


def issues(ontology: Ontology) -> list[str]:
    """Every inconsistency in the document, in a stable order."""
    found: list[str] = []
    catalog = ontology.catalog
    sources = {s.id for s in ontology.sources}
    tables = {t.id: {c.name for c in t.columns} for t in catalog.tables}
    terms = {t.id for t in ontology.terms}
    foreign_keys = {fk.id for fk in catalog.foreign_keys}

    found += _duplicates("source", (s.id for s in ontology.sources))
    found += _duplicates("domain", (d.id for d in ontology.domains))
    found += _duplicates("table", (t.id for t in catalog.tables))
    found += _duplicates("foreign key", (fk.id for fk in catalog.foreign_keys))
    found += _duplicates("term", (t.id for t in ontology.terms))
    found += _duplicates("attribute", (a.id for t in ontology.terms for a in t.attributes))
    found += _duplicates("relationship", (r.id for r in ontology.relationships))
    found += _duplicates("metric", (m.id for m in ontology.metrics))
    found += _duplicates("rule", (r.id for r in ontology.rules))

    def evidence(owner: str, items: list[Evidence]) -> None:
        for item in items:
            if item.source not in sources:
                found.append(f"{owner} cites unknown source {item.source}")
            if not item.quote.strip():
                found.append(f"{owner} has evidence without a quote")

    domains = {domain.id for domain in ontology.domains}
    for domain in ontology.domains:
        for document in domain.documents:
            if document not in sources:
                found.append(f"domain {domain.id} lists unknown document {document}")
    for kind, owned in (
        ("term", ontology.terms),
        ("metric", ontology.metrics),
        ("rule", ontology.rules),
    ):
        for item in owned:
            if item.domain is not None and item.domain not in domains:
                found.append(f"{kind} {item.id} belongs to unknown domain {item.domain}")

    for table in catalog.tables:
        if table.source not in sources:
            found.append(f"table {table.id} belongs to unknown source {table.source}")
        if not table.columns:
            found.append(f"table {table.id} has no columns")
        if len(tables[table.id]) != len(table.columns):
            found.append(f"table {table.id} has duplicate column names")
        for column in table.primary_key:
            if column not in tables[table.id]:
                found.append(f"table {table.id} primary key uses unknown column {column}")

    for fk in catalog.foreign_keys:
        if len(fk.columns) != len(fk.referenced_columns) or not fk.columns:
            found.append(f"foreign key {fk.id} has mismatched columns")
        for table_id, columns in ((fk.table, fk.columns), (fk.references, fk.referenced_columns)):
            if table_id not in tables:
                found.append(f"foreign key {fk.id} uses unknown table {table_id}")
                continue
            for column in columns:
                if column not in tables[table_id]:
                    found.append(f"foreign key {fk.id} uses unknown column {table_id}.{column}")

    for term in ontology.terms:
        if not term.name.strip():
            found.append(f"term {term.id} has no name")
        for table_id in term.tables:
            if table_id not in tables:
                found.append(f"term {term.id} represents unknown table {table_id}")
        for attribute in term.attributes:
            if attribute.column not in tables.get(attribute.table, ()):
                found.append(
                    f"attribute {attribute.id} maps unknown column "
                    f"{attribute.table}.{attribute.column}"
                )
        evidence(f"term {term.id}", term.evidence)

    for relationship in ontology.relationships:
        for end in (relationship.from_term, relationship.to_term):
            if end not in terms:
                found.append(f"relationship {relationship.id} uses unknown term {end}")
        for fk_id in relationship.foreign_keys:
            if fk_id not in foreign_keys:
                found.append(f"relationship {relationship.id} uses unknown foreign key {fk_id}")
        if relationship.through is not None and relationship.through not in tables:
            found.append(
                f"relationship {relationship.id} goes through unknown table {relationship.through}"
            )
        evidence(f"relationship {relationship.id}", relationship.evidence)

    for metric in ontology.metrics:
        if not (metric.sql or "").strip() and not (metric.formula or "").strip():
            found.append(f"metric {metric.id} has neither SQL nor a formula")
        if metric.term is not None and metric.term not in terms:
            found.append(f"metric {metric.id} belongs to unknown term {metric.term}")
        for table_id in metric.tables:
            if table_id not in tables:
                found.append(f"metric {metric.id} reads unknown table {table_id}")
        evidence(f"metric {metric.id}", metric.evidence)

    rules = {rule.id for rule in ontology.rules}
    for rule in ontology.rules:
        if rule.superseded_by is not None and rule.superseded_by not in rules - {rule.id}:
            found.append(f"rule {rule.id} is replaced by unknown rule {rule.superseded_by}")
        if not rule.statement.strip():
            found.append(f"rule {rule.id} has no statement")
        for term_id in rule.terms:
            if term_id not in terms:
                found.append(f"rule {rule.id} mentions unknown term {term_id}")
        evidence(f"rule {rule.id}", rule.evidence)

    return found


def check(ontology: Ontology) -> None:
    """Raise :class:`OntologyError` unless the document is consistent."""
    found = issues(ontology)
    if found:
        raise OntologyError("Ontology is internally inconsistent.", issues=found)
