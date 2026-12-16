"""Public v1 wire contract. The checked-in artifact is built from the same routes."""

import json
from pathlib import Path

from fastapi import FastAPI

from .models import ErrorEvent, ProgressEvent, ResultEvent

VERSION = "1.0.0-rc.1"
ENGINE_REVISION = "48dd4938aacaa8d8a80b87399cb5247abed94058"
API_SPEC = Path(__file__).resolve().parents[2] / "docs" / "openapi.json"


def describe(app: FastAPI) -> None:
    spec = app.openapi()
    spec["info"]["x-nvidia-auto-ontology-revision"] = ENGINE_REVISION
    spec["info"]["description"] = (
        "Anchor public v1. Send one Bearer key per request. The self-hosted runtime "
        "serves one workspace; its key is not a Cloud credential. Default engine "
        "execution budgets: 900 seconds for queries and 7200 seconds for builds. "
        "A client timeout does not cancel a queued build."
    )
    spec["info"]["x-gateway-errors"] = {
        "usage_limit_exceeded": 429,
        "insufficient_credits": 402,
        "workspace_unavailable": 503,
    }
    spec["components"]["schemas"]["Build"]["description"] = (
        "queued → ingesting → compiling → validating → ready. An active build can "
        "terminate as failed or cancelled. Only ready publishes a new digest."
    )
    for path in spec["paths"].values():
        for operation in path.values():
            for response in operation["responses"].values():
                response.setdefault("headers", {}).update(
                    {
                        "X-Request-ID": {
                            "schema": {"type": "string"},
                            "description": "Server-generated correlation ID.",
                        },
                        "X-Anchor-Version": {
                            "schema": {"type": "string"},
                            "description": "Engine release.",
                        },
                    }
                )
    ask = spec["paths"]["/v1/ask"]["post"]
    ask["description"] = (
        "JSON by default. With stream=true, each SSE data frame is one JSON event. "
        "Progress is optional. Expect one result or error, then data: [DONE]. "
        "An error after headers stays in-band. EOF without [DONE] is incomplete."
    )
    events = []
    for model in (ProgressEvent, ResultEvent, ErrorEvent):
        spec["components"]["schemas"][model.__name__] = model.model_json_schema()
        events.append({"$ref": f"#/components/schemas/{model.__name__}"})
    stream = ask["responses"]["200"]["content"]["text/event-stream"]
    stream["x-event-schema"] = {"oneOf": events}
    stream["example"] = (
        'data: {"type":"progress","stage":"searching"}\n\ndata: {"type":"error","message":"Query failed."}\n\ndata: [DONE]\n\n'
    )


def serialize(app: FastAPI) -> str:
    return (
        json.dumps(app.openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    )
