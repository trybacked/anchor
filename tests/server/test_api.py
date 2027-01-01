"""The v1 API end to end: real PostgreSQL, real engine, scripted model."""

import json
import secrets
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import psycopg
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from anchor_engine import from_yaml
from anchor_server.app import application, create_app
from anchor_server.contract import VERSION
from anchor_server.worker import Worker
from support.server import ADMIN, KEY, make_runtime
from support.store import NET_REVENUE, POLICY, make_pdf, net_revenue_sql

SOURCE = {"url": "postgresql://reader:private-value@demo:5432/store"}


POLICY_BYTES = POLICY.encode()


def upload(client, name="Revenue policy.md", data=POLICY_BYTES, **headers):
    return client.post("/v1/documents", params={"name": name}, content=data, headers=headers)


def build_and_run(client, runtime, **body):
    job = client.post("/v1/builds", json=body)
    assert job.status_code == 202, job.text
    assert Worker(runtime).run_once()
    done = client.get("/v1/builds/" + job.json()["id"]).json()
    assert done["status"] == "ready", done["error"]
    return done


def test_contract_headers_and_private_logs(client, runtime, capsys):
    spec = client.get("/openapi.json").json()
    assert spec["info"]["version"] == VERSION and len(spec["paths"]) == 21  # paths, not operations
    assert "text/event-stream" in spec["paths"]["/v1/ask"]["post"]["responses"]["200"]["content"]
    assert not capsys.readouterr().out, "silent by default"

    logged = type(runtime.settings)(**{**runtime.settings.__dict__, "usage_logs": True})
    runtime.settings = logged
    response = client.get(
        "/v1/sources/private?secret=private",
        headers={
            "X-Request-ID": "private",
            "X-Workspace-ID": "private",
            "Authorization": "Bearer private",
        },
    )
    assert response.status_code == 401
    assert response.headers["X-Anchor-Version"] == VERSION
    assert response.headers["Cache-Control"] == "no-store"
    output = capsys.readouterr().out
    assert "private" not in output
    record = json.loads(output)
    assert record["request_id"] == response.headers["X-Request-ID"] != "private"
    assert record["operation"] == "get_source" and record["time_to_headers_ms"] >= 0


def test_every_operation_requires_exactly_one_valid_key(client):
    spec = client.get("/openapi.json").json()
    assert client.get("/v1/readiness").json() == {"ready": False, "build_id": None}
    for path in ("/v1/ontology", "/v1/ontology/terms", "/v1/ontology/metrics"):
        assert client.get(path).json()["error"]["code"] == "not_ready"
    assert client.get("/v1/ontology/terms?limit=101").status_code == 422
    for body in ({"url": "private-value"}, {"token": "private-value"}):
        response = client.post("/v1/sources", json=body)
        assert response.status_code == 422
        assert response.headers["x-request-id"] == response.json()["error"]["request_id"]
        assert "private-value" not in response.text

    client.headers.pop("authorization")
    assert client.get("/v1/health").json() == {"status": "ok"}
    for path, operations in spec["paths"].items():
        if path == "/v1/health":
            continue
        for method, operation in operations.items():
            assert operation["security"], path
            response = client.request(method, path.replace("{id}", "x"))
            assert response.status_code == 401 and response.headers["www-authenticate"] == "Bearer"
    assert client.get("/v1/sources", headers={"authorization": "Bearer wrong"}).status_code == 401
    twice = [("authorization", "Bearer " + KEY), ("authorization", "Bearer " + KEY)]
    assert client.get("/v1/sources", headers=twice).status_code == 401


