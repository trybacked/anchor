"""Real PostgreSQL control plane, explicitly simulated engine and source validator."""

import base64
import json
import secrets
from pathlib import Path

import psycopg
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from apps.api import source
from apps.api.contract import API_SPEC, VERSION
from apps.api.engine import Engine, database
from apps.api.main import application, create_app
from apps.api.openapi import schema
from apps.api.store import Store

NATIVE = (
    Path(__file__).parents[1] / "packages/typescript/examples/net.yaml"
).read_bytes()


@pytest.fixture(scope="module")
def dsn(tmp_path_factory):
    pgserver = pytest.importorskip("pgserver")
    server = pgserver.get_server(tmp_path_factory.mktemp("control"))
    try:
        yield server.get_uri()
    finally:
        server.cleanup()


@pytest.fixture
def api(dsn, monkeypatch):
    monkeypatch.setenv("ANCHOR_MODELS_ENABLED", "false")
    key = "anchor_" + secrets.token_hex(32)
    store = Store(dsn, Fernet.generate_key())
    engine = Engine(store, dsn)
    with TestClient(create_app(store, key, engine, worker=False)) as client:
        with psycopg.connect(dsn) as db:
            db.execute("TRUNCATE anchor_sources CASCADE")
        store.migrate()
        client.headers["Authorization"] = "Bearer " + key
        yield client, store, engine


def test_runtime_contract_and_private_logs(api, monkeypatch, capsys):
    client, store, engine = api
    assert API_SPEC.read_text(encoding="utf8") == schema()
    assert client.get("/openapi.json").json() == json.loads(schema())
    assert not capsys.readouterr().out
    monkeypatch.setenv("ANCHOR_USAGE_LOGS", "true")
    app = create_app(store, "anchor_" + secrets.token_hex(32), engine, worker=False)
    with TestClient(app) as logged:
        response = logged.get(
            "/v1/sources/private?secret=private",
            headers={
                "X-Request-ID": "private",
                "X-Workspace-ID": "private",
                "Authorization": "Bearer private",
            },
        )
        assert response.status_code == 401
        assert response.headers["X-Anchor-Version"] == VERSION
        output = capsys.readouterr().out
        assert "private" not in output
        record = json.loads(output)
        assert record["request_id"] == response.headers["X-Request-ID"]
        assert record["operation"] == "get_source"
        assert record["time_to_headers_ms"] >= 0


def test_initialization_rejects_invalid_fernet(monkeypatch):
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql://rail:secret@metadata.internal:5432/anchor",
    )
    monkeypatch.setenv("ANCHOR_API_KEY", "anchor_local_" + secrets.token_urlsafe(32))
    monkeypatch.setenv("ANCHOR_ENCRYPTION_KEY", "not-a-fernet-key")
    with pytest.raises(RuntimeError, match="Fernet"):
        application()


def test_initialization_from_database_url(monkeypatch):
    monkeypatch.delenv("POSTGRES_HOST", raising=False)
    monkeypatch.delenv("PGHOST", raising=False)
    monkeypatch.setenv(
        "DATABASE_PRIVATE_URL",
        "postgresql://rail:secret@metadata.internal:5432/anchor",
    )
    monkeypatch.setenv("ANCHOR_API_KEY", "anchor_local_" + secrets.token_urlsafe(32))
    monkeypatch.setenv("ANCHOR_ENCRYPTION_KEY", Fernet.generate_key().decode())
    assert application().version == VERSION


def test_initialization(monkeypatch, tmp_path):
    monkeypatch.setenv("ANCHOR_SECRETS_DIR", str(tmp_path))
    for name, value in {
        "api_key": "anchor_local_" + secrets.token_urlsafe(32),
        "db_password": "fixture",
        "encryption_key": Fernet.generate_key().decode(),
    }.items():
        (tmp_path / name).write_text(value)
    for name, value in {
        "HOST": "localhost",
        "PORT": "5432",
        "DB": "fixture",
        "USER": "fixture",
    }.items():
        monkeypatch.setenv("POSTGRES_" + name, value)
    assert application().version == VERSION
    monkeypatch.setenv("ANCHOR_SHUTDOWN_SECONDS", "0")
    with pytest.raises((RuntimeError, ValueError)):
        application()


