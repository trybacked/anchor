"""Meaning on top of structure: terms, relationships and rules.

The schema fixes which tables and keys exist. This stage decides what they mean:
a model names and describes each table and column, documents contribute cited
definitions, and concepts that only exist in documents become terms of their own.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from ..errors import ModelError
from ..ontology.model import Attribute, Catalog, Domain, Relationship, Rule, Table, Term
from ..ontology.naming import match_key, slugify, unique, words
from ..ontology.render import join_condition, table_block
from . import prompts
from .context import BuildContext
from .knowledge import Concept, DocumentedMetric, Knowledge, _merge_evidence
from .schema import baseline_terms

_MAX_CONCEPTS_PER_TABLE = 8
_RELATIONSHIP_BATCH = 40
_MAX_SYNONYMS = 8


def _vocabulary(texts: Iterable[str]) -> set[str]:
    return {key for text in texts for word in words(text) if (key := match_key(word))}


def _candidates(table: Table, concepts: list[Concept]) -> list[Concept]:
    """Glossary concepts worth showing next to a table: those sharing its words."""
    if len(concepts) <= _MAX_CONCEPTS_PER_TABLE:
        return concepts
    vocabulary = _vocabulary([table.name, table.description, *(c.name for c in table.columns)])
    scored = []
    for concept in concepts:
        overlap = len(vocabulary & _vocabulary([concept.name, *concept.synonyms]))
        if overlap:
            scored.append((overlap, concept))
    scored.sort(key=lambda item: -item[0])
    return [concept for _, concept in scored[:_MAX_CONCEPTS_PER_TABLE]]


def _link(term: Term, concept: Concept) -> Term:
    """Fold a document concept into the term that represents it."""
    concept.linked = True
    taken = {match_key(term.name), *(match_key(s) for s in term.synonyms)}
    synonyms = list(term.synonyms)
    for name in (concept.name, *concept.synonyms):
        key = match_key(name)
        if key and key not in taken:
            taken.add(key)
            synonyms.append(name)
    update: dict[str, object] = {
        "synonyms": synonyms[:_MAX_SYNONYMS],
        "domain": term.domain or concept.domain,
        "evidence": _merge_evidence(term.evidence, concept.evidence),
    }
    if term.origin == "schema" and concept.definition.strip():
        # No model described this table, so the company's own words are the best definition.
        update["description"] = concept.definition.strip()
        update["origin"] = "document"
    return term.model_copy(update=update)


def _apply(term: Term, reply: prompts.TableSemantics, table: Table, shown: list[Concept]) -> Term:
    """Merge a model's description of a table into its baseline term."""
    described = {item.column: item for item in reply.attributes}
    attributes: list[Attribute] = []
    for attribute in term.attributes:
        item = described.get(attribute.column)
        if item is None:
            attributes.append(attribute)
            continue
        attributes.append(
            attribute.model_copy(
                update={
                    "name": item.name.strip() or attribute.name,
                    "description": item.description.strip() or attribute.description,
                    # Keys are facts of the schema; a model does not overrule them.
                    "role": attribute.role
                    if attribute.role in ("foreign_key", "identifier")
                    else item.role,
                    "unit": item.unit.strip() or None,
                }
            )
        )
    synonyms = [s.strip() for s in reply.synonyms if s.strip()][:_MAX_SYNONYMS]
    updated = term.model_copy(
        update={
            "name": reply.name.strip() or term.name,
            "kind": term.kind if term.kind == "bridge" else reply.kind,
            "description": reply.description.strip() or term.description,
            "synonyms": [s for s in synonyms if match_key(s) != match_key(reply.name)],
            "attributes": attributes,
            "origin": "model",
        }
    )
    by_key = {match_key(c.name): c for c in shown}
    for name in reply.concepts:
        concept = by_key.get(match_key(name))
        if concept is not None and concept.kind != "metric":
            updated = _link(updated, concept)
    return updated