def test_source_documents_build_and_query_lifecycle(client, runtime, admitted, scripted):
    registered = client.post("/v1/sources", json=SOURCE)
    assert registered.status_code == 201 and "private-value" not in registered.text
    source = registered.json()
    assert source == {
        "id": source["id"],
        "kind": "postgres",
        "host": "demo",
        "port": 5432,
        "database": "store",
        "status": "connected",
    }
    assert client.post("/v1/sources", json=SOURCE).json()["error"]["code"] == "source_exists"
    with psycopg.connect(runtime.settings.dsn) as db:
        (credential,) = db.execute("SELECT credential FROM anchor_sources").fetchone()
    assert b"private-value" not in bytes(credential)

    lines = POLICY.splitlines()
    document = upload(client, "Revenue policy.pdf", make_pdf([lines[:8], lines[8:]])).json()
    assert (document["media_type"], document["pages"]) == ("application/pdf", 2)

    queued = client.post(
        "/v1/builds", json={"source_id": source["id"], "instructions": "Amounts are in EUR."}
    )
    assert queued.status_code == 202
    job = queued.json()
    assert (job["status"], job["mode"], job["document_ids"]) == ("queued", None, [document["id"]])
    assert (
        client.post("/v1/builds", json={"source_id": source["id"]}).json()["error"]["code"]
        == "build_active"
    )
    assert client.delete("/v1/sources/" + source["id"]).json()["error"]["code"] == "source_busy"
    assert Worker(runtime).run_once() and not Worker(runtime).run_once()

    done = client.get("/v1/builds/" + job["id"]).json()
    assert (done["status"], done["mode"], done["error"]) == ("ready", "llm", None)
    assert done["usage"]["requests"] == 11 and done["progress"] is None
    assert any("Dangerous" in warning for warning in done["warnings"])
    assert done["started_at"] and done["finished_at"] >= done["started_at"]
    assert client.get("/v1/builds").json()["items"][0]["id"] == job["id"]
    assert client.get("/v1/readiness").json() == {"ready": True, "build_id": job["id"]}
    assert all("Amounts are in EUR." in call.system for call in scripted.calls)

    ontology = client.get("/v1/ontology").json()
    assert ontology["format"] == "anchor.ontology/v1" and ontology["generator"]["mode"] == "llm"
    assert [s["kind"] for s in ontology["sources"]] == ["database", "document"]
    assert len(ontology["catalog"]["tables"]) == 6

    terms = client.get("/v1/ontology/terms").json()
    assert (
        terms["total"] == 7
        and client.get("/v1/ontology/terms?skip=6").json()["items"][0]["id"] == "churned_customer"
    )
    payment = client.get("/v1/ontology/terms/payment").json()
    assert [m["id"] for m in payment["metrics"]] == ["net_revenue"] and payment["score"] is None
    customer = client.get("/v1/ontology/terms/customer").json()
    assert customer["synonyms"] == ["Client"] and customer["evidence"][0]["page"] == 1
    assert client.get("/v1/ontology/terms/missing").json()["error"]["code"] == "not_found"
    assert client.get("/v1/ontology/relationships").json()["total"] == 6
    metrics = client.get("/v1/ontology/metrics").json()["items"]
    assert {m["id"]: m["verified"] for m in metrics} == {"net_revenue": True, "order_count": True}
    assert client.get("/v1/ontology/rules").json()["items"][0]["terms"] == ["order"]

    hits = client.post("/v1/search", json={"query": "client", "limit": 3}).json()
    assert hits["items"][0]["id"] == "customer" and hits["items"][0]["score"] == 1.0
    assert client.post("/v1/search", json={"query": "  "}).status_code == 422

    whole = client.get("/v1/overview").json()
    assert whole["complete"] and whole["build_id"] == done["id"]
    assert "Net revenue" in whole["text"] and "TABLES" in whole["text"]
    assert not client.get("/v1/overview", params={"budget": 1000}).json()["complete"]
    assert client.get("/v1/overview", params={"budget": 1}).status_code == 422

    found = client.post("/v1/context", json={"question": "Net revenue by month"}).json()
    assert found["named"] == ["metric:net_revenue"] and found["build_id"] == done["id"]
    assert "SQL: SELECT" in found["text"] and not found["truncated"]
    assert client.post("/v1/context", json={"question": " "}).status_code == 422

    answer = client.post("/v1/ask", json={"question": "What is net revenue?"}).json()
    assert answer["answer"] == f"Net revenue is {NET_REVENUE}.00 EUR."
    assert answer["sql"] == net_revenue_sql("public")
    assert (answer["columns"], answer["rows"]) == (["value"], [{"value": f"{NET_REVENUE}.00"}])
    assert answer["terms"] == ["payment", "refund"] and answer["sources"] == [source["id"]]
    assert (
        answer["metadata"]["build_id"] == job["id"] and answer["metadata"]["usage"]["requests"] == 2
    )
    definition = client.post("/v1/ask", json={"question": "What is a customer?"}).json()
    assert definition["sql"] is None and definition["sources"] == [] and definition["rows"] == []

    with client.stream(
        "POST", "/v1/ask", json={"question": "What is net revenue?", "stream": True}
    ) as stream:
        assert stream.headers["content-type"].startswith("text/event-stream")
        frames = [line[6:] for line in stream.iter_lines() if line.startswith("data: ")]
    assert frames[-1] == "[DONE]"
    events = [json.loads(frame) for frame in frames[:-1]]
    assert [e.get("stage") for e in events[:-1]] == [
        "searching",
        "planning",
        "querying",
        "answering",
    ]
    assert events[-1]["type"] == "result" and events[-1]["rows"] == answer["rows"]

    exported = client.post("/v1/export", json={"digest": done["digest"]})
    assert exported.headers["content-type"].startswith("application/x-yaml")
    assert (
        exported.headers["x-content-sha256"]
        == done["digest"]
        == sha256(exported.content).hexdigest()
    )
    assert from_yaml(exported.content).metric("net_revenue").verified
    assert client.post("/v1/export").content == exported.content
    assert client.post("/v1/export", json={"digest": "0" * 64}).status_code == 404

    # Removing the document keeps the published ontology and its citations.
    assert client.delete("/v1/documents/" + document["id"]).status_code == 204
    assert client.get("/v1/ontology/terms/customer").json()["evidence"]
    assert client.delete("/v1/sources/" + source["id"]).status_code == 204
    assert client.post("/v1/export", json={"digest": done["digest"]}).status_code == 404
    assert client.get("/v1/readiness").json() == {"ready": False, "build_id": None}


