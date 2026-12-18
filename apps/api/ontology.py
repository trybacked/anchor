import json
from collections import defaultdict
from collections.abc import Callable
from contextlib import closing
from hashlib import sha256
from typing import Annotated

import yaml
from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse

from .engine import Engine
from .models import Answer, Export, Ontology, Page, Question, Relationship, Search, Term
from .store import Store, StoreError

# Names the source to read when the workspace has several; optional with one.
SourceId = Annotated[str | None, Query(max_length=64)]


def page(items, skip, limit):
    return {
        "items": items[skip : skip + limit],
        "skip": skip,
        "limit": limit,
        "total": len(items),
    }


def terms_of(document):
    semantic = document["semantic_layer"]
    metrics = defaultdict(list)
    for group, items in semantic["sql_attributes"].items():
        for item in items:
            metrics[item["term_id"]].append({**item, "source_group": group})
    return {t["id"]: {**t, "metrics": metrics[t["id"]]} for t in semantic["terms"]}


def ontology_router(engine: Engine, workspace: Callable[..., Store]):
    """`workspace` resolves the caller to the store of its own tenant."""
    router = APIRouter()
    Workspace = Annotated[Store, Depends(workspace)]

    def published(store: Store, source_id: str | None):
        job = store.current(source_id)
        if not job:
            raise StoreError(409, "not_ready", "Publish a successful build first.")
        return job

    def document(store: Store, job):
        return yaml.safe_load(store.export(job["digest"]))

    def current(store: Store, source_id: str | None) -> dict:
        return document(store, published(store, source_id))

    @router.get("/ontology", response_model=Ontology)
    def ontology(store: Workspace, source_id: SourceId = None) -> dict:
        return current(store, source_id)

    @router.get("/ontology/terms", response_model=Page[Term])
    def terms(
        store: Workspace,
        source_id: SourceId = None,
        skip: int = Query(0, ge=0),
        limit: int = Query(50, ge=1, le=100),
    ):
        return page(list(terms_of(current(store, source_id)).values()), skip, limit)

    @router.get("/ontology/terms/{id}", response_model=Term)
    def get(id: str, store: Workspace, source_id: SourceId = None):
        term = terms_of(current(store, source_id)).get(id)
        if not term:
            raise StoreError(404, "unknown_term", "Term not found.")
        return term

    @router.get("/ontology/relationships", response_model=Page[Relationship])
    def relationships(
        store: Workspace,
        source_id: SourceId = None,
        skip: int = Query(0, ge=0),
        limit: int = Query(50, ge=1, le=100),
    ):
        doc = current(store, source_id)
        edges = []
        for layer, field in (
            ("data_layer", "foreign_keys"),
            ("data_layer", "joins"),
            ("semantic_layer", "semantic_fks"),
        ):
            edges.extend({**row, "kind": field} for row in doc[layer].get(field, []))
        return page(edges, skip, limit)

    @router.post("/search", response_model=Page[Term])
    def search(body: Search, store: Workspace):
        job = published(store, body.source_id)
        terms = terms_of(document(store, job))
        (result,) = engine.query(job, "search", query=body.query, limit=body.limit)
        return page([terms[k] for k in result["ids"]], 0, body.limit)

    def events(job, question):
        with closing(engine.query(job, "ask", question=question)) as stream:
            for event in stream:
                if event["type"] == "progress":
                    yield {"type": "progress", "stage": event["stage"]}
                else:
                    answer = Answer.model_validate(event)
                    answer.metadata["build_id"] = job["id"]
                    answer.sources = [job["source_id"]]
                    yield {"type": "result", **answer.model_dump()}

    def sse(job, question):
        try:
            for event in events(job, question):
                yield f"data: {json.dumps(event, allow_nan=False)}\n\n"
        except Exception:  # noqa: BLE001 - headers already sent; redact upstream errors
            yield 'data: {"type":"error","message":"Query failed."}\n\n'
        yield "data: [DONE]\n\n"

    @router.post(
        "/ask",
        response_model=Answer,
        responses={
            200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}
        },
    )
    def ask(body: Question, store: Workspace):
        job = published(store, body.source_id)
        if body.stream:
            return StreamingResponse(
                sse(job, body.question), media_type="text/event-stream"
            )
        for event in events(job, body.question):
            if event["type"] == "result":
                return event
        raise StoreError(502, "no_answer", "Engine did not return an answer.")

    @router.post(
        "/export",
        response_class=Response,
        responses={
            200: {
                "content": {
                    "application/x-yaml": {
                        "schema": {"type": "string", "format": "binary"}
                    }
                },
                "headers": {"X-Content-SHA256": {"schema": {"type": "string"}}},
            }
        },
    )
    def export(store: Workspace, body: Export | None = None):
        body = body or Export()
        native = store.export(body.digest, body.source_id)
        return Response(
            native,
            media_type="application/x-yaml",
            headers={"X-Content-SHA256": sha256(native).hexdigest()},
        )

    return router
