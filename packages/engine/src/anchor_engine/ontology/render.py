"""Render an ontology as compact text for a model to read.

The same rendering is used when the engine writes metrics and when it answers
questions, so a model always sees tables, joins, metrics and rules in one format.
"""

from __future__ import annotations

from collections.abc import Collection

from .model import Catalog, Column, Evidence, ForeignKey, Ontology, Table, Term

_MAX_EXAMPLES = 6


def column_line(table: Table, column: Column, catalog: Catalog, note: str = "") -> str:
    """One column: name, type, key role, join target and observed values."""
    parts = [f"- {column.name} {column.type}"]
    if not column.nullable:
        parts.append("not null")
    if column.name in table.primary_key:
        parts.append("primary key")
    for fk in catalog.foreign_keys:
        if fk.table == table.id and column.name in fk.columns:
            target = fk.referenced_columns[fk.columns.index(column.name)]
            marker = "references" if fk.origin == "declared" else "joins (inferred)"
            parts.append(f"{marker} {fk.references}.{target}")
    line = ", ".join(parts)
    profile = column.profile
    if profile is not None:
        if profile.distinct is not None:
            line += f"; {profile.distinct} distinct"
        if profile.examples:
            line += "; examples: " + ", ".join(profile.examples[:_MAX_EXAMPLES])
    text = note or column.description
    return f"{line} — {text}" if text else line


def table_block(table: Table, catalog: Catalog, term: Term | None = None) -> str:
    """A table with every column, as a model needs it to write correct SQL."""
    size = f", about {table.rows} rows" if table.rows is not None else ""
    title = f"### {table.id} ({table.kind}{size})"
    if term is not None:
        title += f" — term {term.id}: {term.name}"
    lines = [title]
    description = (term.description if term else "") or table.description
    if description:
        lines.append(description)
    notes = {}
    if term is not None:
        notes = {
            a.column: f"{a.name}: {a.description}" if a.description else a.name
            for a in term.attributes
            if a.table == table.id
        }
    lines += [
        column_line(table, column, catalog, notes.get(column.name, "")) for column in table.columns
    ]
    referenced = [
        f"{fk.table}.{'+'.join(fk.columns)}"
        for fk in catalog.foreign_keys
        if fk.references == table.id
    ]
    if referenced:
        lines.append("Referenced by: " + ", ".join(referenced))
    return "\n".join(lines)


def join_condition(fk: ForeignKey) -> str:
    return " AND ".join(
        f"{fk.table}.{child} = {fk.references}.{parent}"
        for child, parent in zip(fk.columns, fk.referenced_columns, strict=True)
    )


def citation(evidence: Evidence, names: dict[str, str]) -> str:
    source = names.get(evidence.source, evidence.source)
    where = f", p. {evidence.page}" if evidence.page else ""
    return f'"{evidence.quote}" ({source}{where})'


def describe(
    ontology: Ontology,
    terms: Collection[str] | None = None,
    rules: Collection[str] | None = None,
) -> str:
    """The ontology as text. ``terms`` narrows it to those terms and their joins, ``rules``
    to those rules."""
    catalog = ontology.catalog
    selected = [t for t in ontology.terms if terms is None or t.id in terms]
    chosen = {t.id for t in selected}
    names = {source.id: source.name for source in ontology.sources}
    by_table: dict[str, Term] = {}
    for term in ontology.terms:
        for table_id in term.tables:
            by_table.setdefault(table_id, term)
    fks = {fk.id: fk for fk in catalog.foreign_keys}

    relationships = [
        r
        for r in ontology.relationships
        if terms is None or r.from_term in chosen or r.to_term in chosen
    ]
    table_ids = {table_id for term in selected for table_id in term.tables}
    for relationship in relationships:
        if relationship.through:
            table_ids.add(relationship.through)
        for fk_id in relationship.foreign_keys:
            if fk_id in fks:
                table_ids.update((fks[fk_id].table, fks[fk_id].references))
    metrics = [
        m
        for m in ontology.metrics
        if terms is None or m.term in chosen or table_ids.intersection(m.tables)
    ]
    for metric in metrics:
        table_ids.update(metric.tables)

    sections: list[str] = []
    tables = [t for t in catalog.tables if terms is None or t.id in table_ids]
    if tables:
        sections.append(
            "## Tables\n\n"
            + "\n\n".join(table_block(t, catalog, by_table.get(t.id)) for t in tables)
        )
    if relationships:
        lines = []
        for r in relationships:
            joins = [join_condition(fks[i]) for i in r.foreign_keys if i in fks]
            through = f" through {r.through}" if r.through else ""
            join = f" | join: {'; '.join(joins)}" if joins else ""
            text = f" — {r.description}" if r.description else ""
            lines.append(
                f"- {r.id}: {r.from_term} {r.name} {r.to_term} ({r.cardinality}{through}){join}{text}"
            )
        sections.append("## Relationships\n\n" + "\n".join(lines))
    if metrics:
        lines = []
        for m in metrics:
            head = f"- {m.id}: {m.name}"
            if m.unit:
                head += f" [{m.unit}]"
            if m.synonyms:
                head += f" (also: {', '.join(m.synonyms)})"
            if m.origin == "model" and m.sql:
                head += " (suggested, not in any document)"
            if m.description:
                head += f" — {m.description}"
            if m.formula:
                head += f"\n  Formula: {m.formula}"
            if m.sql:
                head += "\n  SQL: " + " ".join(m.sql.split())
            lines.append(head)
        sections.append("## Metrics\n\n" + "\n".join(lines))
    kept = [rule for rule in ontology.rules if rules is None or rule.id in rules]
    if kept:
        statements = {rule.id: rule.statement for rule in ontology.rules}
        lines = []
        # What always applies comes first: it is what a reader must not miss.
        for rule in sorted(kept, key=lambda rule: not rule.always):
            newer = statements.get(rule.superseded_by or "")
            lines.append(f"- {rule.statement}" + (f" (REPLACED by: {newer})" if newer else ""))
        sections.append("## Business rules\n\n" + "\n".join(lines))
    definitions = []
    for term in selected:
        if not term.evidence and term.tables:
            continue
        line = f"- {term.id}: {term.name}"
        if term.synonyms:
            line += f" (also: {', '.join(term.synonyms)})"
        if term.description:
            line += f" — {term.description}"
        if term.evidence:
            line += "\n  Source: " + citation(term.evidence[0], names)
        definitions.append(line)
    if definitions:
        sections.append("## Definitions\n\n" + "\n".join(definitions))
    return "\n\n".join(sections)