def test_without_a_model_builds_are_deterministic_and_questions_are_refused(
    client, runtime, admitted, store_url, monkeypatch
):
    from anchor_engine import PostgresSource

    monkeypatch.setattr(
        runtime, "open_source", lambda store, source_id: PostgresSource(store_url, name="store")
    )
    source = client.post("/v1/sources", json=SOURCE).json()
    refused = client.post("/v1/builds", json={"source_id": source["id"], "mode": "llm"})
    assert (refused.status_code, refused.json()["error"]["code"]) == (503, "models_disabled")
    done = build_and_run(client, runtime, source_id=source["id"])
    assert (done["status"], done["mode"], done["usage"]) == (
        "ready",
        "deterministic",
        {"requests": 0, "input_tokens": 0, "output_tokens": 0},
    )
    assert client.get("/v1/ontology/terms").json()["total"] == 6
    assert client.post("/v1/search", json={"query": "orders"}).json()["items"][0]["id"] == "order"
    for stream in (False, True):
        response = client.post("/v1/ask", json={"question": "How many orders?", "stream": stream})
        assert (response.status_code, response.json()["error"]["code"]) == (503, "models_disabled")
    assert client.get("/v1/settings/models").json() == {
        "chat": None,
        "embedding": None,
        "source": "none",
    }
    assert client.get("/v1/settings/models/available").status_code == 503


