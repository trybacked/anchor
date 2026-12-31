import hashlib
import json
import os
import stat

import httpx
import pytest

import anchor
from anchor import (
    Anchor,
    AnchorError,
    AnchorTimeout,
    APIError,
    ConfigurationError,
    IntegrityError,
    ProtocolError,
    TransportError,
    cli,
)

SOURCE = {
    "id": "s",
    "host": "demo",
    "port": 5432,
    "database": "db",
    "status": "connected",
}
JOB = {"id": "b", "source_id": "s", "status": "queued"}
TERM = {"id": "t", "name": "Orders", "native": 1}
RELATIONSHIP = {
    "id": "r",
    "name": "has",
    "from_term": "t",
    "to_term": "u",
    "cardinality": "many_to_one",
}
ANSWER = {"answer": "Ten", "sql": "private SQL", "rows": [{"value": "private row"}]}
DATA = b"terms: []\n"
SHA = hashlib.sha256(DATA).hexdigest()


@pytest.fixture
def mock(monkeypatch):
    monkeypatch.setenv("ANCHOR_API_KEY", "test-key")
    monkeypatch.setenv("ANCHOR_BASE_URL", "https://api.example")
    requests, replies = [], []

    def handle(request):
        assert request.headers["Authorization"] == "Bearer test-key"
        assert str(request.url).startswith("https://api.example/v1/")
        requests.append(request)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, httpx.Response) else httpx.Response(200, json=reply)

    def client():
        return Anchor(transport=httpx.MockTransport(handle))

    monkeypatch.setattr(cli, "Anchor", client)
    with client() as sdk:
        yield sdk, requests, replies


def page(item):
    return {"items": [item], "total": 1, "skip": 0, "limit": 50}


def test_source_build_lifecycle(mock):
    sdk, calls, replies = mock
    replies.extend(
        [
            SOURCE,
            page(SOURCE),
            SOURCE,
            JOB,
            dict(JOB, status="ready", digest=SHA),
            JOB,
            dict(JOB, status="cancelled"),
            httpx.Response(204),
        ]
    )
    assert sdk.connect(url="postgresql://db").id == "s"
    assert json.loads(calls[0].content) == {"url": "postgresql://db"}
    assert sdk.sources(skip=2, limit=5).items[0].host == "demo"
    assert calls[-1].url.query == b"skip=2&limit=5"
    assert sdk.source("s").database == "db"
    job = sdk.build(source_id="s", idempotency_key="unique")
    assert calls[-1].headers["Idempotency-Key"] == "unique"
    assert json.loads(calls[-1].content) == {"source_id": "s"}
    with pytest.raises(AnchorTimeout):
        job.wait(timeout=0)
    assert job.wait(timeout=2).digest == SHA
    assert sdk.status("b").status == "queued"
    assert sdk.cancel("b").wait().status == "cancelled"
    assert sdk.remove_source("s") is None
    assert [(r.method, r.url.path) for r in calls] == [
        ("POST", "/v1/sources"),
        ("GET", "/v1/sources"),
        ("GET", "/v1/sources/s"),
        ("POST", "/v1/builds"),
        ("GET", "/v1/builds/b"),
        ("GET", "/v1/builds/b"),
        ("DELETE", "/v1/builds/b"),
        ("DELETE", "/v1/sources/s"),
    ]


def test_ontology_and_queries(mock):
    sdk, calls, replies = mock
    replies.extend(
        [
            {"ready": True, "build_id": "b"},
            {"native": True},
            page(TERM),
            page(RELATIONSHIP),
            page(TERM),
            TERM,
            ANSWER,
        ]
    )
    assert sdk.readiness().ready
    assert sdk.ontology()["native"]
    assert sdk.terms().items[0].model_dump()["native"] == 1
    assert sdk.relationships().items[0].cardinality == "many_to_one"
    assert sdk.search("orders", limit=3).items[0].id == "t"
    assert json.loads(calls[-1].content) == {"query": "orders", "limit": 3}
    assert sdk.get("a/b ?").name == "Orders"
    assert calls[-1].url.raw_path == b"/v1/ontology/terms/a%2Fb%20%3F"
    assert sdk.ask("How many?").answer == "Ten"
    assert json.loads(calls[-1].content) == {"question": "How many?", "stream": False}


