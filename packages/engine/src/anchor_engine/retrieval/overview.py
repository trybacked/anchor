"""The ontology at a glance: all of it when it is small, a map of it when it is not.

An agent that works for a small organization is best served by reading everything once.
Past a certain size that stops being true, so the same call returns a map instead: which
parts there are, what is defined in each, and what always applies.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from ..ontology.model import Metric, Ontology, Term
from .entries import Entries
from .lookup import MAX_BUDGET, MIN_BUDGET, Page, tables_title
from .structure import Structure

DEFAULT_OVERVIEW = 30_000
_WHOLE = (
    "This is the whole ontology: every definition, measure, rule and table. "
    "What is not here is not defined."
)
_MAP = "This ontology is too large to read at once. Look up each question with its own words."


@dataclass(frozen=True)
class Overview:
    text: str
    # Whether the text holds everything, or is a map to look things up with.
    complete: bool


def overview(ontology: Ontology, *, budget: int = DEFAULT_OVERVIEW) -> Overview:
    """The whole ontology as text if it fits in ``budget`` characters, a map otherwise."""
    budget = min(max(budget, MIN_BUDGET), MAX_BUDGET)
    page = Page(budget - len(_WHOLE))
    write = Entries(Structure(ontology))
    if _everything(page, write) and len(sources := write.legend(page.text())) < budget:
        return Overview("\n\n".join(filter(None, [_WHOLE, page.text(), sources])), complete=True)
    page = Page(budget - len(_MAP))
    _map(page, Entries(Structure(ontology)))
    return Overview(f"{_MAP}\n\n{page.text()}", complete=False)


def _concepts(terms: Iterable[Term]) -> list[Term]:
    """Terms that say more than the table they stand for."""
    return [term for term in terms if not term.tables or term.evidence]


def _everything(page: Page, write: Entries) -> bool:
    ontology = write.ontology
    rules = [rule for rule in ontology.rules if rule.superseded_by is None]
    always = [rule for rule in rules if rule.always]
    ordered = [*always, *(rule for rule in rules if not rule.always)]
    # An older rule can still hold for what the newer one does not mention.
    ordered += [rule for rule in ontology.rules if rule.superseded_by is not None]
    numbers = {rule.id: number for number, rule in enumerate(ordered, start=1)}
    blocks: list[tuple[str, str]] = [
        *(("DEFINITIONS", write.term(term)) for term in _concepts(ontology.terms)),
        *(
            ("MEASURES", write.metric(metric, brief=metric.origin != "document"))
            for metric in sorted(ontology.metrics, key=lambda m: m.origin != "document")
        ),
        *(
            (
                "ALWAYS APPLIES" if rule.always else "RULES",
                write.rule(rule, numbers[rule.id], numbers),
            )
            for rule in ordered
        ),
        *(
            (tables_title(table.schema_name), write.table(table))
            for table in ontology.catalog.tables
        ),
        *(("JOINS", join) for join in write.composite_joins(write.tables)),
    ]
    return all(page.add(title, block) for title, block in blocks)


def _map(page: Page, write: Entries) -> None:
    ontology = write.ontology
    counts = (
        f"{len(ontology.terms)} terms, {len(ontology.metrics)} measures, "
        f"{len(ontology.rules)} rules, {len(ontology.catalog.tables)} tables."
    )
    page.add("SIZE", counts)
    for domain in ontology.domains:
        names = f" (also: {', '.join(domain.aliases)})" if domain.aliases else ""
        schemas = f" Database schema: {', '.join(domain.schemas)}." if domain.schemas else ""
        page.add(
            "PARTS WITH THEIR OWN VOCABULARY: name the one you ask about",
            f"- {domain.name}{names}.{schemas}",
        )
    standing = [rule for rule in ontology.rules if rule.always and rule.superseded_by is None]
    for rule in standing:
        if rule.domain is None:
            page.add("ALWAYS APPLIES", f"- {rule.statement}", optional=True)
    official = [metric for metric in ontology.metrics if metric.origin == "document"]
    _names(page, write, "OFFICIAL MEASURES", official)
    _names(page, write, "TERMS DEFINED", _concepts(ontology.terms))


def _names(page: Page, write: Entries, title: str, entries: Sequence[Term | Metric]) -> None:
    """Names only, one line for each part of the organization."""
    for place in dict.fromkeys([None, *write.domains]):
        names = [entry.name for entry in entries if entry.domain == place]
        label = f"{write.domains[place].name}: " if place else ""
        if names:
            page.add(title, f"- {label}{', '.join(names)}", optional=True)
