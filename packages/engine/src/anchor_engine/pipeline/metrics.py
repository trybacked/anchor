"""Metrics: documented calculations turned into SQL that provably compiles.

A model proposes each metric as one query. Nothing is published on trust: every
query must pass the read-only SQL gate and compile against the real source. A
query that fails gets one repair attempt with the database's own error message,
and is dropped if it still does not compile.
"""

from __future__ import annotations

from ..errors import ModelError, SourceError, UnsafeSqlError
from ..ontology.model import Catalog, Metric, Ontology
from ..ontology.naming import match_key, slugify, unique
from ..ontology.render import describe
from ..sources.base import DataSource
from ..sources.sql import SqlInfo, inspect_select
from . import prompts
from .context import BuildContext
from .knowledge import DocumentedMetric, Knowledge

_GROUP_TABLES = 30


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
        description=metric.definition,
        formula=formula,
        unit=metric.unit or None,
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


def _proposed(
    ctx: BuildContext,
    source: DataSource,
    draft: Ontology,
    knowledge: Knowledge,
    taken: set[str],
) -> list[Metric]:
    catalog = draft.catalog
    if len(catalog.tables) > _GROUP_TABLES:
        ctx.warn(
            f"The schema has {len(catalog.tables)} tables. Metrics were written from the "
            f"first {_GROUP_TABLES} terms; add documents that define the metrics you need."
        )
    scope = {term.id for term in draft.terms if term.tables}
    if len(catalog.tables) > _GROUP_TABLES:
        scope = {term.id for term in [t for t in draft.terms if t.tables][:_GROUP_TABLES]}
    context = describe(draft, scope)
    term_ids = {term.id for term in draft.terms}
    documented = {match_key(m.name): m for m in knowledge.metrics}
    system = prompts.system(
        prompts.METRICS.format(dialect=source.dialect, limit=ctx.options.max_metrics),
        language=ctx.options.language,
        instructions=ctx.options.instructions,
    )
    ctx.progress("compiling", "metrics", 0, 1)
    try:
        reply = ctx.ask(
            system=system,
            prompt=context + _documented(knowledge.metrics),
            output=prompts.MetricProposals,
        )
    except ModelError as error:
        if error.status in (401, 403):
            raise
        ctx.warn("No SQL metrics were written: the model request failed.")
        return []
    ctx.progress("compiling", "metrics", 1, 1)

    def settle(proposal: prompts.MetricProposal) -> tuple[prompts.MetricProposal, SqlInfo | None]:
        info, problem = _verify(proposal.sql, source, catalog)
        if info is not None:
            return proposal, info
        try:
            repaired = ctx.ask(
                system=prompts.system(
                    prompts.REPAIR.format(dialect=source.dialect),
                    language=ctx.options.language,
                    instructions=ctx.options.instructions,
                ),
                prompt=(
                    f"{context}\n\nMetric: {proposal.name} — {proposal.description}\n\n"
                    f"Rejected SQL:\n{proposal.sql}\n\nProblem reported:\n{problem}"
                ),
                output=prompts.SqlRepair,
            )
        except ModelError as error:
            if error.status in (401, 403):
                raise
            return proposal, None
        info, _ = _verify(repaired.sql, source, catalog)
        return proposal, info

    proposals = [p for p in reply.metrics if p.name.strip() and p.sql.strip()]
    proposals = proposals[: ctx.options.max_metrics]
    metrics: list[Metric] = []
    seen: set[str] = set()
    for proposal, info in ctx.map(settle, proposals, stage="validating", step="metrics"):
        key = match_key(proposal.name)
        if key in seen:
            continue
        if info is None:
            ctx.warn(f"Metric '{proposal.name}' was dropped: its SQL did not compile.")
            continue
        seen.add(key)
        source_metric = documented.get(match_key(proposal.document_metric)) or documented.get(key)
        if source_metric is not None:
            source_metric.implemented = True
        metric_id = unique(slugify(proposal.name, fallback="metric"), taken)
        taken.add(metric_id)
        metrics.append(
            Metric(
                id=metric_id,
                name=proposal.name.strip(),
                description=proposal.description.strip()
                or (source_metric.definition if source_metric else ""),
                term=proposal.term if proposal.term in term_ids else None,
                formula=(source_metric.formula or None) if source_metric else None,
                sql=info.sql,
                tables=info.tables,
                unit=proposal.unit.strip() or (source_metric.unit if source_metric else "") or None,
                verified=True,
                evidence=source_metric.evidence if source_metric else [],
                origin="document" if source_metric else "model",
            )
        )
    return metrics
