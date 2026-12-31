"""Semantics that follow from the schema alone, without a model.

These heuristics are the deterministic baseline of every build. A model, when one
is configured, rewrites names and descriptions on top of this structure; it never
changes which tables, columns and keys exist.
"""

from __future__ import annotations

from collections import Counter

from ..ontology.model import (
    Attribute,
    Catalog,
    Column,
    ForeignKey,
    Relationship,
    Role,
    Table,
    Term,
)
from ..ontology.naming import humanize, match_key, slugify, unique
from ..sources.base import DataSource
from .context import BuildContext

_GENERIC_KEYS = frozenset({"id", "uuid", "key", "code", "name", "number", "no", "pk"})
_MAX_INCLUSION_CHECKS = 300


def family(type_name: str) -> str:
    """A coarse type family: values of different families never join."""
    name = type_name.lower()
    if "uuid" in name:
        return "uuid"
    if "bool" in name:
        return "bool"
    if "int" in name or "serial" in name:
        return "integer"
    if any(word in name for word in ("numeric", "decimal", "real", "double", "float", "money")):
        return "number"
    if any(word in name for word in ("date", "time")):
        return "time"
    if any(word in name for word in ("char", "text", "string", "citext")):
        return "text"
    return "other"


def foreign_key_columns(table: Table, catalog: Catalog) -> set[str]:
    return {c for fk in catalog.foreign_keys if fk.table == table.id for c in fk.columns}


def is_junction(table: Table, catalog: Catalog) -> bool:
    """A table whose identity is exactly two foreign keys: a many-to-many link."""
    keys = [fk for fk in catalog.foreign_keys if fk.table == table.id]
    if len(keys) != 2:
        return False
    linked = {column for fk in keys for column in fk.columns}
    identity = set(table.primary_key) or {column.name for column in table.columns}
    return identity == linked


def has_payload(table: Table, catalog: Catalog) -> bool:
    """True when the table stores something besides its foreign keys."""
    return bool({c.name for c in table.columns} - foreign_key_columns(table, catalog))


def column_role(table: Table, column: Column, linked: set[str]) -> Role:
    name = column.name.lower()
    kind = family(column.type)
    if column.name in linked:
        return "foreign_key"
    if column.name in table.primary_key:
        return "identifier"
    if kind == "bool" or name.startswith(("is_", "has_")):
        return "flag"
    if kind == "time":
        return "timestamp"
    if kind in ("integer", "number"):
        return (
            "identifier" if name == "id" or name.endswith(("_id", "_key", "_code")) else "measure"
        )
    if kind == "text":
        distinct = column.profile.distinct if column.profile else None
        rows = table.rows or 0
        if distinct is not None and (distinct <= 50 or (rows and distinct * 10 <= rows)):
            return "dimension"
        return "text"
    return "other"


def baseline_term(table: Table, catalog: Catalog, taken: set[str]) -> Term:
    """The term a table gets when nothing but its schema is known."""
    linked = foreign_key_columns(table, catalog)
    term_id = unique(slugify(humanize(table.name, singular=True), fallback="table"), taken)
    taken.add(term_id)
    junction = is_junction(table, catalog)
    return Term(
        id=term_id,
        name=humanize(table.name, singular=True),
        kind="bridge" if junction else "entity",
        description=table.description or f"A record in {table.id}.",
        tables=[table.id],
        attributes=[
            Attribute(
                id=f"{term_id}.{slugify(column.name, fallback='column')}",
                name=humanize(column.name),
                description=column.description,
                table=table.id,
                column=column.name,
                role=column_role(table, column, linked),
            )
            for column in table.columns
        ],
        origin="schema",
    )


def baseline_terms(catalog: Catalog) -> dict[str, Term]:
    """One term per table, keyed by table id. Pure link tables get no term."""
    taken: set[str] = set()
    terms: dict[str, Term] = {}
    for table in catalog.tables:
        if is_junction(table, catalog) and not has_payload(table, catalog):
            continue
        terms[table.id] = baseline_term(table, catalog, taken)
    return terms


def _name_suggests(column: str, parent: Table, key: str) -> bool:
    """``customer_id`` suggests ``customers.id``; so does ``billing_customer_id``."""
    column_key, parent_key, key_key = match_key(column), match_key(parent.name), match_key(key)
    if not column_key or not parent_key:
        return False
    if column.lower() == key.lower():
        return key_key not in _GENERIC_KEYS
    targets = {f"{parent_key} {key_key}", f"{parent_key} id"}
    return any(column_key == target or column_key.endswith(" " + target) for target in targets)


