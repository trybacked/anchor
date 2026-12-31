"""The published ontology: read it, search it, ask it, export it."""

from __future__ import annotations

import json
from collections.abc import Generator, Iterator
from contextlib import closing
from hashlib import sha256
from itertools import chain
from typing import Any

from fastapi import APIRouter, Response
from fastapi.responses import StreamingResponse

from anchor_engine import Answer as EngineAnswer
from anchor_engine import AskOptions, EngineError, ask
from anchor_engine.ontology import Metric, Ontology, Relationship, Rule, to_json

from ..errors import ApiError, from_engine, not_found
from ..runtime import Published, Runtime
from ..schemas import Answer, Export, Page, Question, Readiness, Search, TermView
from ..store import Store
from .deps import Limit, Services, Skip, Workspace, page

router = APIRouter()

# Longest single SQL statement an answer may run, within the overall query deadline.
_SQL_SECONDS = 60.0


def _terms(published: Published) -> dict[str, dict[str, Any]]:
    """Terms as served: each with the metrics it owns."""
    ontology = published.ontology
    owned: dict[str, list[dict[str, Any]]] = {}
    for metric in ontology.metrics:
        if metric.term:
            owned.setdefault(metric.term, []).append(metric.model_dump(mode="json"))
    return {
        term.id: {**term.model_dump(mode="json"), "metrics": owned.get(term.id, [])}
        for term in ontology.terms
    }


@router.get(
    "/readiness",
    response_model=Readiness,
    summary="Check whether an ontology is published",
    tags=["Ontology"],
)
def readiness(store: Workspace) -> dict[str, object]:
    """Whether an ontology is published. Says nothing about provider availability."""
    current = store.jobs.current()
    return {"ready": bool(current), "build_id": current["id"] if current else None}


@router.get(
    "/ontology",
    response_model=Ontology,
    summary="Get the published ontology",
    tags=["Ontology"],
)
def ontology(store: Workspace, runtime: Services) -> dict[str, Any]:
    """The complete published document as JSON."""
    return to_json(runtime.published(store).ontology)


@router.get(
    "/ontology/terms",
    response_model=Page[TermView],
    summary="List terms",
    tags=["Ontology"],
)
def terms(store: Workspace, runtime: Services, skip: Skip = 0, limit: Limit = 50) -> dict[str, Any]:
    return page(list(_terms(runtime.published(store)).values()), skip, limit)


@router.get(
    "/ontology/terms/{id}",
    response_model=TermView,
    summary="Get a term",
    tags=["Ontology"],
)
def get(id: str, store: Workspace, runtime: Services) -> dict[str, Any]:
    term = _terms(runtime.published(store)).get(id)
    if term is None:
        raise not_found("Term")
    return term


@router.get(
    "/ontology/relationships",
    response_model=Page[Relationship],
    summary="List relationships",
    tags=["Ontology"],
)
def relationships(
    store: Workspace, runtime: Services, skip: Skip = 0, limit: Limit = 50
) -> dict[str, Any]:
    return page(runtime.published(store).ontology.relationships, skip, limit)


@router.get(
    "/ontology/metrics",
    response_model=Page[Metric],
    summary="List metrics",
    tags=["Ontology"],
)
def metrics(
    store: Workspace, runtime: Services, skip: Skip = 0, limit: Limit = 50
) -> dict[str, Any]:
    return page(runtime.published(store).ontology.metrics, skip, limit)


@router.get("/ontology/rules", response_model=Page[Rule], summary="List rules", tags=["Ontology"])
def rules(store: Workspace, runtime: Services, skip: Skip = 0, limit: Limit = 50) -> dict[str, Any]:
    return page(runtime.published(store).ontology.rules, skip, limit)