def stream_response():
    data = ': ping\r\n\r\ndata: {"type":"progress","stage":"searching"}\r\n\r\n'
    data += f"data: {json.dumps(dict(ANSWER, type='result'))}\n\ndata: [DONE]\n\n"
    return httpx.Response(200, content=iter([data[:20].encode(), data[20:].encode()]))


def test_sse(mock):
    sdk, calls, replies = mock
    replies.append(stream_response())
    progress, result = sdk.stream("count")
    assert progress.stage == "searching" and result.answer == "Ten"
    assert json.loads(calls[-1].content) == {"question": "count", "stream": True}
    for data in (
        '{"type":"error","message":"private"}',
        "private",
        "[DONE]",
        '{"type":"result","answer":"a"}',
    ):
        replies.append(httpx.Response(200, text=f"data: {data}\n\n"))
        with pytest.raises(AnchorError) as exc:
            list(sdk.stream("count"))
        assert "private" not in str(exc.value)


@pytest.mark.parametrize(
    "origin",
    ["http://example.com", "https://user:secret@example.com", "http://localhost.evil"],
)
def test_origins(origin):
    with pytest.raises(ConfigurationError):
        Anchor("key", origin)


def test_safe_errors_and_no_redirects(mock):
    sdk, calls, replies = mock
    replies.extend(
        [
            httpx.Response(307, headers={"Location": "https://other.example"}),
            httpx.Response(
                403,
                json={"error": {"code": "denied", "message": "private", "request_id": "r"}},
            ),
            httpx.ConnectError("private"),
            {"id": "private"},
        ]
    )
    with pytest.raises(APIError) as redirect:
        sdk.sources()
    assert redirect.value.status == 307 and len(calls) == 1
    for error in (APIError, TransportError, ProtocolError):
        with pytest.raises(error) as exc:
            sdk.sources()
        assert "private" not in str(exc.value)
        if error is APIError:
            assert exc.value.code == "denied" and exc.value.request_id == "r"


def test_cli_private_output(mock, monkeypatch, capsys):
    _, calls, replies = mock
    monkeypatch.setenv("DATABASE_URL", "postgresql://private")
    replies.extend([SOURCE, ANSWER, stream_response(), ANSWER])
    assert cli.main(["connect"]) == 0
    assert json.loads(calls[0].content)["url"] == "postgresql://private"
    assert cli.main(["ask", "count"]) == cli.main(["stream", "count"]) == 0
    with pytest.raises(SystemExit):
        cli.main(["connect", "postgresql://private"])
    output = capsys.readouterr()
    assert "Ten" in output.out and "private" not in output.out + output.err
    assert cli.main(["ask", "count", "--show-sql", "--show-rows"]) == 0
    assert json.loads(capsys.readouterr().out) == {**ANSWER, "columns": [], "terms": []}


def test_export(mock, tmp_path):
    sdk, calls, replies = mock
    good = httpx.Response(200, content=DATA, headers={"X-Content-SHA256": SHA})
    replies.extend(
        [
            httpx.Response(200, content=DATA),
            httpx.Response(200, content=b"bad", headers=good.headers),
            good,
            good,
            good,
        ]
    )
    with pytest.raises(IntegrityError):
        sdk.export()
    assert json.loads(calls[-1].content) == {}
    path = tmp_path / "export.yml"
    args = ["export", str(path), "--digest", SHA]
    assert cli.main(args) == 1 and not path.exists()
    assert cli.main(args) == 0 and path.read_bytes() == DATA
    assert json.loads(calls[-1].content) == {"digest": SHA}
    if os.name == "posix":
        assert not stat.S_IMODE(path.stat().st_mode) & 0o077
    assert cli.main(args) == 1
    with pytest.raises(IntegrityError):
        sdk.export(digest="0" * 64)