def build_terms(
    ctx: BuildContext, catalog: Catalog, knowledge: Knowledge, domains: Sequence[Domain] = ()
) -> dict[str, Term]:
    """Terms for every table, keyed by table id."""
    owner = {schema: domain.id for domain in domains for schema in domain.schemas}
    tables = {table.id: table for table in catalog.tables}
    terms = {
        id: term.model_copy(update={"domain": owner.get(tables[id].schema_name)})
        for id, term in baseline_terms(catalog).items()
    }
    concepts = [c for c in knowledge.concepts if c.kind != "metric"]
    # A table is described with the words of its own part and those of everyone.
    glossary = {
        domain: [c for c in concepts if c.domain in (None, domain)]
        for domain in {term.domain for term in terms.values()}
    }

    if ctx.uses_model and terms:

        def describe(table_id: str) -> tuple[str, Term, ModelError | None]:
            table, term = tables[table_id], terms[table_id]
            shown = _candidates(table, glossary[term.domain])
            prompt = table_block(table, catalog)
            if shown:
                prompt += "\n\nGlossary concepts from the company's documents:\n" + "\n".join(
                    f"- {c.name}: {c.definition}" for c in shown
                )
            try:
                reply = ctx.ask(
                    system=prompts.system(
                        prompts.TABLE,
                        language=ctx.options.language,
                        instructions=ctx.options.instructions,
                    ),
                    prompt=prompt,
                    output=prompts.TableSemantics,
                )
            except ModelError as error:
                if error.status in (401, 403):
                    raise
                return table_id, term, error
            return table_id, _apply(term, reply, table, shown), None

        results = ctx.map(describe, list(terms), stage="compiling", step="terms")
        errors = [error for _, _, error in results if error is not None]
        if errors and len(errors) * 2 > len(results):
            raise errors[-1]
        if errors:
            ctx.warn(
                f"{len(errors)} tables kept schema-derived descriptions: the model request failed."
            )
        terms = {table_id: term for table_id, term, _ in results}

    # Names are evidence too: a concept called like a table describes that table.
    by_name: dict[tuple[str | None, str], str] = {}
    for table_id, term in terms.items():
        for name in (term.name, tables[table_id].name, *term.synonyms):
            by_name.setdefault((term.domain, match_key(name)), table_id)
    for concept in concepts:
        if concept.linked:
            continue
        for name in (concept.name, *concept.synonyms):
            matched = by_name.get((concept.domain, match_key(name)))
            if matched is not None:
                terms[matched] = _link(terms[matched], concept)
                break
    return terms


def concept_terms(knowledge: Knowledge, taken: set[str]) -> list[Term]:
    """Terms for concepts the documents define but no table records."""
    result = []
    documented = {
        (metric.domain, match_key(name)): metric
        for metric in knowledge.metrics
        for name in (metric.name, *metric.synonyms)
    }
    for concept in knowledge.concepts:
        if concept.linked:
            continue
        if concept.kind == "metric":
            # A measure belongs with the metrics, not the vocabulary of things.
            key = concept.domain, match_key(concept.name)
            metric = documented.get(key)
            if metric is None:
                metric = DocumentedMetric(
                    name=concept.name,
                    definition=concept.definition,
                    formula="",
                    unit="",
                    evidence=concept.evidence,
                    domain=concept.domain,
                )
                knowledge.metrics.append(metric)
                documented[key] = metric
            metric.synonyms = list(dict.fromkeys([*metric.synonyms, *concept.synonyms]))
            continue
        term_id = slugify(concept.name, fallback="concept")
        if term_id in taken and concept.domain:
            term_id = f"{concept.domain}_{term_id}"
        term_id = unique(term_id, taken)
        taken.add(term_id)
        result.append(
            Term(
                id=term_id,
                name=concept.name,
                kind="concept",
                description=concept.definition,
                synonyms=concept.synonyms[:_MAX_SYNONYMS],
                domain=concept.domain,
                evidence=concept.evidence,
                origin="document",
            )
        )
    return result


class TermIndex:
    """Resolve a name written in a document to a term id. What a word means in one part of
    the organization is looked up there first, and never in another part."""

    def __init__(self, terms: Iterable[Term]):
        self._ids: dict[tuple[str | None, str], str] = {}
        for term in terms:
            for name in (term.name, term.id, *term.synonyms):
                self._ids.setdefault((term.domain, match_key(name)), term.id)

    def resolve(self, name: str, domain: str | None = None) -> str | None:
        key = match_key(name)
        return self._ids.get((domain, key)) or self._ids.get((None, key))

    def resolve_all(self, names: Iterable[str], domain: str | None = None) -> list[str]:
        found = (self.resolve(name, domain) for name in names)
        return list(dict.fromkeys(id for id in found if id is not None))


