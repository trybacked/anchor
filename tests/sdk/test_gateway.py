"""A loopback HTTP fixture that both SDKs, the CLI and MCP talk to.

It is not a hosted service and involves no model. Its purpose is to prove that the
Python and TypeScript clients put exactly the same requests on the wire, and that
the code samples in the documentation actually run.
"""

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

import pytest

from anchor import Anchor, AnchorError, APIError
from anchor_mcp import build_server

ROOT = Path(__file__).resolve().parents[2]
SOURCE = {
    "id": "s",
    "kind": "postgres",
    "host": "demo",
    "port": 5432,
    "database": "demo",
    "status": "connected",
}
FILE = {
    "id": "d",
    "name": "policy.md",
    "media_type": "text/markdown",
    "bytes": 6,
    "sha256": "0" * 64,
    "pages": None,
    "created_at": "2026-01-01T00:00:00Z",
}
METRIC = {
    "id": "m",
    "name": "Net revenue",
    "term": "t",
    "sql": "SELECT 1 AS value",
    "verified": True,
}
TERM = {
    "id": "t",
    "name": "Orders",
    "kind": "entity",
    "tables": ["public.orders"],
    "metrics": [METRIC],
}
RELATIONSHIP = {
    "id": "r",
    "name": "is placed by",
    "from_term": "t",
    "to_term": "u",
    "cardinality": "many_to_one",
}
RULE = {"id": "u", "statement": "Only completed orders count.", "terms": ["t"]}
ONTOLOGY = {"format": "anchor.ontology/v1", "terms": [TERM], "metrics": [METRIC]}
EXPORT = json.dumps(ONTOLOGY).encode()
JOB = {"id": "j", "source_id": "s", "status": "queued", "error": None, "digest": None}
ANSWER = {
    "answer": "Simulated answer",
    "sql": None,
    "columns": [],
    "rows": [],
    "terms": ["t"],
    "sources": [],
    "metadata": {},
}
CONTEXT = {
    "query": "How many orders?",
    "text": "Defined here: Orders.",
    "terms": ["t"],
    "named": ["term:t"],
    "unknown": [],
    "truncated": False,
    "build_id": "j",
}
OVERVIEW = {"text": "The whole ontology.", "complete": True, "build_id": "j"}
MODELS = {
    "chat": {"provider": "anthropic", "model": "claude-sonnet-5-6", "api_key_set": True},
    "embedding": None,
    "source": "workspace",
}
AVAILABLE = {"provider": "anthropic", "models": [{"id": "claude-sonnet-5-6", "name": None}]}
ERRORS = {"insufficient_credits": 402, "usage_limit_exceeded": 429, "workspace_unavailable": 503}


def page(item):
    return {"items": [item], "total": 1, "skip": 0, "limit": 50}