@pytest.mark.parametrize(
    ("key", "origin"),
    [
        ("anchor_live_fixture", "https://api.backed.app"),
        ("anchor_local_fixture", "http://localhost:8000"),
        ("anchor_live_" + "x" * 38, "http://localhost:8000"),
        ("anchor_test_" + "y" * 38, "http://localhost:8000"),
        ("opaque+/=!", "http://localhost:8000"),
    ],
)
def test_default_routing(monkeypatch, key, origin):
    monkeypatch.delenv("ANCHOR_BASE_URL", raising=False)
    monkeypatch.setenv("ANCHOR_API_KEY", key)
    monkeypatch.setenv("ANCHOR_TIMEOUT", "8")

    def respond(request):
        assert str(request.url) == origin + "/v1/readiness"
        assert request.extensions["timeout"]["read"] == 8
        return httpx.Response(200, json={"ready": False, "build_id": None})

    with Anchor(transport=httpx.MockTransport(respond)) as client:
        assert not client.readiness().ready


@pytest.mark.parametrize("key", ["anchor_local_fixture", "legacy", "anchor_live_" + "x" * 38])
def test_registration_never_falls_back_to_cloud(monkeypatch, key):
    monkeypatch.setenv("ANCHOR_API_KEY", key)
    monkeypatch.delenv("ANCHOR_BASE_URL", raising=False)
    calls = []

    def offline(request):
        calls.append((str(request.url), json.loads(request.content)))
        raise httpx.ConnectError("offline")

    with (
        Anchor(transport=httpx.MockTransport(offline)) as client,
        pytest.raises(TransportError),
    ):
        client.connect("synthetic-source")
    assert calls == [("http://localhost:8000/v1/sources", {"url": "synthetic-source"})]


@pytest.mark.parametrize(
    "key",
    [
        "anchor_local_fixture",
        "legacy",
        "anchor_test_fixture",
        "anchor_live_" + "x" * 38,
    ],
)
def test_stale_production_environment(monkeypatch, key):
    monkeypatch.setenv("ANCHOR_BASE_URL", "https://api.backed.app/v1/")
    monkeypatch.setenv("ANCHOR_API_KEY", key)
    with pytest.raises(ConfigurationError):
        Anchor()


@pytest.mark.parametrize(
    "origin",
    [
        "https://custom.example/v1",
        "https://custom.example/v1/",
        "http://[::1]/",
        "http://127.0.0.1",
    ],
)
def test_explicit_options_override_env(monkeypatch, origin):
    monkeypatch.setenv("ANCHOR_API_KEY", "anchor_live_fixture")
    monkeypatch.setenv("ANCHOR_BASE_URL", "https://api.backed.app")
    monkeypatch.setenv("ANCHOR_TIMEOUT", "bad")

    def respond(request):
        assert request.headers["authorization"] == "Bearer anchor_test_fixture"
        assert request.url.path == "/v1/builds/b"
        assert request.url.host == httpx.URL(origin).host
        assert request.extensions["timeout"]["read"] == 2.5
        return httpx.Response(200, json=JOB)

    with Anchor(
        "anchor_test_fixture",
        origin,
        timeout=2.5,
        transport=httpx.MockTransport(respond),
    ) as sdk:
        assert sdk.status("b").id == "b"


