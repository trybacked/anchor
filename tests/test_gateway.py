"""Local HTTP contract fixtures, not a hosted service or model integration."""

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

ROOT = Path(__file__).resolve().parents[1]
SOURCE = {
    "id": "s",
    "host": "demo",
    "port": 5432,
    "database": "demo",
    "status": "connected",
}
TERM = {"id": "t", "name": "Orders", "generation_status": "ready", "metrics": []}
DOCUMENT = {"data_layer": {}, "semantic_layer": {"terms": [TERM]}}
EXPORT = json.dumps(DOCUMENT).encode()
JOB = {"id": "j", "source_id": "s", "status": "queued", "error": None, "digest": None}
ANSWER = {
    "answer": "Simulated answer",
    "sql": None,
    "rows": [],
    "terms": [],
    "sources": [],
    "metadata": {},
}
ERRORS = {
    "insufficient_credits": 402,
    "usage_limit_exceeded": 429,
    "workspace_unavailable": 503,
}


def page(item):
    return {"items": [item], "total": 1, "skip": 0, "limit": 50}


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
        self.wfile.write(
            value if isinstance(value, bytes) else json.dumps(value).encode()
        )

    def do_GET(self):
        body = json.loads(
            self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}"
        )
        self.server.calls.append(
            (self.command, self.path, body, self.headers.get("Idempotency-Key"))
        )
        path = urlsplit(self.path).path
        code = path.split("/")[-1]
        if self.headers.get("Authorization") != "Bearer anchor_test_example":
            return self.reply(
                401,
                {
                    "error": {
                        "code": "invalid_api_key",
                        "message": "private",
                        "request_id": "req_simulated",
                    }
                },
            )
        if code in ERRORS:
            return self.reply(
                ERRORS[code],
                {
                    "error": {
                        "code": code,
                        "message": "private",
                        "request_id": "req_simulated",
                    }
                },
            )
        if code == "redirect":
            return self.reply(307, {}, Location=self.server.trap)
        if path == "/v1/export":
            return self.reply(
                200,
                EXPORT,
                "application/x-yaml",
                **{"X-Content-SHA256": sha256(EXPORT).hexdigest()},
            )
        if path == "/v1/ask" and body.get("stream"):
            events = [
                {"type": "progress", "stage": "searching"},
                dict(type="result", **ANSWER),
            ]
            data = "".join(f"data: {json.dumps(event)}\n\n" for event in events)
            return self.reply(
                200, (data + "data: [DONE]\n\n").encode(), "text/event-stream"
            )
        routes = {
            ("GET", "/v1/readiness"): (200, {"ready": True, "build_id": "j"}),
            ("POST", "/v1/sources"): (201, SOURCE),
            ("GET", "/v1/sources"): (200, page(SOURCE)),
            ("GET", "/v1/sources/s"): (200, SOURCE),
            ("DELETE", "/v1/sources/s"): (204, b""),
            ("POST", "/v1/builds"): (202, JOB),
            ("GET", "/v1/builds/j"): (
                200,
                dict(JOB, status="ready", digest=sha256(EXPORT).hexdigest()),
            ),
            ("DELETE", "/v1/builds/j"): (200, dict(JOB, status="cancelled")),
            ("GET", "/v1/ontology"): (200, DOCUMENT),
            ("GET", "/v1/ontology/terms"): (200, page(TERM)),
            ("GET", "/v1/ontology/terms/t"): (200, TERM),
            ("GET", "/v1/ontology/relationships"): (200, page({"kind": "joins"})),
            ("POST", "/v1/search"): (200, page(TERM)),
            ("POST", "/v1/ask"): (200, ANSWER),
        }
        self.reply(*routes.get((self.command, path), (404, {})))

    do_POST = do_DELETE = do_GET


@pytest.fixture
def gateway(monkeypatch):
    with (
        ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as gateway,
        ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as trap,
    ):
        gateway.trap = f"http://127.0.0.1:{trap.server_port}/trap"
        monkeypatch.setenv(
            "ANCHOR_BASE_URL", f"http://127.0.0.1:{gateway.server_port}/v1/"
        )
        monkeypatch.setenv("ANCHOR_API_KEY", "anchor_test_example")
        for server in (gateway, trap):
            server.calls = []
            Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield gateway.calls
        finally:
            gateway.shutdown()
            trap.shutdown()
        assert not trap.calls


def exercise_python():
    with Anchor() as client:
        assert client.readiness().ready
        source = client.connect("synthetic-source")
        assert client.sources().items[0].id == source.id
        assert client.source(source.id).database == "demo"
        job = client.build(source.id, idempotency_key="fixture")
        assert job.wait().status == "ready"
        assert client.terms().items[0].name == "Orders"
        assert client.get("t").id == "t"
        assert client.relationships().items[0].kind == "joins"
        assert client.ontology() == DOCUMENT
        assert client.search("orders").total == 1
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
        client.remove_source(source.id)

    with (
        Anchor(api_key="anchor_test_invalid") as client,
        pytest.raises(APIError) as error,
    ):
        client.readiness()
    assert error.value.status == 401 and error.value.code == "invalid_api_key"


def test_gateway(gateway):
    exercise_python()
    assert ("POST", "/v1/builds", {"source_id": "s"}, "fixture") in gateway


@pytest.mark.parametrize(
    "page",
    ["README.md", "docs/python.md", "docs/cloud.md", "packages/python/README.md"],
)
def test_python_documentation_examples(gateway, page):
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
    assert "anchor_test_example" not in result.stdout + result.stderr
    _, ready = asyncio.run(build_server().call_tool("check_readiness", {}))
    assert ready["ready"] is True
    assert [call[1] for call in gateway] == ["/v1/readiness"] * 2


def test_same_wire_protocol(gateway):
    if (
        not shutil.which("node")
        or not (ROOT / "packages/typescript/dist/index.js").exists()
    ):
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
        ["node", "tests/gateway_client.mjs"], cwd=ROOT, env=env, check=True, timeout=20
    )
    assert gateway == expected