def describe_relationships(
    ctx: BuildContext,
    relationships: list[Relationship],
    terms: list[Term],
    catalog: Catalog,
    knowledge: Knowledge,
) -> tuple[list[Relationship], list[Rule]]:
    """Name relationships in business language and attach what documents say.

    A documented relationship between two related terms becomes evidence on that
    relationship. One that the schema does not realize is kept as a rule, so
    nothing a document states is lost.
    """
    index = TermIndex(terms)
    names = {term.id: term for term in terms}
    fks = {fk.id: fk for fk in catalog.foreign_keys}
    leftover: list[Rule] = []
    taken: set[str] = set()

    updated = list(relationships)
    for relation in knowledge.relations:
        subject = index.resolve(relation.subject, relation.domain)
        target = index.resolve(relation.object, relation.domain)
        position = next(
            (
                i
                for i, r in enumerate(updated)
                if subject and target and {r.from_term, r.to_term} == {subject, target}
            ),
            None,
        )
        if position is not None:
            current = updated[position]
            updated[position] = current.model_copy(
                update={"evidence": _merge_evidence(current.evidence, relation.evidence)}
            )
            continue
        statement = f"{relation.subject} {relation.predicate} {relation.object}."
        if relation.description:
            statement += f" {relation.description}"
        rule_id = unique(slugify(statement)[:60].strip("_") or "rule", taken)
        taken.add(rule_id)
        leftover.append(
            Rule(
                id=rule_id,
                statement=statement,
                terms=[i for i in (subject, target) if i],
                domain=relation.domain,
                evidence=relation.evidence,
            )
        )

    if not (ctx.uses_model and updated):
        return updated, leftover

    def lines(batch: list[Relationship]) -> str:
        rows = []
        for r in batch:
            joins = "; ".join(join_condition(fks[i]) for i in r.foreign_keys if i in fks)
            through = f" through {r.through}" if r.through else ""
            rows.append(
                f"- {r.id}: {names[r.from_term].name} -> {names[r.to_term].name} "
                f"({r.cardinality}{through}) join {joins}"
            )
        return "\n".join(rows)

    # Each request carries what concerns its own relationships, not the whole glossary.
    documented = [
        (
            {index.resolve(r.subject, r.domain), index.resolve(r.object, r.domain)},
            f"- {r.subject} {r.predicate} {r.object}: {r.description}",
        )
        for r in knowledge.relations
    ]
    batches = [
        updated[i : i + _RELATIONSHIP_BATCH] for i in range(0, len(updated), _RELATIONSHIP_BATCH)
    ]

    def name_batch(batch: list[Relationship]) -> dict[str, prompts.RelationshipText]:
        ends = dict.fromkeys(id for r in batch for id in (r.from_term, r.to_term))
        glossary = "\n".join(
            f"- {names[id].name}: {names[id].description}" for id in ends if names[id].description
        )
        prompt = f"Terms:\n{glossary}\n\nRelationships:\n{lines(batch)}"
        if stated := [line for about, line in documented if about & ends.keys()]:
            prompt += "\n\nRelationships stated in the company's documents:\n" + "\n".join(stated)
        try:
            reply = ctx.ask(
                system=prompts.system(
                    prompts.RELATIONSHIPS,
                    language=ctx.options.language,
                    instructions=ctx.options.instructions,
                ),
                prompt=prompt,
                output=prompts.RelationshipTexts,
            )
        except ModelError as error:
            if error.status in (401, 403):
                raise
            ctx.warn("Some relationships kept schema-derived names: the model request failed.")
            return {}
        return {item.id: item for item in reply.relationships}

    texts: dict[str, prompts.RelationshipText] = {}
    for batch_texts in ctx.map(name_batch, batches, stage="compiling", step="relationships"):
        texts.update(batch_texts)
    result = []
    for relationship in updated:
        text = texts.get(relationship.id)
        if text is None or not text.name.strip():
            result.append(relationship)
            continue
        result.append(
            relationship.model_copy(
                update={
                    "name": text.name.strip(),
                    "description": text.description.strip() or relationship.description,
                    "origin": "model",
                }
            )
        )
    return result, leftover


def build_rules(knowledge: Knowledge, terms: list[Term], existing: list[Rule]) -> list[Rule]:
    """Documented business rules, linked to the terms they constrain."""
    index = TermIndex(terms)
    taken = {rule.id for rule in existing}
    rules = list(existing)
    for rule in knowledge.rules:
        rule_id = unique(slugify(rule.statement)[:60].strip("_") or "rule", taken)
        taken.add(rule_id)
        rules.append(
            Rule(
                id=rule_id,
                statement=rule.statement,
                terms=index.resolve_all(rule.concepts, rule.domain),
                domain=rule.domain,
                always=rule.always,
                evidence=rule.evidence,
            )
        )
    return rules