@pytest.mark.parametrize(
    ("key", "origin"),
    [
        ("anchor_live_fixture", "http://localhost"),
        ("anchor_test_fixture", None),
        ("anchor_test_fixture", "https://API.backed.app:443/v1"),
        ("anchor_local_fixture", "https://staging.backed.app"),
        ("opaque!", "https://backed.app"),
        ("anchor_live_" + "x" * 38, "https://api.backed.app"),
        *[
            (key, "https://custom.example")
            for key in (
                "",
                " ",
                "a b",
                "bad\n",
                "anchor_",
                "anchor_live",
                "ANCHOR_TEST_bad",
                "anchor_live_",
                "anchor_local_!",
                "anchor_test_?",
            )
        ],
        *[
            ("legacy", url)
            for url in (
                "",
                "https://example.org?",
                "https://example.org/#",
                "https://example.org/abc/../v1",
                "https://example.org/v2",
                "https://example.org:0",
                "https://example.org:65536",
                "http://127.0.0.2",
                "https://api.backed.app.",
                "https://api%2ebacked.app",
                "https://@host",
                "https://foo..example",
                "https://0.0.0.0",
                "https://[::]",
            )
        ],
    ],
)
def test_invalid_configuration(monkeypatch, key, origin):
    monkeypatch.delenv("ANCHOR_BASE_URL", raising=False)
    monkeypatch.setenv("ANCHOR_API_KEY", "valid")
    with pytest.raises(ConfigurationError):
        Anchor(key, origin)


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan"), True])
def test_invalid_timeout(timeout):
    with pytest.raises(ConfigurationError):
        Anchor("legacy", "https://custom.example", timeout=timeout)


@pytest.mark.parametrize(
    ("status", "code", "error"),
    [
        (400, None, anchor.BadRequestError),
        (401, None, anchor.AuthenticationError),
        (402, None, anchor.PaymentRequiredError),
        (403, None, anchor.PermissionDeniedError),
        (404, None, anchor.NotFoundError),
        (409, None, anchor.ConflictError),
        (422, None, anchor.ValidationError),
        (429, None, anchor.RateLimitError),
        (503, None, anchor.ServerError),
        (429, "usage_limit_exceeded", anchor.UsageLimitExceededError),
        (402, "insufficient_credits", anchor.InsufficientCreditsError),
        (503, "workspace_unavailable", anchor.WorkspaceUnavailableError),
    ],
)
def test_typed_errors(mock, status, code, error):
    sdk, _, replies = mock
    replies.append(httpx.Response(status, json={"error": {"code": code, "message": "private"}}))
    with pytest.raises(error) as exc:
        sdk.readiness()
    assert exc.value.status == status and exc.value.code == code
    assert "private" not in str(exc.value)


def test_gateway_cannot_echo_credentials_in_error_fields():
    key = "anchor_test_example"
    transport = httpx.MockTransport(
        lambda _: httpx.Response(
            401,
            json={"error": {"message": key, "code": key, "request_id": "req_" + key}},
        )
    )
    with (
        Anchor(key, "http://localhost", transport=transport) as client,
        pytest.raises(APIError) as error,
    ):
        client.readiness()
    assert error.value.code is None and error.value.request_id is None
    assert key not in str(error.value)


def test_cli_shortcuts(mock, tmp_path, monkeypatch, capsys):
    _, requests, replies = mock
    monkeypatch.chdir(tmp_path)
    readiness = {"ready": False, "build_id": None}
    replies.extend(
        [
            readiness,
            readiness,
            page(SOURCE),
            JOB,
            dict(page(SOURCE), total=2),
            {"items": [], "total": 0, "skip": 0, "limit": 2},
            {"items": [], "total": 0, "skip": 0, "limit": 1},
            httpx.Response(200, content=DATA, headers={"X-Content-SHA256": SHA}),
        ]
    )
    assert cli.main(["doctor"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "authenticated": True,
        "ready": False,
    }
    assert cli.main(["status"]) == 0
    assert json.loads(capsys.readouterr().out) == readiness
    assert cli.main(["build"]) == 0
    assert json.loads(requests[-1].content) == {"source_id": "s"}
    assert cli.main(["build"]) == cli.main(["build"]) == 1
    assert sum(r.method == "POST" for r in requests) == 1
    assert cli.main(["export"]) == 0
    assert (tmp_path / "ontology.yaml").read_bytes() == DATA