def test_auth_and_schema(api):
    client, _, _ = api
    spec = client.get("/openapi.json").json()
    assert len(spec["paths"]) == 13
    assert (
        "text/event-stream"
        in spec["paths"]["/v1/ask"]["post"]["responses"]["200"]["content"]
    )
    assert client.get("/v1/readiness").json() == {"ready": False, "build_id": None}
    assert client.get("/v1/ontology").status_code == 409
    assert client.get("/v1/ontology/terms?limit=101").status_code == 422
    for body in [{"url": "private-value"}, {"token": "private-value"}]:
        response = client.post("/v1/sources", json=body)
        assert response.status_code == 422
        assert (
            response.headers["x-request-id"] == response.json()["error"]["request_id"]
        )
        assert "private-value" not in response.text
    client.headers.pop("authorization")
    assert client.get("/v1/health").status_code == 200
    for path, operations in spec["paths"].items():
        if path == "/v1/health":
            continue
        for method, op in operations.items():
            assert op["security"]
            assert client.request(method, path.replace("{id}", "x")).status_code == 401
    assert (
        client.get("/v1/sources", headers={"authorization": "Bearer wrong"}).status_code
        == 401
    )


def test_mock_engine_lifecycle(api, monkeypatch, dsn):
    client, store, engine = api

    def metadata(url, allowed=None):
        return {"host": "demo", "database": "shop", "port": 5432, "engine_url": url}

    monkeypatch.setattr(source, "validate", metadata)
    body = {"url": "private-value"}
    response = client.post("/v1/sources", json=body)
    assert response.status_code == 201 and "private-value" not in response.text
    assert client.post("/v1/sources", json=body).status_code == 409
    sid = response.json()["id"]
    builds = {"source_id": sid}
    assert client.post("/v1/builds", json=builds).status_code == 503
    monkeypatch.setenv("ANCHOR_MODELS_ENABLED", "true")
    monkeypatch.setenv("DEFAULT_MODELS_API_KEY", secrets.token_hex())
    monkeypatch.setattr(engine, "_environment", lambda _: {})
    monkeypatch.setattr(engine, "_migrate", lambda *args: None)

    def simulated(env, request, cancelled, deadline):
        yield {"stage": "compiling"}
        yield {"stage": "validating"}
        yield {"native": base64.b64encode(NATIVE).decode()}

    monkeypatch.setattr(engine, "_run", simulated)

    def submit():
        result = client.post("/v1/builds", json=builds)
        assert result.status_code == 202
        return result.json()

    cancelled = submit()
    assert (
        client.delete("/v1/builds/" + cancelled["id"]).json()["status"] == "cancelled"
    )
    job = submit()
    assert client.delete("/v1/sources/" + sid).status_code == 409
    with psycopg.connect(dsn, autocommit=True) as db:
        engine.build(store.claim(), db)
        published = client.get("/v1/builds/" + job["id"]).json()
        assert published["status"] == "ready"
        next_job = submit()
        monkeypatch.setattr(engine, "_run", lambda *args: iter([]))
        engine.build(store.claim(), db)
        assert store.job(next_job["id"])["status"] == "failed"
        assert store.current() == published
        assert {
            r[0]
            for r in db.execute("SELECT datname FROM pg_database")
            if r[0].startswith("anchor_build_")
        } == {database(job), database(next_job)}
        engine.retire(db)
        assert db.execute(
            "SELECT datname FROM pg_database WHERE datname LIKE 'anchor_build_%'"
        ).fetchall() == [(database(job),)]
    assert client.get("/v1/readiness").json()["build_id"] == job["id"]
    assert client.get("/v1/ontology/terms").json()["total"] == 1
    assert (
        client.get("/v1/ontology/terms/revenue").json()["metrics"][0]["id"] == "net_eur"
    )
    assert client.get("/v1/ontology/terms/missing").status_code == 404
    assert client.get("/v1/ontology/relationships").json()["total"] == 0
    snapshot = client.post("/v1/export", json={"digest": published["digest"]})
    assert (
        snapshot.content == NATIVE
        and snapshot.headers["x-content-sha256"] == published["digest"]
    )

    def fake_query(job, op, **kwargs):
        if op == "search":
            yield {"ids": ["revenue"]}
        else:
            yield {"type": "progress", "stage": "searching", "thought": "private"}
            yield {
                "type": "result",
                "answer": "140",
                "rows": [],
                "terms": [],
                "sources": [],
                "metadata": {},
                "sql": None,
                "thoughts": "private",
            }

    monkeypatch.setattr(engine, "query", fake_query)
    assert (
        client.post("/v1/search", json={"query": "net"}).json()["items"][0]["id"]
        == "revenue"
    )
    for stream in (False, True):
        response = client.post("/v1/ask", json={"question": "net?", "stream": stream})
        assert "private" not in response.text and "140" in response.text
        assert ("[DONE]" in response.text) == stream
    assert client.delete("/v1/sources/" + sid).status_code == 204
    assert (
        client.post("/v1/export", json={"digest": published["digest"]}).status_code
        == 404
    )
    assert not client.get("/v1/readiness").json()["ready"]