def test_documents_are_validated_deduplicated_and_encrypted(client, runtime):
    created = upload(client)
    assert created.status_code == 201
    document = created.json()
    assert document["name"] == "Revenue policy.md" and document["media_type"] == "text/markdown"
    assert (
        document["bytes"] == len(POLICY.encode())
        and document["sha256"] == sha256(POLICY.encode()).hexdigest()
    )
    assert upload(client, "renamed.md").json()["id"] == document["id"], "same bytes, same document"
    assert client.get("/v1/documents").json()["total"] == 1
    assert client.get("/v1/documents/" + document["id"]).json() == document
    with psycopg.connect(runtime.settings.dsn) as db:
        (content,) = db.execute("SELECT content FROM anchor_documents").fetchone()
    assert b"Net revenue" not in bytes(content)

    assert (
        upload(client, "../../etc/passwd", b"x: a definition of x here").json()["name"] == "passwd"
    )
    assert (
        upload(
            client, "typed", b"<h1>T</h1><p>Body text.</p>", **{"content-type": "text/html"}
        ).json()["media_type"]
        == "text/html"
    )
    for name, data, status, code in (
        ("", b"text", 422, "invalid_request"),
        ("a" * 201 + ".txt", b"text", 422, "invalid_request"),
        ("empty.txt", b"", 422, "invalid_document"),
        ("broken.pdf", b"%PDF-1.4 nonsense", 422, "invalid_document"),
        ("tool.exe", b"MZ\x00\x00binary", 422, "invalid_document"),
    ):
        response = upload(client, name, data)
        assert (response.status_code, response.json()["error"]["code"]) == (status, code), name
    assert client.post("/v1/documents", content=b"x").status_code == 422, "name is required"

    small = type(runtime.settings)(
        **{**runtime.settings.__dict__, "max_document_bytes": 1024, "max_documents": 4}
    )
    runtime.settings = small
    assert upload(client, "big.txt", b"x" * 2000).json()["error"]["code"] == "document_too_large"
    assert upload(client, "fourth.txt", b"A fourth document.").status_code == 201
    assert upload(client, "fifth.txt", b"One too many.").json()["error"]["code"] == "document_limit"
    assert client.delete("/v1/documents/" + document["id"]).status_code == 204
    assert client.delete("/v1/documents/" + document["id"]).status_code == 404
    assert client.get("/v1/documents/not-a-uuid").status_code == 404


def test_documents_alone_build_an_ontology(client, runtime, scripted):
    first = upload(client).json()
    second = upload(client, "notes.txt", b"Voucher: A prepaid credit a customer can spend.").json()
    assert (
        client.post("/v1/builds", json={"document_ids": []}).json()["error"]["code"]
        == "nothing_to_build"
    )
    missing = client.post("/v1/builds", json={"document_ids": [first["id"], secrets.token_hex(16)]})
    assert missing.status_code == 404
    done = build_and_run(client, runtime, document_ids=[first["id"]])
    assert (done["status"], done["source_id"], done["document_ids"]) == (
        "ready",
        None,
        [first["id"]],
    )
    ontology = client.get("/v1/ontology").json()
    assert [s["name"] for s in ontology["sources"]] == ["Revenue policy.md"] and second["id"]
    assert ontology["catalog"]["tables"] == []
    assert client.get("/v1/ontology/metrics").json()["items"][0]["formula"]
    answer = client.post("/v1/ask", json={"question": "What is net revenue?"}).json()
    assert answer["sql"] is None and "completed orders" in answer["answer"]


