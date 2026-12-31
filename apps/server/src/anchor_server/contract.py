"""The public v1 contract as an OpenAPI document.

``docs/openapi.json`` is generated from the running routes by
``anchor-server openapi`` and checked in, so a change to the wire contract is
always a visible diff.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import FastAPI

from . import __version__
from .schemas import ErrorEvent, ProgressEvent, ResultEvent

VERSION = "1.0.0-rc.2"
assert VERSION.replace("-rc.", "rc") == __version__

_DESCRIPTION = (
    "Anchor public v1. Send exactly one Bearer key per request. A self-hosted runtime "
    "serves one workspace unless multi-tenant mode is enabled; its key is not a Cloud "
    "credential. Builds run in the background: poll the build until it is ready, failed "
    "or cancelled. A client timeout does not cancel a queued build. Default execution "
    "budgets are 900 seconds for a question and 7200 seconds for a build."
)
_BUILD = (
    "queued → ingesting → compiling → validating → ready. An active build can end as "
    "failed or cancelled. Only ready publishes a new digest; a failed rebuild leaves the "
    "previous ontology published. mode reports whether a model wrote the semantics (llm) "
    "or heuristics did (deterministic)."
)
_ASK = (
    "JSON by default. With stream=true, each SSE data frame is one JSON event: optional "
    "progress events, then exactly one result or error, then data: [DONE]. An error "
    "after headers stays in band. End of stream without [DONE] means the answer is "
    "incomplete."
)
_HEADERS = {
    "X-Request-ID": {
        "schema": {"type": "string"},
        "description": "Server-generated correlation ID.",
    },
    "X-Anchor-Version": {"schema": {"type": "string"}, "description": "Engine release."},
}


def describe(app: FastAPI) -> None:
    """Add what FastAPI cannot infer: descriptions, headers and the SSE event schema."""
    spec = app.openapi()
    spec["info"]["description"] = _DESCRIPTION
    spec["info"]["x-gateway-errors"] = {
        "usage_limit_exceeded": 429,
        "insufficient_credits": 402,
        "workspace_unavailable": 503,
    }
    schemas = spec["components"]["schemas"]
    schemas["Build"]["description"] = _BUILD
    for path in spec["paths"].values():
        for operation in path.values():
            for response in operation["responses"].values():
                response.setdefault("headers", {}).update(_HEADERS)
    ask = spec["paths"]["/v1/ask"]["post"]
    ask["description"] = _ASK
    events: list[dict[str, Any]] = []
    for model in (ProgressEvent, ResultEvent, ErrorEvent):
        schemas[model.__name__] = model.model_json_schema(
            ref_template="#/components/schemas/{model}"
        )
        schemas[model.__name__].pop("$defs", None)
        events.append({"$ref": f"#/components/schemas/{model.__name__}"})
    stream = ask["responses"]["200"]["content"]["text/event-stream"]
    stream["x-event-schema"] = {"oneOf": events}
    stream["example"] = (
        'data: {"type":"progress","stage":"searching"}\n\n'
        'data: {"type":"error","code":"engine_timeout","message":"Operation timed out."}\n\n'
        "data: [DONE]\n\n"
    )


def serialize(app: FastAPI) -> str:
    return json.dumps(app.openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