@router.post("/search", response_model=Page[TermView], summary="Search terms", tags=["Ontology"])
def search(body: Search, store: Workspace, runtime: Services) -> dict[str, Any]:
    """Ranked terms. Lexical always; fused with vectors when the build stored them."""
    published = runtime.published(store)
    served = _terms(published)
    with runtime.measured("search", published.job["id"]), runtime.query_slot():
        embedder = (
            runtime.resolver.models_for(store).embedder if published.index.embeddings else None
        )
        hits = published.index.terms(body.query, limit=body.limit, embedder=embedder)
    items = [{**served[term.id], "score": round(score, 6)} for term, score in hits]
    return page(items, 0, body.limit)


def _events(
    runtime: Runtime, store: Store, published: Published, question: str
) -> Generator[dict[str, Any], None, None]:
    """Progress events and one result for a question, with every limit applied."""
    job = published.job
    with runtime.measured("ask", job["id"]), runtime.query_slot():
        try:
            models = runtime.resolver.models_for(store)
            database = runtime.open_source(store, job["source_id"]) if job["source_id"] else None
            timeout = runtime.settings.query_timeout
            stream = ask(
                question,
                ontology=published.ontology,
                chat=models.chat,
                database=database,
                index=published.index,
                embedder=models.embedder if published.index.embeddings else None,
                options=AskOptions(timeout=min(_SQL_SECONDS, timeout)),
                checkpoint=runtime.checkpoint(timeout),
            )
            with closing(stream):
                for event in stream:
                    if not isinstance(event, EngineAnswer):
                        yield {"type": "progress", "stage": event.stage}
                        continue
                    yield {
                        "type": "result",
                        "answer": event.answer,
                        "sql": event.sql,
                        "columns": event.columns,
                        "rows": event.rows,
                        "terms": event.terms,
                        "sources": [job["source_id"]] if event.sql and job["source_id"] else [],
                        "metadata": {
                            "build_id": job["id"],
                            "attempts": event.attempts,
                            "truncated": event.truncated,
                            "usage": event.usage.as_dict(),
                        },
                    }
        except EngineError as error:
            raise from_engine(error) from None


def _sse(events: Iterator[dict[str, Any]]) -> Iterator[str]:
    """Server-sent events. An error after headers stays in band; ``[DONE]`` always ends."""
    try:
        for event in events:
            yield f"data: {json.dumps(event, allow_nan=False)}\n\n"
    except ApiError as error:
        payload = {"type": "error", "code": error.code, "message": str(error)}
        yield f"data: {json.dumps(payload)}\n\n"
    except Exception:  # noqa: BLE001 - headers are sent; never leak an unexpected error
        yield 'data: {"type":"error","code":"internal_error","message":"Query failed."}\n\n'
    yield "data: [DONE]\n\n"


@router.post(
    "/ask",
    summary="Ask a question",
    tags=["Ontology"],
    response_model=Answer,
    responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
def ask_question(body: Question, store: Workspace, runtime: Services) -> Any:
    published = runtime.published(store)
    events = _events(runtime, store, published, body.question)
    if body.stream:
        # Run up to the first event before sending headers, so that a full server, a
        # missing model or an unreachable source is a real HTTP error, not a 200.
        try:
            first = next(events)
        except StopIteration:
            raise ApiError(502, "no_answer", "Engine did not return an answer.") from None
        return StreamingResponse(_sse(chain([first], events)), media_type="text/event-stream")
    with closing(events):
        for event in events:
            if event["type"] == "result":
                return event
    raise ApiError(502, "no_answer", "Engine did not return an answer.")


@router.post(
    "/export",
    summary="Export the published ontology",
    tags=["Ontology"],
    response_class=Response,
    responses={
        200: {
            "content": {"application/x-yaml": {"schema": {"type": "string", "format": "binary"}}},
            "headers": {"X-Content-SHA256": {"schema": {"type": "string"}}},
        }
    },
)
def export(store: Workspace, body: Export | None = None) -> Response:
    """The published YAML bytes, unmodified. Verify them against ``X-Content-SHA256``."""
    document = store.jobs.export(body.digest if body else None)
    return Response(
        document,
        media_type="application/x-yaml",
        headers={"X-Content-SHA256": sha256(document).hexdigest()},
    )