def test_model_settings_are_stored_encrypted_and_never_returned(client, runtime):
    secret = "sk-ant-" + secrets.token_hex(16)
    body = {
        "chat": {
            "provider": "anthropic",
            "model": "claude-sonnet-5-6",
            "api_key": secret,
            "effort": "low",
        }
    }
    saved = client.put("/v1/settings/models", json=body)
    assert saved.status_code == 200 and secret not in saved.text
    assert saved.json() == {
        "chat": {
            "provider": "anthropic",
            "model": "claude-sonnet-5-6",
            "base_url": None,
            "effort": "low",
            "max_output_tokens": None,
            "api_version": None,
            "api_key_set": True,
        },
        "embedding": None,
        "source": "workspace",
    }
    with psycopg.connect(runtime.settings.dsn) as db:
        (sealed,) = db.execute("SELECT models FROM anchor_tenants").fetchone()
    assert secret.encode() not in bytes(sealed)
    chat = runtime.resolver.models_for(runtime.store).chat
    assert (chat.provider, chat.model, chat.effort) == ("anthropic", "claude-sonnet-5-6", "low")
    assert runtime.resolver.models_for(runtime.store).chat is chat, "clients are reused"

    # Changing the model keeps the stored key; changing the provider does not.
    switched = client.put(
        "/v1/settings/models", json={"chat": {"provider": "anthropic", "model": "claude-opus-5-6"}}
    )
    assert (
        switched.json()["chat"]["model"] == "claude-opus-5-6"
        and switched.json()["chat"]["api_key_set"]
    )
    other = client.put(
        "/v1/settings/models", json={"chat": {"provider": "openai", "model": "gpt-6.2-sol"}}
    )
    assert (other.status_code, other.json()["error"]["code"]) == (422, "invalid_models")
    assert secret not in other.text
    # One OpenAI key serves chat and embeddings.
    both = client.put(
        "/v1/settings/models",
        json={
            "chat": {"provider": "openai", "model": "gpt-6.2-sol", "api_key": secret},
            "embedding": {"model": "text-embedding-3-small"},
        },
    ).json()
    assert both["embedding"] == {
        "provider": "openai",
        "model": "text-embedding-3-small",
        "base_url": None,
        "dimensions": None,
        "api_key_set": True,
    }

    assert client.put("/v1/settings/models", json={}).status_code == 422
    assert (
        client.put(
            "/v1/settings/models",
            json={"chat": {"provider": "openai", "model": "m", "api_key": secret, "unknown": 1}},
        ).status_code
        == 422
    )
    assert client.delete("/v1/settings/models").status_code == 204
    assert client.get("/v1/settings/models").json()["source"] == "none"


def test_custom_endpoints_and_operator_locks(client, runtime, postgres):
    local = {
        "chat": {
            "provider": "openai-compatible",
            "model": "llama3",
            "base_url": "http://localhost:11434/v1",
        }
    }
    assert client.put("/v1/settings/models", json=local).json()["chat"]["api_key_set"] is False

    restricted = type(runtime.settings)(
        **{**runtime.settings.__dict__, "model_endpoints": ("https://llm.internal",)}
    )
    runtime.settings = restricted
    runtime.resolver._settings = restricted
    denied = client.put("/v1/settings/models", json=local)
    assert (denied.status_code, denied.json()["error"]["code"]) == (403, "endpoint_not_allowed")
    allowed = {
        "chat": {
            "provider": "openai-compatible",
            "model": "m",
            "base_url": "https://llm.internal/v1",
        }
    }
    assert client.put("/v1/settings/models", json=allowed).status_code == 200
    first_party = {"chat": {"provider": "anthropic", "model": "claude-sonnet-5-6", "api_key": "k"}}
    assert client.put("/v1/settings/models", json=first_party).status_code == 200

    locked = type(runtime.settings)(**{**runtime.settings.__dict__, "workspace_models": False})
    runtime.settings = locked
    for response in (
        client.put("/v1/settings/models", json=first_party),
        client.delete("/v1/settings/models"),
    ):
        assert (response.status_code, response.json()["error"]["code"]) == (403, "models_locked")
    assert client.get("/v1/settings/models").status_code == 200


