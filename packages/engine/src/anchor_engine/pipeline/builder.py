"""The build: sources in, one validated ontology out.

Stages, in the order a caller sees them reported:

``ingesting``   read the catalog, profile columns, confirm inferred joins, parse documents
``compiling``   tell parts with their own vocabulary apart, read documents, describe tables,
                name relationships, write metrics
``validating``  compile every metric against the source, check every reference, encode
"""

from __future__ import annotations

import datetime
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from .._version import __version__
from ..documents import Document
from ..errors import EngineError, ModelError, SourceError
from ..llm.base import ChatModel, Checkpoint, Embedder, Usage
from ..ontology import check, digest, to_yaml
from ..ontology.model import FORMAT, Catalog, Generator, ModelRef, Ontology, SourceInfo
from ..retrieval.embeddings import Embeddings, texts
from ..retrieval.passages import Passage, cut
from ..sources.base import DataSource
from .context import (
    BuildContext,
    BuildOptions,
    ProgressCallback,
    _no_checkpoint,
    _no_progress,
    _now,
)
from .domains import find_domains
from .knowledge import extract, read_documents
from .metrics import build_metrics
from .reconcile import in_force
from .schema import infer_foreign_keys, relationships
from .semantics import build_rules, build_terms, concept_terms, describe_relationships


class NothingToBuild(EngineError):
    code = "nothing_to_build"

    def __init__(self) -> None:
        super().__init__("Provide a database source, documents or both.")


@dataclass(frozen=True)
class BuildResult:
    ontology: Ontology
    # The canonical YAML encoding. ``digest`` is the SHA-256 of these bytes.
    document: bytes
    digest: str
    mode: Literal["deterministic", "llm"]
    embeddings: Embeddings | None
    # The documents' own text, for search next to the ontology.
    passages: tuple[Passage, ...]
    usage: Usage
    warnings: tuple[str, ...]


def _embed(ctx: BuildContext, ontology: Ontology, passages: Sequence[Passage]) -> Embeddings | None:
    embedder = ctx.embedder
    entries = texts(ontology, passages)
    if embedder is None or not entries:
        return None
    ctx.progress("validating", "embeddings", 0, len(entries))
    try:
        vectors = embedder.embed([text for _, text in entries])
        result = Embeddings.from_vectors(
            embedder.provider, embedder.model, [key for key, _ in entries], vectors
        )
    except (ModelError, EngineError):
        # The ontology is complete without vectors: search falls back to lexical.
        ctx.warn("Embeddings could not be created. Search will be lexical only.")
        return None
    ctx.progress("validating", "embeddings", len(entries), len(entries))
    return result


def build(
    *,
    database: DataSource | None = None,
    documents: Sequence[Document] = (),
    options: BuildOptions | None = None,
    chat: ChatModel | None = None,
    embedder: Embedder | None = None,
    progress: ProgressCallback | None = None,
    checkpoint: Checkpoint | None = None,
    clock: Callable[[], datetime.datetime] | None = None,
) -> BuildResult:
    """Build an ontology from a database, documents or both.

    With a chat model the engine writes definitions, reads documents and proposes
    metrics. Without one (or with ``mode="deterministic"``) it derives everything
    from the schema and from explicit glossary lines, and calls no model.
    """
    options = options or BuildOptions()
    ctx = BuildContext(
        options=options,
        chat=chat,
        embedder=embedder,
        progress=progress or _no_progress,
        checkpoint=checkpoint or _no_checkpoint,
        clock=clock or _now,
    )
    uses_model = ctx.uses_model
    if database is None and not documents:
        raise NothingToBuild()

    ctx.progress("ingesting", "catalog", 0, 1)
    catalog = Catalog()
    if database is not None:
        catalog = database.catalog(options.profile, ctx.checkpoint)
        if not catalog.tables:
            raise SourceError("The source has no readable tables.")
        inferred = infer_foreign_keys(ctx, database, catalog) if options.infer_foreign_keys else []
        # One canonical order, so the same schema yields the same document on any engine.
        catalog = Catalog(
            tables=sorted(catalog.tables, key=lambda table: table.id),
            foreign_keys=sorted([*catalog.foreign_keys, *inferred], key=lambda fk: fk.id),
        )
    ctx.progress("ingesting", "catalog", 1, 1)
    parsed = read_documents(ctx, documents)

    # Every stage announces itself, even when it has nothing to do in this mode.
    ctx.progress("compiling", "knowledge", 0, 1)
    domains = find_domains(ctx, catalog, parsed)
    knowledge = extract(ctx, parsed, domains)
    ctx.checkpoint()
    table_terms = build_terms(ctx, catalog, knowledge, domains)
    terms = list(table_terms.values())
    terms += concept_terms(knowledge, {term.id for term in terms})
    links, relation_rules = describe_relationships(
        ctx, relationships(catalog, table_terms), terms, catalog, knowledge
    )
    rules = build_rules(knowledge, terms, relation_rules)
    names = {document.id: document.name for document in parsed}
    rules, terms = in_force(ctx, rules, terms, knowledge.metrics, names)

    sources: list[SourceInfo] = []
    if database is not None:
        sources.append(
            SourceInfo(
                id=database.id, kind="database", name=database.name, dialect=database.dialect
            )
        )
    sources += [
        SourceInfo(
            id=document.id,
            kind="document",
            name=document.name,
            media_type=document.media_type,
            sha256=document.sha256,
            pages=document.pages,
        )
        for document in parsed
    ]
    draft = Ontology(
        format=FORMAT,
        name=options.name or (database.name if database is not None else ""),
        generated_at=ctx.clock().astimezone(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        generator=Generator(
            engine=__version__,
            mode="llm" if uses_model else "deterministic",
            chat=ModelRef(provider=chat.provider, model=chat.model)
            if uses_model and chat is not None
            else None,
        ),
        sources=sources,
        domains=domains,
        catalog=catalog,
        terms=terms,
        relationships=links,
        rules=rules,
    )
    ontology = draft.model_copy(update={"metrics": build_metrics(ctx, database, draft, knowledge)})

    ctx.checkpoint()
    ctx.progress("validating", "ontology", 0, 1)
    passages = cut(parsed)
    embeddings = _embed(ctx, ontology, passages)
    if embeddings is not None:
        ontology = ontology.model_copy(
            update={
                "generator": ontology.generator.model_copy(
                    update={
                        "embedding": ModelRef(provider=embeddings.provider, model=embeddings.model)
                    }
                )
            }
        )
    check(ontology)
    document = to_yaml(ontology)
    ctx.progress("validating", "ontology", 1, 1)
    return BuildResult(
        ontology=ontology,
        document=document,
        digest=digest(document),
        mode="llm" if uses_model else "deterministic",
        embeddings=embeddings,
        passages=tuple(passages),
        usage=ctx.ledger.total(),
        warnings=tuple(ctx.warnings),
    )