ROUTES = {
    ("GET", "/v1/readiness"): (200, {"ready": True, "build_id": "j"}),
    ("POST", "/v1/sources"): (201, SOURCE),
    ("GET", "/v1/sources"): (200, page(SOURCE)),
    ("GET", "/v1/sources/s"): (200, SOURCE),
    ("DELETE", "/v1/sources/s"): (204, b""),
    ("POST", "/v1/documents"): (201, FILE),
    ("GET", "/v1/documents"): (200, page(FILE)),
    ("GET", "/v1/documents/d"): (200, FILE),
    ("DELETE", "/v1/documents/d"): (204, b""),
    ("POST", "/v1/builds"): (202, JOB),
    ("GET", "/v1/builds"): (200, page(JOB)),
    ("GET", "/v1/builds/j"): (
        200,
        dict(JOB, status="ready", mode="llm", digest=sha256(EXPORT).hexdigest()),
    ),
    ("DELETE", "/v1/builds/j"): (200, dict(JOB, status="cancelled")),
    ("GET", "/v1/ontology"): (200, ONTOLOGY),
    ("GET", "/v1/ontology/terms"): (200, page(TERM)),
    ("GET", "/v1/ontology/terms/t"): (200, TERM),
    ("GET", "/v1/ontology/relationships"): (200, page(RELATIONSHIP)),
    ("GET", "/v1/ontology/metrics"): (200, page(METRIC)),
    ("GET", "/v1/ontology/rules"): (200, page(RULE)),
    ("POST", "/v1/search"): (200, page(TERM)),
    ("GET", "/v1/overview"): (200, OVERVIEW),
    ("POST", "/v1/context"): (200, CONTEXT),
    ("POST", "/v1/ask"): (200, ANSWER),
    ("GET", "/v1/settings/models"): (200, MODELS),
    ("PUT", "/v1/settings/models"): (200, MODELS),
    ("DELETE", "/v1/settings/models"): (204, b""),
    ("GET", "/v1/settings/models/available"): (200, AVAILABLE),
    ("POST", "/v1/settings/models/available"): (200, AVAILABLE),
}


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, status, value, mime="application/json", **headers):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("X-Request-ID", "req_simulated")
        for name, field in headers.items():
            self.send_header(name, field)
        self.end_headers()
        self.wfile.write(value if isinstance(value, bytes) else json.dumps(value).encode())

    def error(self, status, code):
        self.reply(
            status, {"error": {"code": code, "message": "private", "request_id": "req_simulated"}}
        )

    def do_GET(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        path = urlsplit(self.path).path
        if (self.command, path) == ("POST", "/v1/documents"):
            # Uploads are raw bytes. Record what identifies them, not the content.
            body = {"upload": raw.decode(), "type": self.headers.get("Content-Type")}
        else:
            body = json.loads(raw or b"{}")
        self.server.calls.append(
            (self.command, self.path, body, self.headers.get("Idempotency-Key"))
        )
        code = path.split("/")[-1]
        if self.headers.get("Authorization") != "Bearer anchor_test_example":
            return self.error(401, "invalid_api_key")
        if code in ERRORS:
            return self.error(ERRORS[code], code)
        if code == "redirect":
            return self.reply(307, {}, Location=self.server.trap)
        if path == "/v1/export":
            digest = sha256(EXPORT).hexdigest()
            return self.reply(200, EXPORT, "application/x-yaml", **{"X-Content-SHA256": digest})
        if path == "/v1/ask" and body.get("stream"):
            events = [{"type": "progress", "stage": "searching"}, dict(type="result", **ANSWER)]
            data = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
            return self.reply(200, (data + "data: [DONE]\n\n").encode(), "text/event-stream")
        return self.reply(*ROUTES.get((self.command, path), (404, {})))

    do_POST = do_PUT = do_DELETE = do_GET


@pytest.fixture
def gateway(monkeypatch):
    with (
        ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as gateway,
        ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as trap,
    ):
        gateway.trap = f"http://127.0.0.1:{trap.server_port}/trap"
        monkeypatch.setenv("ANCHOR_BASE_URL", f"http://127.0.0.1:{gateway.server_port}/v1/")
        monkeypatch.setenv("ANCHOR_API_KEY", "anchor_test_example")
        for server in (gateway, trap):
            server.calls = []
            Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield gateway.calls
        finally:
            gateway.shutdown()
            trap.shutdown()
        assert not trap.calls, "a client followed a redirect with its credentials"


def exercise_python():
    """Every public operation once, in the order tests/sdk/gateway_client.mjs repeats."""
    with Anchor() as client:
        assert client.readiness().ready
        source = client.connect("synthetic-source")
        assert client.sources().items[0].id == source.id
        assert client.source(source.id).database == "demo"
        document = client.upload(b"policy", name="policy.md")
        assert client.documents().items[0].id == document.id
        assert client.document(document.id).name == "policy.md"
        offered = client.available_models(provider="anthropic", api_key="synthetic-key")
        assert offered.models[0].id == "claude-sonnet-5-6"
        assert (
            client.configure_models(
                chat={
                    "provider": "anthropic",
                    "model": "claude-sonnet-5-6",
                    "api_key": "synthetic-key",
                }
            ).source
            == "workspace"
        )
        assert client.models().chat.model == "claude-sonnet-5-6"
        assert client.available_models().models[0].id == "claude-sonnet-5-6"
        job = client.build(
            source.id, document_ids=[document.id], mode="llm", idempotency_key="fixture"
        )
        assert job.wait().status == "ready"
        assert client.builds().items[0].id == job.id
        assert client.terms().items[0].name == "Orders"
        assert client.get("t").metrics[0].verified
        assert client.relationships().items[0].cardinality == "many_to_one"
        assert client.metrics().items[0].sql == "SELECT 1 AS value"
        assert client.rules().items[0].terms == ["t"]
        assert client.ontology() == ONTOLOGY
        assert client.search("orders").total == 1
        assert client.overview().complete and client.overview(2000).complete
        assert client.context("How many orders?").named == ["term:t"]
        assert client.context("How many orders?", 2000).text == CONTEXT["text"]
        assert client.ask("orders").answer == ANSWER["answer"]
        assert [e.type for e in client.stream("orders")] == ["progress", "result"]
        assert client.export() == EXPORT
        for code, status in ERRORS.items():
            with pytest.raises(APIError) as error:
                client.get(code)
            assert error.value.code == code and error.value.status == status
            assert "private" not in str(error.value)
        with pytest.raises(AnchorError):
            client.get("redirect")
        client.cancel(job.id)
        client.reset_models()
        client.remove_document(document.id)
        client.remove_source(source.id)

    with Anchor(api_key="anchor_test_invalid") as client, pytest.raises(APIError) as error:
        client.readiness()
    assert error.value.status == 401 and error.value.code == "invalid_api_key"


def test_gateway(gateway):
    exercise_python()
    build = {"source_id": "s", "document_ids": ["d"], "mode": "llm"}
    assert ("POST", "/v1/builds", build, "fixture") in gateway
    assert (
        "POST",
        "/v1/documents?name=policy.md",
        {"upload": "policy", "type": "application/octet-stream"},
        None,
    ) in gateway
    probe = {"provider": "anthropic", "api_key": "synthetic-key"}
    assert ("POST", "/v1/settings/models/available", probe, None) in gateway
    (configure,) = (call for call in gateway if call[0] == "PUT")
    assert configure[2] == {
        "chat": {"provider": "anthropic", "model": "claude-sonnet-5-6", "api_key": "synthetic-key"}
    }


@pytest.mark.parametrize(
    "page",
    ["README.md", "docs/python.md", "docs/cloud.md", "packages/python/README.md"],
)
def test_python_documentation_examples(gateway, page):
    """The single Python sample on each page runs as written against the fixture."""
    text = (ROOT / page).read_text(encoding="utf8")
    (snippet,) = re.findall(r"```python\n(.*?)```", text, re.DOTALL)
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() in {"SYSTEMROOT", "PATH", "ANCHOR_BASE_URL", "ANCHOR_API_KEY"}
    }
    env["DATABASE_URL"] = "synthetic-source"
    result = subprocess.run(
        [sys.executable, "-I", "-c", snippet],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    if page == "docs/cloud.md":
        assert not gateway
    else:
        assert ANSWER["answer"] in result.stdout


def test_cli_and_mcp(gateway):
    result = subprocess.run(
        [sys.executable, "-m", "anchor.cli", "doctor"],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    assert json.loads(result.stdout) == {"authenticated": True, "ready": True}
    assert "anchor_test_example" not in result.stdout + result.stderr
    (read,) = asyncio.run(build_server().call_tool("get_overview", {}))
    assert read.text == OVERVIEW["text"]
    (found,) = asyncio.run(build_server().call_tool("get_context", {"question": "How many?"}))
    assert found.text == CONTEXT["text"]
    assert [call[1] for call in gateway] == [
        "/v1/readiness",
        "/v1/overview",
        "/v1/context",
    ]


def test_same_wire_protocol(gateway):
    """Python and TypeScript issue byte-for-byte equivalent requests."""
    if not shutil.which("node") or not (ROOT / "packages/typescript/dist/index.js").exists():
        pytest.skip("Build the TypeScript SDK first (pnpm build)")
    exercise_python()
    expected = gateway.copy()
    gateway.clear()
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() in {"PATH", "SYSTEMROOT", "ANCHOR_BASE_URL", "ANCHOR_API_KEY"}
    }
    subprocess.run(
        ["node", "tests/sdk/gateway_client.mjs"], cwd=ROOT, env=env, check=True, timeout=20
    )
    assert gateway == expected