class FakeProvider(BaseHTTPRequestHandler):
    """Answers ``GET /v1/models`` the way OpenAI and Anthropic do, for one valid key."""

    def log_message(self, *_):
        pass

    def do_GET(self):
        self.server.requests.append((self.path, dict(self.headers)))
        anthropic = self.headers.get("x-api-key")
        key = anthropic or (self.headers.get("Authorization") or "").removeprefix("Bearer ")
        if key != "sk-valid":
            body, status = (
                {"error": {"type": "authentication_error", "message": "private: " + key}},
                401,
            )
        elif anthropic:
            models = [{"id": "claude-sonnet-5-6", "display_name": "Claude Sonnet 5.6"}]
            body, status = {"data": models, "has_more": False}, 200
        else:
            body, status = {"data": [{"id": "gpt-6.2-sol"}, {"id": "gpt-6-luna"}]}, 200
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


@pytest.fixture
def provider():
    with ThreadingHTTPServer(("127.0.0.1", 0), FakeProvider) as server:
        server.requests = []
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield server
        finally:
            server.shutdown()


def test_a_key_is_checked_and_its_models_listed_before_anything_is_saved(client, runtime, provider):
    origin = f"http://127.0.0.1:{provider.server_port}"

    def probe(**body):
        return client.post("/v1/settings/models/available", json=body)

    listed = probe(provider="openai-compatible", api_key="sk-valid", base_url=origin + "/v1")
    assert listed.status_code == 200, listed.text
    assert listed.json() == {
        "provider": "openai-compatible",
        "models": [{"id": "gpt-6-luna", "name": None}, {"id": "gpt-6.2-sol", "name": None}],
    }
    claude = probe(provider="anthropic", api_key="sk-valid", base_url=origin).json()
    assert claude["models"] == [{"id": "claude-sonnet-5-6", "name": "Claude Sonnet 5.6"}]
    path, headers = provider.requests[-1]
    assert path.startswith("/v1/models") and headers["x-api-key"] == "sk-valid"
    assert "anthropic-version" in headers and "Authorization" not in headers

    rejected = probe(provider="openai-compatible", api_key="sk-wrong", base_url=origin + "/v1")
    assert (rejected.status_code, rejected.json()["error"]["code"]) == (502, "model_authentication")
    assert "sk-wrong" not in rejected.text and "private" not in rejected.text
    assert probe(provider="openai", base_url=None).status_code == 422, "first-party needs a key"
    assert probe(provider="openai", api_key="k", extra=1).status_code == 422
    # Probing stores nothing.
    assert client.get("/v1/settings/models").json()["source"] == "none"

    # A stored key is reused for the same provider and endpoint, and only for those.
    chat = {
        "provider": "openai-compatible",
        "model": "gpt-6.2-sol",
        "api_key": "sk-valid",
        "base_url": origin + "/v1",
    }
    assert client.put("/v1/settings/models", json={"chat": chat}).status_code == 200
    assert probe(provider="openai-compatible", base_url=origin + "/v1").status_code == 200
    elsewhere = probe(provider="openai-compatible", base_url=origin + "/other/v1")
    assert elsewhere.status_code != 200
    assert all(
        "sk-valid" not in json.dumps(h) for p, h in provider.requests if p.startswith("/other")
    )

    restricted = type(runtime.settings)(
        **{**runtime.settings.__dict__, "model_endpoints": ("https://llm.internal",)}
    )
    runtime.settings = restricted
    runtime.resolver._settings = restricted
    denied = probe(provider="openai-compatible", api_key="sk-valid", base_url=origin + "/v1")
    assert (denied.status_code, denied.json()["error"]["code"]) == (403, "endpoint_not_allowed")
    locked = type(runtime.settings)(**{**runtime.settings.__dict__, "workspace_models": False})
    runtime.settings = locked
    assert probe(provider="openai", api_key="k").json()["error"]["code"] == "models_locked"