def infer_foreign_keys(ctx: BuildContext, source: DataSource, catalog: Catalog) -> list[ForeignKey]:
    """Joins the schema does not declare, kept only when the data confirms them.

    A candidate needs a column whose name points at another table's single-column
    primary key and a compatible type. It is accepted only if every sampled value
    of the column exists in that key.
    """
    declared = {(fk.table, column) for fk in catalog.foreign_keys for column in fk.columns}
    parents = [t for t in catalog.tables if len(t.primary_key) == 1 and t.kind == "table"]
    candidates: list[tuple[Table, Column, Table, str]] = []
    for table in catalog.tables:
        for column in table.columns:
            if (table.id, column.name) in declared:
                continue
            for parent in parents:
                key = parent.primary_key[0]
                key_column = parent.column(key)
                if parent.id == table.id or key_column is None:
                    continue
                if family(column.type) != family(key_column.type):
                    continue
                if _name_suggests(column.name, parent, key):
                    candidates.append((table, column, parent, key))

    accepted: dict[tuple[str, str], list[ForeignKey]] = {}
    for table, column, parent, key in candidates[:_MAX_INCLUSION_CHECKS]:
        ctx.checkpoint()
        result = source.inclusion(
            (table.schema_name, table.name, column.name),
            (parent.schema_name, parent.name, key),
        )
        if result is None:
            continue
        sampled, found = result
        if sampled == 0 or found != sampled:
            continue
        accepted.setdefault((table.id, column.name), []).append(
            ForeignKey(
                id=f"{table.id}.{column.name}",
                table=table.id,
                columns=[column.name],
                references=parent.id,
                referenced_columns=[key],
                origin="inferred",
                confidence=1.0 if sampled >= 20 else 0.8,
            )
        )
    # A column that fits several parents equally well is ambiguous: keep none.
    return [options[0] for options in accepted.values() if len(options) == 1]


def relationships(catalog: Catalog, terms: dict[str, Term]) -> list[Relationship]:
    """Relationships implied by keys: one per foreign key, plus many-to-many links."""
    tables = {table.id: table for table in catalog.tables}
    pairs = Counter(
        (terms[fk.table].id, terms[fk.references].id)
        for fk in catalog.foreign_keys
        if fk.table in terms and fk.references in terms
    )
    result: list[Relationship] = []
    taken: set[str] = set()
    for fk in catalog.foreign_keys:
        child, parent = terms.get(fk.table), terms.get(fk.references)
        if child is None or parent is None:
            continue
        base = f"{child.id}__{parent.id}"
        if pairs[(child.id, parent.id)] > 1:
            base += "__" + slugify("_".join(fk.columns))
        relationship_id = unique(base, taken)
        taken.add(relationship_id)
        table = tables[fk.table]
        one_to_one = bool(table.primary_key) and set(table.primary_key) == set(fk.columns)
        optional = any(
            (column := table.column(name)) is not None and column.nullable for name in fk.columns
        )
        count = "at most one" if optional else "exactly one"
        result.append(
            Relationship(
                id=relationship_id,
                name="corresponds to" if one_to_one else "belongs to",
                description=(
                    f"Each {child.name.lower()} references {count} {parent.name.lower()} "
                    f"through {', '.join(fk.columns)}."
                ),
                from_term=child.id,
                to_term=parent.id,
                cardinality="one_to_one" if one_to_one else "many_to_one",
                foreign_keys=[fk.id],
                origin="schema",
            )
        )
    for table in catalog.tables:
        if not is_junction(table, catalog):
            continue
        first, second = (fk for fk in catalog.foreign_keys if fk.table == table.id)
        left, right = terms.get(first.references), terms.get(second.references)
        if left is None or right is None:
            continue
        relationship_id = unique(f"{left.id}__{right.id}__via_{slugify(table.name)}", taken)
        taken.add(relationship_id)
        result.append(
            Relationship(
                id=relationship_id,
                name="is linked to",
                description=(
                    f"A {left.name.lower()} can be linked to many {right.name.lower()} records "
                    f"and the reverse, through {table.id}."
                ),
                from_term=left.id,
                to_term=right.id,
                cardinality="many_to_many",
                foreign_keys=[first.id, second.id],
                through=table.id,
                origin="schema",
            )
        )
    return result
