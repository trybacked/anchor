"""Metrics: documented calculations turned into SQL that provably compiles.

A model proposes each metric as one query. Nothing is published on trust: every
query must pass the read-only SQL gate and compile against the real source. A
query that fails gets one repair attempt with the database's own error message,
and is dropped if it still does not compile.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from ..errors import ModelError, SourceError, UnsafeSqlError
from ..ontology.model import Catalog, Metric, Ontology
from ..ontology.naming import match_key, slugify, unique, words
from ..ontology.render import describe
from ..retrieval.index import Kind, SearchIndex, speaks_of
from ..sources.base import DataSource
from ..sources.sql import SqlInfo, inspect_select
from . import prompts
from .context import BuildContext
from .knowledge import DocumentedMetric, Knowledge

# Tables and documented measures shown to the model in one request.
_GROUP_TABLES = 30
_DOCUMENTED = 25
# Definitions and rules are all shown up to this many, then the closest to each measure.
_MANY, _NEAR = 120, 8


@dataclass(frozen=True)
class _Job:
    """One request: some tables of one domain and the documented measures to write for them."""

    context: str
    wanted: list[DocumentedMetric]
    domain: str | None


def _verify(sql: str, source: DataSource, catalog: Catalog) -> tuple[SqlInfo | None, str]:
    """Return the admitted query, or the reason the database or the gate refused it."""
    try:
        info = inspect_select(sql, dialect=source.dialect, catalog=catalog)
    except UnsafeSqlError as error:
        return None, str(error)
    try:
        source.explain(info.sql)
    except SourceError as error:
        return None, error.detail or str(error)
    return info, ""


def _documented(metrics: list[DocumentedMetric]) -> str:
    if not metrics:
        return ""
    lines = []
    for metric in metrics:
        line = f"- {metric.name}: {metric.definition}"
        if metric.formula:
            line += f" Formula: {metric.formula}"
        if metric.unit:
            line += f" Unit: {metric.unit}"
        lines.append(line)
    return "\n\nMetrics defined in the company's documents:\n" + "\n".join(lines)


def _formula_only(metric: DocumentedMetric, taken: set[str]) -> Metric | None:
    """A documented metric the schema cannot compute yet: definition and proof, no SQL.

    A document often states the calculation as the definition itself ("net revenue
    is the amount paid minus refunds"), so the definition stands in for a missing
    formula. A metric with neither says nothing and is dropped.
    """
    formula = metric.formula.strip() or metric.definition.strip()
    if not formula:
        return None
    metric_id = unique(slugify(metric.name, fallback="metric"), taken)
    taken.add(metric_id)
    return Metric(
        id=metric_id,
        name=metric.name,
        synonyms=metric.synonyms,
        description=metric.definition,
        formula=formula,
        unit=metric.unit or None,
        domain=metric.domain,
        evidence=metric.evidence,
        origin="document",
    )


def build_metrics(
    ctx: BuildContext,
    source: DataSource | None,
    draft: Ontology,
    knowledge: Knowledge,
) -> list[Metric]:
    """Metrics for the draft ontology. ``draft`` holds the catalog, terms and rules."""
    taken: set[str] = set()
    metrics: list[Metric] = []
    catalog = draft.catalog
    can_write_sql = (
        ctx.options.metrics and ctx.uses_model and source is not None and bool(catalog.tables)
    )
    if can_write_sql and source is not None:
        metrics = _proposed(ctx, source, draft, knowledge, taken)
    for documented in knowledge.metrics:
        if not documented.implemented and (metric := _formula_only(documented, taken)) is not None:
            metrics.append(metric)
    return metrics


def _groups(draft: Ontology) -> list[list[str]]:
    """Tables split into groups small enough for one request, joined tables together.

    A request never mixes two parts of the organization: their measures share names."""
    tables = [table.id for table in draft.catalog.tables]
    domain = {table: draft.domain_of(table) for table in tables}
    if len(tables) <= _GROUP_TABLES and len(set(domain.values())) < 2:
        return [tables]
    neighbors: dict[str, set[str]] = {table: set() for table in tables}
    for fk in draft.catalog.foreign_keys:
        neighbors[fk.table].add(fk.references)
        neighbors[fk.references].add(fk.table)
    clusters: list[list[str]] = []
    left = dict.fromkeys(tables)
    while left:
        # Start from the most connected table: what surrounds it belongs together.
        start = max(left, key=lambda table: (len(neighbors[table] & left.keys()), table))
        cluster: list[str] = []
        queue = deque([start])
        while queue and len(cluster) < _GROUP_TABLES:
            table = queue.popleft()
            if table not in left or domain[table] != domain[start]:
                continue
            del left[table]
            cluster.append(table)
            queue.extend(sorted(neighbors[table] & left.keys()))
        clusters.append(cluster)
    groups: list[list[str]] = []
    # Small clusters travel together, with those of their own schema first.
    for cluster in sorted(clusters, key=lambda c: (c[0].rpartition(".")[0], -len(c))):
        fits = groups and len(groups[-1]) + len(cluster) <= _GROUP_TABLES
        if fits and domain[groups[-1][0]] == domain[cluster[0]]:
            groups[-1] += cluster
        else:
            groups.append(list(cluster))
    return groups


def _assign(
    groups: list[list[str]], draft: Ontology, metrics: list[DocumentedMetric]
) -> list[list[DocumentedMetric]]:
    """Give each documented metric to the tables of its domain that share most of its words."""
    if len(groups) == 1:
        return [metrics]
    domains = [draft.domain_of(group[0]) for group in groups]
    vocabularies = []
    owners = {table: term for term in draft.terms for table in term.tables}
    for group in groups:
        texts = []
        for table in draft.catalog.tables:
            if table.id in group:
                term = owners.get(table.id)
                texts += [table.name, table.description, *(c.name for c in table.columns)]
                if term is not None:
                    texts += [term.name, term.description, *(a.name for a in term.attributes)]
        vocabularies.append({match_key(word) for text in texts for word in words(text)})
    assigned: list[list[DocumentedMetric]] = [[] for _ in groups]
    for metric in metrics:
        text = f"{metric.name} {metric.definition} {metric.formula}"
        asked = {match_key(word) for word in words(text)}
        scores = [
            (domain == metric.domain or metric.domain is None, len(asked & vocabulary))
            for domain, vocabulary in zip(domains, vocabularies, strict=True)
        ]
        assigned[scores.index(max(scores))].append(metric)
    return assigned


def _context(
    draft: Ontology, index: SearchIndex, tables: list[str], wanted: list[DocumentedMetric]
) -> str:
    """What a model must read to write these measures over these tables.

    Definitions and rules of their domain, all of them while they are few. With hundreds of
    documents behind an ontology, only the ones that concern a measure to be written."""
    domain = draft.domain_of(tables[0])
    concepts = [t for t in draft.terms if not t.tables and t.domain in (None, domain)]
    rules = [r for r in draft.rules if r.domain in (None, domain)]
    terms = {t.id for t in draft.terms if set(tables).intersection(t.tables)}

    def near(kind: Kind) -> set[str]:
        texts = [f"{m.name} {m.definition} {m.formula}" for m in wanted]
        return {hit.id for text in texts for hit in index.search(text, limit=_NEAR, kinds=(kind,))}

    close = near("term") if len(concepts) > _MANY else {t.id for t in concepts}
    terms |= {t.id for t in concepts if t.id in close}
    close = near("rule") if len(rules) > _MANY else {r.id for r in rules}
    names = [name for metric in wanted for name in (metric.name, *metric.synonyms)]
    kept = {r.id for r in rules if r.always or r.id in close or speaks_of(r.statement, names)}
    return describe(draft, terms, kept)


def _proposed(
    ctx: BuildContext,
    source: DataSource,
    draft: Ontology,
    knowledge: Knowledge,
    taken: set[str],
) -> list[Metric]:
    catalog = draft.catalog
    term_ids = {term.id for term in draft.terms}
    groups = _groups(draft)
    system = prompts.system(
        prompts.METRICS.format(dialect=source.dialect, limit=ctx.options.max_metrics),
        language=ctx.options.language,
        instructions=ctx.options.instructions,
    )

    def propose(job: _Job) -> list[tuple[_Job, prompts.MetricProposal]]:
        context, wanted = job.context, job.wanted
        try:
            reply = ctx.ask(
                system=system,
                prompt=context + _documented(wanted),
                output=prompts.MetricProposals,
            )
        except ModelError as error:
            if error.status in (401, 403):
                raise
            ctx.warn("Some SQL metrics were not written: a model request failed.")
            return []
        names = {match_key(metric.name) for metric in wanted}
        found = [p for p in reply.metrics if p.name.strip() and p.sql.strip()]
        official = [p for p in found if match_key(p.document_metric or p.name) in names]
        extra = [p for p in found if p not in official][: ctx.options.max_metrics]
        return [(job, proposal) for proposal in [*official, *extra]]

    index = SearchIndex(draft)
    jobs: list[_Job] = []
    for group, wanted in zip(groups, _assign(groups, draft, knowledge.metrics), strict=True):
        # A long list of measures is written a part at a time, so that no reply is cut short.
        parts = [wanted[i : i + _DOCUMENTED] for i in range(0, len(wanted), _DOCUMENTED)] or [[]]
        domain = draft.domain_of(group[0])
        jobs += [_Job(_context(draft, index, group, part), part, domain) for part in parts]
    replies = ctx.map(propose, jobs, stage="compiling", step="metrics")

    def settle(
        item: tuple[_Job, prompts.MetricProposal],
    ) -> tuple[_Job, prompts.MetricProposal, SqlInfo | None]:
        job, proposal = item
        info, problem = _verify(proposal.sql, source, catalog)
        if info is not None:
            return job, proposal, info
        try:
            repaired = ctx.ask(
                system=prompts.system(
                    prompts.REPAIR.format(dialect=source.dialect),
                    language=ctx.options.language,
                    instructions=ctx.options.instructions,
                ),
                prompt=(
                    f"{job.context}\n\nMetric: {proposal.name} — {proposal.description}\n\n"
                    f"Rejected SQL:\n{proposal.sql}\n\nProblem reported:\n{problem}"
                ),
                output=prompts.SqlRepair,
            )
        except ModelError as error:
            if error.status in (401, 403):
                raise
            return job, proposal, None
        info, _ = _verify(repaired.sql, source, catalog)
        return job, proposal, info

    proposals = [item for reply in replies for item in reply]
    metrics: list[Metric] = []
    seen: set[tuple[str | None, str]] = set()
    for job, proposal, info in ctx.map(settle, proposals, stage="validating", step="metrics"):
        key = job.domain, match_key(proposal.name)
        documented = {match_key(m.name): m for m in job.wanted}
        source_metric = documented.get(match_key(proposal.document_metric)) or documented.get(
            key[1]
        )
        if key in seen or (source_metric is not None and source_metric.implemented):
            continue
        if info is None:
            ctx.warn(f"Metric '{proposal.name}' was dropped: its SQL did not compile.")
            continue
        seen.add(key)
        if source_metric is not None:
            source_metric.implemented = True
        metric_id = unique(slugify(proposal.name, fallback="metric"), taken)
        taken.add(metric_id)
        metrics.append(
            Metric(
                id=metric_id,
                # The documents' own name wins: it is the one people will ask for.
                name=source_metric.name if source_metric else proposal.name.strip(),
                synonyms=source_metric.synonyms if source_metric else [],
                description=proposal.description.strip()
                or (source_metric.definition if source_metric else ""),
                term=proposal.term if proposal.term in term_ids else None,
                formula=(source_metric.formula or None) if source_metric else None,
                sql=info.sql,
                tables=info.tables,
                domain=source_metric.domain if source_metric else job.domain,
                unit=proposal.unit.strip() or (source_metric.unit if source_metric else "") or None,
                verified=True,
                evidence=source_metric.evidence if source_metric else [],
                origin="document" if source_metric else "model",
            )
        )
    return metrics