def test_server_defaults_come_from_the_environment(postgres):
    runtime = make_runtime(postgres)
    runtime.resolver = type(runtime.resolver)(
        runtime.settings, {"ANCHOR_LLM_MODEL": "gpt-6.2-sol", "OPENAI_API_KEY": "sk-operator"}
    )
    try:
        with TestClient(create_app(runtime, worker=False)) as client:
            client.headers["Authorization"] = "Bearer " + KEY
            view = client.get("/v1/settings/models").json()
            assert view["source"] == "server" and view["chat"]["model"] == "gpt-6.2-sol"
            assert "sk-operator" not in json.dumps(view)

            class Listing:
                provider, model, supports_documents = "openai", "gpt-6.2-sol", True

                def list_models(self):
                    from anchor_engine.llm import ModelInfo

                    return [ModelInfo(id="gpt-6.2-sol"), ModelInfo(id="gpt-6-luna", name="Luna")]

            from anchor_engine import Models

            runtime.resolver.models_for = lambda store: Models(chat=Listing())
            assert client.get("/v1/settings/models/available").json() == {
                "provider": "openai",
                "models": [
                    {"id": "gpt-6.2-sol", "name": None},
                    {"id": "gpt-6-luna", "name": "Luna"},
                ],
            }
    finally:
        runtime.close()


def test_initialization_from_files_and_environment(tmp_path):
    key = "anchor_local_" + secrets.token_urlsafe(32)
    fernet = Fernet.generate_key().decode()
    env = {
        "DATABASE_PRIVATE_URL": "postgresql://rail:secret@metadata.internal:5432/anchor",
        "ANCHOR_API_KEY": key,
        "ANCHOR_ENCRYPTION_KEY": fernet,
        "ANCHOR_SECRETS_DIR": str(tmp_path / "none"),
    }
    assert application(env).version == VERSION
    with pytest.raises(RuntimeError, match="Fernet"):
        application({**env, "ANCHOR_ENCRYPTION_KEY": "not-a-fernet-key"})
    with pytest.raises(RuntimeError, match="ANCHOR_API_KEY"):
        application({k: v for k, v in env.items() if k != "ANCHOR_API_KEY"})
    with pytest.raises(RuntimeError, match="workspace key"):
        application({**env, "ANCHOR_API_KEY": "short"})
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        application({k: v for k, v in env.items() if k != "DATABASE_PRIVATE_URL"})
    for name, value in (
        ("ANCHOR_SHUTDOWN_SECONDS", "0"),
        ("ANCHOR_MAX_QUERIES", "private-value"),
        ("ANCHOR_USAGE_LOGS", "yes"),
        ("ANCHOR_WORKERS", "33"),
    ):
        with pytest.raises(ValueError, match=name) as error:
            application({**env, name: value})
        assert "private-value" not in str(error.value)
    with pytest.raises(RuntimeError, match="ANCHOR_ADMIN_KEY"):
        application({**env, "ANCHOR_MULTI_TENANT": "true"})
    multi = application({**env, "ANCHOR_MULTI_TENANT": "true", "ANCHOR_ADMIN_KEY": ADMIN})
    assert multi.state.runtime.settings.model_endpoints == (), (
        "tenants cannot choose endpoints by default"
    )
    assert application(env).state.runtime.settings.model_endpoints == ("*",)
    with pytest.raises(Exception, match="ANCHOR_LLM_PROVIDER"):
        application({**env, "ANCHOR_LLM_MODEL": "mystery-model"})

    for name, value in {"api_key": key, "db_password": "fixture", "encryption_key": fernet}.items():
        (tmp_path / name).write_text(value)
    files = {
        "ANCHOR_SECRETS_DIR": str(tmp_path),
        "POSTGRES_HOST": "localhost",
        "POSTGRES_DB": "fixture",
        "POSTGRES_USER": "fixture",
    }
    settings = application(files).state.runtime.settings
    assert settings.api_key == key and "password=fixture" in settings.dsn and settings.workers == 1
    with pytest.raises(RuntimeError, match="absolute"):
        application({**files, "ANCHOR_SECRETS_DIR": "relative"})
