"""Everything an agent needs to know for one question, and nothing else.

:func:`look_up` turns a question (or a few words) into a short text: the definitions,
measures, rules, tables and document passages it depends on, each with its source. The
text has a size limit that does not depend on how large the organization is, which is
what lets many agents share one ontology without carrying it around.

Similar words are only the way in. What makes a look-up complete are the links of the
ontology: a definition brings the definitions it rests on, a measure brings its tables and
the rules that speak of it, a table brings the ones it joins, and rules that always hold
come along although no question ever mentions them.

It also says what it does not know. Words that appear nowhere are listed, so an agent
can report that something is undefined instead of guessing.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from ..llm.base import Embedder
from ..ontology.model import Metric, Ontology, Rule, Term
from .entries import Entries, flat
from .index import Kind, SearchIndex, tokenize

DEFAULT_BUDGET = 8000
MIN_BUDGET, MAX_BUDGET = 1000, 60_000
# What is only nice to have stops at this share of the budget.
_COMFORT = 0.75
# A hit much weaker than the best one of its kind is noise.
_RELEVANT = 0.4
_MAX_NAMED, _MAX_SUPPORT, _MAX_TERMS, _MAX_METRICS = 6, 4, 3, 3
# Rules about each thing the question names, rules that resemble it, and all together.
_MAX_LINKED, _MAX_RULES, _MAX_TOPICAL = 3, 6, 10
_MAX_ALWAYS, _MAX_TABLES, _MAX_SEEDS, _MAX_PASSAGES = 12, 12, 4, 2
_FEW = 2
_TERM: tuple[Kind, ...] = ("term",)
# A passage adds nothing when this share of its words is already on the page.
_COVERED = 0.75


@dataclass(frozen=True)
class Context:
    """What the ontology says about a query."""

    query: str
    text: str
    # Ids of what the text contains, in the order it appears.
    terms: list[str] = field(default_factory=list)
    metrics: list[str] = field(default_factory=list)
    rules: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)
    passages: list[str] = field(default_factory=list)
    # Parts of the organization the query names. Nothing from the others is shown.
    domains: list[str] = field(default_factory=list)
    # Terms and metrics the query mentions by name or synonym.
    named: list[str] = field(default_factory=list)
    # Words of the query found nowhere in the ontology, its documents or its data.
    unknown: list[str] = field(default_factory=list)
    # Whether something relevant was left out to respect the size limit.
    truncated: bool = False


class Page:
    """Text built block by block, never longer than the budget."""

    def __init__(self, budget: int):
        self._left = budget
        self._spare = budget - int(budget * _COMFORT)
        self._sections: list[tuple[str, list[str]]] = []
        self.truncated = False

    def section(self, title: str) -> None:
        """Fix the place of a section, whatever is written first."""
        self._sections.append((title, []))

    def add(self, title: str, block: str, *, optional: bool = False) -> bool:
        """Write a block if it fits. An ``optional`` one leaves room to spare, and leaving
        it out is no loss."""
        lines = next((lines for name, lines in self._sections if name == title), None)
        cost = len(block) + 1 + (0 if lines else len(title) + 2)
        if cost > self._left - (self._spare if optional else 0):
            self.truncated = self.truncated or not optional
            return False
        if lines is None:
            lines = []
            self._sections.append((title, lines))
        lines.append(block)
        self._left -= cost
        return True

    def text(self) -> str:
        return "\n\n".join("\n".join([title, *lines]) for title, lines in self._sections if lines)


class _Lookup:
    """The choice of what belongs to one question."""

    def __init__(
        self, query: str, ontology: Ontology, index: SearchIndex, embedder: Embedder | None
    ):
        self.query = query
        self.ontology = ontology
        self.index = index
        self.structure = index.structure
        self.entries = Entries(self.structure)
        self.domains = index.domains(query)
        self.entries.home = self.domains[0] if len(self.domains) == 1 else None
        self.asked = index.asked(query)
        self._similarity = index.similarity(self.asked, embedder)
        self.named = index.named(query, self.domains or None)[:_MAX_NAMED]
        # Measures whose calculation is already inside the query of a named one.
        self.implied: set[str] = set()
        self.named += self._support()
        self.named_terms = self._ids("term")
        self.named_metrics = self._ids("metric")
        self.metrics = self._metrics()
        self.terms = self._terms()
        self.rules = self._rules()
        self.always = self._always()
        self.seeds = self._seeds()
        self.explained = {
            table
            for m in self.metrics
            if m.id in self.named_metrics and m.sql
            for table in m.tables
        }
        self.tables = self._tables()

    def _ids(self, kind: Kind) -> list[str]:
        return [id for key in self.named for k, _, id in [key.partition(":")] if k == kind]

    def best(self, kind: Kind, limit: int) -> list[str]:
        return self.index.relevant(
            self.asked,
            kind,
            limit=limit,
            floor=_RELEVANT,
            similarity=self._similarity,
            domains=self.domains or None,
        )

    def _defined(self) -> list[tuple[str, Term | Metric]]:
        """What the question names and somebody had to define: not a thing that is a table."""
        entries = ((key, _entry(self.ontology, key)) for key in self.named)
        return [
            (key, entry)
            for key, entry in entries
            if entry is not None and not (isinstance(entry, Term) and entry.tables)
        ]

    def _support(self) -> list[str]:
        """What the named definitions rest on: "over-seated" needs "seats in use"."""
        found: dict[str, None] = {}
        for key, entry in self._defined():
            # "Who is over-seated?" is answered by the measure of over-seated customers. A word
            # that half of the measures contain ("customer") points to none of them.
            if len(measures := self.index.measures_about(key)) <= _FEW:
                found.update(dict.fromkeys(f"metric:{id}" for id in measures))
            text = f"{entry.description} {getattr(entry, 'formula', None) or ''}"
            for other in self.index.named(text, (entry.domain,) if entry.domain else None):
                support = _entry(self.ontology, other)
                # A thing with a table ("customer") is known by its table.
                if support is None or (isinstance(support, Term) and support.tables):
                    continue
                found[other] = None
                if isinstance(entry, Metric) and entry.sql and isinstance(support, Metric):
                    self.implied.add(support.id)
        return [key for key in found if key not in self.named][:_MAX_SUPPORT]

    def _metrics(self) -> list[Metric]:
        # A question that names its measure is not asking about others like it.
        others = [] if self.named_metrics else self.best("metric", _MAX_METRICS)
        ids = dict.fromkeys([*self.named_metrics, *others])
        return [m for m in map(self.ontology.metric, ids) if m is not None]

    def _terms(self) -> list[Term]:
        found = [t for t in map(self.ontology.term, self.best("term", _MAX_TERMS)) if t]
        named = [t for t in map(self.ontology.term, self.named_terms) if t]
        # Next to what the question names, a concept that is only similar is a distraction.
        others = [t for t in found if t not in named and (t.tables or not named)]
        return [*named, *others]

    def _rules(self) -> list[Rule]:
        known = self.entries.rules
        # Rules about what the question names come first, although worded in another way:
        # those written next to the definition, then the others.
        linked: dict[str, None] = {}
        for key, entry in self._defined():
            home = {item.source for item in entry.evidence}
            about = [known[id] for id in self.index.rules_about(key)]
            about.sort(key=lambda r: home.isdisjoint(item.source for item in r.evidence))
            linked.update(dict.fromkeys(rule.id for rule in about[:_MAX_LINKED]))
        ids = dict.fromkeys([*linked, *self.best("rule", _MAX_RULES)])
        rules = [known[id] for id in ids][:_MAX_TOPICAL]
        # A rule that was changed never travels without the one that changed it.
        for rule in list(rules):
            newer = known.get(rule.superseded_by or "")
            if newer is not None and newer not in rules:
                rules.insert(rules.index(rule), newer)
        return sorted(rules, key=lambda r: r.superseded_by is not None)

    def _always(self) -> list[Rule]:
        """Rules nobody thinks of asking for: what never counts, which date a figure uses."""
        closest = {
            *(metric.domain for metric in self.metrics[:1]),
            *(term.domain for term in self.terms[:1]),
            *(rule.domain for rule in self.rules[:1]),
        }
        places = dict.fromkeys([*(self.domains or sorted(filter(None, closest))), None])
        rules = [rule for place in places for rule in self.structure.always.get(place, ())]
        if len(rules) > _MAX_ALWAYS:
            ranked = self.index.relevant(
                self.asked,
                "rule",
                limit=len(self.ontology.rules),
                floor=0.0,
                similarity=self._similarity,
                domains=self.domains or None,
            )
            order = {id: position for position, id in enumerate(ranked)}
            near = {t.id for t in self.terms}
            rules.sort(key=lambda r: (not near.intersection(r.terms), order.get(r.id, len(order))))
        return rules[:_MAX_ALWAYS]

    def _seeds(self) -> list[str]:
        """The tables a question is about, before following any join."""
        named = [t for m in self.metrics if m.id in self.named_metrics for t in m.tables]
        named += [t for x in self.terms if x.id in self.named_terms for t in x.tables]
        similar = [] if named else [t for m in self.metrics[:1] for t in m.tables]
        similar += [t for x in self.terms for t in x.tables if t not in named]
        # "How many are gone?": a value can point to a table that no name points to. So can a
        # code in a definition: "make-goods are SLA and INC credits".
        texts = [self.asked, *(e.description for _, e in self._defined() if isinstance(e, Term))]
        values = [
            table
            for text in texts
            for table in self.index.tables_holding(text, self.domains or None)[:_FEW]
        ]
        room = max(_MAX_SEEDS - len(dict.fromkeys(named)), 0)
        tables = dict.fromkeys([*named, *list(dict.fromkeys(similar))[:room], *values])
        return [table for table in tables if table in self.entries.tables]

    def _closest_tables(self) -> list[str]:
        """Where nothing points to a table, the ones whose own words fit best."""
        hits = self.index.search(self.query, limit=20, kinds=_TERM)
        terms = [t for hit in hits if (t := self.ontology.term(hit.id)) and t.tables]
        return [table for term in terms[:2] for table in term.tables]

    def _tables(self) -> list[str]:
        """The seeds, what connects them, then what they join, nearest first."""
        owned = self.structure.tables_of
        needed = [t for r in [*self.rules, *self.always] for id in r.terms for t in owned[id]]
        start = self.seeds or list(dict.fromkeys(needed))[:_MAX_SEEDS] or self._closest_tables()
        chosen = self.entries.connect(start)
        near = self.entries.around(chosen)
        # A definition or a rule can depend on a table the question never mentions: "the
        # country of the lead guest", "test customers".
        texts = [e.description for _, e in self._defined()] + [r.statement for r in self.rules]
        said = set(tokenize(" ".join(texts)))
        spoken = {table for table in near if said.issuperset(tokenize(table.rpartition(".")[2]))}
        ranked = sorted(
            near, key=lambda table: (table not in needed, table not in spoken, near.index(table))
        )
        return [*chosen, *ranked][: max(_MAX_TABLES, len(self.seeds))]


def look_up(
    query: str,
    *,
    ontology: Ontology,
    index: SearchIndex | None = None,
    embedder: Embedder | None = None,
    budget: int = DEFAULT_BUDGET,
) -> Context:
    """The part of the ontology a question depends on, as text of at most ``budget`` characters."""
    query = flat(query)
    index = index or SearchIndex(ontology)
    found = _Lookup(query, ontology, index, embedder)
    write = found.entries
    page = Page(min(max(budget, MIN_BUDGET), MAX_BUDGET))
    for title in ("DEFINITIONS", "MEASURES", _ALWAYS, "RULES"):
        page.section(title)

    # The order of writing is the order of importance: what comes last is cut first.
    shown_terms = [
        t.id
        for t in found.terms
        if (not t.tables or t.evidence)
        and page.add("DEFINITIONS", write.term(t), optional=t.id not in found.named_terms)
    ]
    shown_metrics = []
    for metric in found.metrics:
        # A query is long: only a measure that the question names comes with it.
        brief = metric.id not in found.named_metrics or metric.id in found.implied
        if page.add("MEASURES", write.metric(metric, brief=brief), optional=brief):
            shown_metrics.append(metric.id)
    topical = [rule for rule in found.rules if rule not in found.always]
    numbered = [*found.always, *topical]
    numbers = {rule.id: number for number, rule in enumerate(numbered, start=1)}
    shown_rules = [
        rule.id
        for rule in numbered
        if page.add(
            _ALWAYS if rule in found.always else "RULES",
            write.rule(rule, numbers[rule.id], numbers),
        )
    ]
    shown_tables = _write_tables(page, found)
    shown_terms += [
        write.owner[name].id
        for name in shown_tables
        if name in write.owner and write.owner[name].id not in shown_terms
    ]
    shown_passages = _write_passages(page, found)

    unknown = index.unknown(query)
    body = page.text() or "Nothing in the ontology matches."
    return Context(
        query=query,
        text="\n\n".join(filter(None, [_opening(found, unknown), body, write.legend(body)])),
        terms=shown_terms,
        metrics=shown_metrics,
        rules=shown_rules,
        tables=shown_tables,
        passages=shown_passages,
        domains=found.domains,
        named=found.named,
        unknown=unknown,
        truncated=page.truncated,
    )


_ALWAYS = "ALWAYS APPLIES, whether a question mentions it or not"


def _write_tables(page: Page, found: _Lookup) -> list[str]:
    write = found.entries
    shown = []
    for name in found.tables:
        table = write.tables[name]
        title = tables_title(table.schema_name)
        central = name in found.seeds
        # Around the tables in question, names and codes are enough to write a join. So they
        # are for the tables of a measure, whose query shows how to use them.
        brief = not central or name in found.explained
        if page.add(title, write.table(table, brief=brief), optional=not central):
            shown.append(name)
    for join in write.composite_joins(shown):
        page.add("JOINS", join)
    return shown


def tables_title(schema: str) -> str:
    plain = schema in ("", "public")
    return "TABLES (column -> table it joins)" if plain else f"TABLES in schema {schema}"


def _write_passages(page: Page, found: _Lookup) -> list[str]:
    on_page = set(tokenize(page.text()))
    asked = set(tokenize(found.query))
    shown = []
    for id in found.best("passage", _MAX_PASSAGES):
        passage = found.index.passages[id]
        said = set(tokenize(passage.text))
        # The text itself is for what the ontology does not already say.
        if len(said & on_page) >= _COVERED * len(said) or asked & said <= asked & on_page:
            continue
        place = found.entries.cited(None, [passage])
        place += f", p. {passage.page}" if passage.page else ""
        if page.add("FROM THE DOCUMENTS", f"- {flat(passage.text)} [{place}]", optional=True):
            shown.append(passage.id)
    return shown


def _opening(found: _Lookup, unknown: Sequence[str]) -> str:
    """What is defined, where, and what is not known at all."""
    names = [entry for key in found.named if (entry := _entry(found.ontology, key)) is not None]
    lines = []
    if (home := found.entries.home) is not None:
        lines.append(f"About {found.entries.domains[home].name}, unless another name is given.")
    if names:
        lines.append(f"Defined here: {', '.join(dict.fromkeys(e.name for e in names))}.")
    else:
        lines.append("The question names no term or measure defined here. Closest matches:")
    places = dict.fromkeys(e.domain for e in names if e.domain)
    if not found.domains and len(places) > 1:
        parts = ", ".join(found.entries.domains[id].name for id in places)
        lines.append(f"These parts of the organization define them separately: {parts}. Name one.")
    if unknown:
        lines.append(f"Found nowhere in the ontology, documents or data: {', '.join(unknown)}.")
    return "\n".join(lines)


def _entry(ontology: Ontology, key: str) -> Term | Metric | None:
    kind, _, id = key.partition(":")
    return ontology.metric(id) if kind == "metric" else ontology.term(id)
