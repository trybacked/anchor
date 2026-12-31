"""Multi-tenant mode: every tenant sees only its own workspace."""

from uuid import UUID

import psycopg
import pytest
from cryptography.fernet import InvalidToken
from fastapi.testclient import TestClient

from anchor_server import source_admission
from anchor_server.app import create_app
from anchor_server.store import DEFAULT_TENANT
from support.server import ADMIN, ROLE, make_runtime

SOURCE = {"url": "postgresql://u:p@demo/shop"}
ADMIN_HEADERS = {"Authorization": "Bearer " + ADMIN}


@pytest.fixture
def runtime(postgres):
    runtime = make_runtime(
        postgres,
        api_key=None,
        multi_tenant=True,
        admin_key=ADMIN,
        app_role=ROLE,
        model_endpoints=(),
    )
    try:
        yield runtime
    finally:
        runtime.close()


@pytest.fixture
def client(runtime, admitted):
    with TestClient(create_app(runtime, worker=False)) as client:
        yield client


def tenant(client, name="acme", allowed=("demo:5432",), **extra):
    response = client.post(
        "/v1/admin/tenants",
        json={"name": name, "allowed_sources": list(allowed), **extra},
        headers=ADMIN_HEADERS,
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return body["id"], {"Authorization": "Bearer " + body["api_key"]}


def test_tenants_only_see_their_own_rows(client):
    _, a = tenant(client, "a")
    _, b = tenant(client, "b")
    mine = client.post("/v1/sources", json=SOURCE, headers=a).json()
    assert client.post("/v1/sources", json=SOURCE, headers=b).status_code == 201
    assert [s["id"] for s in client.get("/v1/sources", headers=a).json()["items"]] == [mine["id"]]
    assert client.get("/v1/sources/" + mine["id"], headers=b).status_code == 404
    assert client.delete("/v1/sources/" + mine["id"], headers=b).status_code == 404

    document = client.post(
        "/v1/documents",
        params={"name": "a.txt"},
        content=b"Voucher: prepaid credit for one customer.",
        headers=a,
    ).json()
    assert client.get("/v1/documents", headers=b).json()["total"] == 0
    assert client.get("/v1/documents/" + document["id"], headers=b).status_code == 404
    assert client.delete("/v1/documents/" + document["id"], headers=b).status_code == 404
    # The same bytes uploaded by another tenant are a different document.
    twin = client.post(
        "/v1/documents",
        params={"name": "a.txt"},
        content=b"Voucher: prepaid credit for one customer.",
        headers=b,
    ).json()
    assert twin["id"] != document["id"]
    assert (
        client.post("/v1/builds", json={"document_ids": [document["id"]]}, headers=b).status_code
        == 404
    )
    assert client.get("/v1/readiness", headers=b).json() == {"ready": False, "build_id": None}


def test_each_tenant_builds_publishes_and_reads_its_own_ontology(client, runtime):
    keys = {name: tenant(client, name)[1] for name in ("a", "b")}
    sources = {
        name: client.post("/v1/sources", json=SOURCE, headers=h).json()["id"]
        for name, h in keys.items()
    }
    jobs = {
        name: client.post("/v1/builds", json={"source_id": sources[name]}, headers=h).json()["id"]
        for name, h in keys.items()
    }
    # Both tenants may have a build active at once; workers serve them oldest first.
    system = runtime.system
    first, second = system.jobs.claim("w1", 60), system.jobs.claim("w2", 60)
    assert [first["id"], second["id"]] == [jobs["a"], jobs["b"]]
    assert system.jobs.claim("w3", 60) is None
    assert client.get("/v1/builds/" + jobs["a"], headers=keys["b"]).status_code == 404
    assert client.get("/v1/builds", headers=keys["b"]).json()["total"] == 1
    for job in (first, second):
        system.jobs.advance(job["id"], "compiling")
        system.jobs.advance(job["id"], "validating")
    system.jobs.publish(first["id"], b"legacy: document\n")
    assert client.get("/v1/readiness", headers=keys["a"]).json()["build_id"] == jobs["a"]
    assert client.get("/v1/readiness", headers=keys["b"]).json()["ready"] is False
    assert client.post("/v1/export", headers=keys["b"]).status_code == 404
    assert client.post("/v1/export", headers=keys["a"]).content == b"legacy: document\n"
    # A snapshot written by an earlier engine can be exported but must be rebuilt to be read.
    stale = client.get("/v1/ontology", headers=keys["a"])
    assert (stale.status_code, stale.json()["error"]["code"]) == (409, "rebuild_required")
    assert (
        client.post("/v1/builds", json={"source_id": sources["b"]}, headers=keys["b"]).status_code
        == 409
    )


def test_secrets_use_a_key_per_tenant(client, runtime):
    ids = {}
    for name in ("a", "b"):
        ids[name], headers = tenant(client, name)
        client.post(
            "/v1/sources", json={"url": f"postgresql://u:{name}@demo/shop"}, headers=headers
        )
        client.post(
            "/v1/documents",
            params={"name": "n.txt"},
            content=f"Voucher: credit for tenant {name}.".encode(),
            headers=headers,
        )
    with psycopg.connect(runtime.settings.dsn) as db:
        rows = db.execute(
            "SELECT tenant_id::text, credential FROM anchor_sources "
            "UNION ALL SELECT tenant_id::text, content FROM anchor_documents"
        ).fetchall()
    assert len(rows) == 4
    database = runtime.system.database
    for tenant_id, token in rows:
        assert database.cipher(UUID(tenant_id)).decrypt(bytes(token))
        other = next(database.cipher(UUID(i)) for i in ids.values() if i != tenant_id)
        with pytest.raises(InvalidToken):
            other.decrypt(bytes(token))


def test_allowlist_is_per_tenant(client, admitted, monkeypatch):
    _, open_ = tenant(client, "open", ["demo:5432"])
    _, closed = tenant(client, "closed", [])
    client.post("/v1/sources", json=SOURCE, headers=open_)
    client.post("/v1/sources", json=SOURCE, headers=closed)
    assert admitted == [["demo:5432"], []]
    monkeypatch.undo()
    monkeypatch.delenv("ANCHOR_ALLOWED_SOURCES", raising=False)
    with pytest.raises(source_admission.SourceError, match="not allowed"):
        source_admission.validate("postgresql://u:p@demo:5432/shop", [])


def test_row_level_security_blocks_queries_without_a_filter(client, runtime):
    a_id, a = tenant(client, "a")
    _, b = tenant(client, "b")
    for headers in (a, b):
        client.post("/v1/sources", json=SOURCE, headers=headers)
        client.post(
            "/v1/documents",
            params={"name": "n.txt"},
            content=b"Voucher: prepaid credit.",
            headers=headers,
        )
    scoped = runtime.store.scoped(UUID(a_id)).database
    with scoped._pool.get().connection() as db:
        db.execute("SELECT set_config('app.tenant_id', %s, true)", (a_id,))
        db.execute(f"SET LOCAL ROLE {ROLE}")
        for table in ("anchor_sources", "anchor_documents"):
            assert db.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"] == 1
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("SELECT 1 FROM anchor_tenants")
        db.rollback()
    with psycopg.connect(runtime.settings.dsn) as db:
        db.execute(f"SET LOCAL ROLE {ROLE}")
        assert db.execute("SELECT count(*) FROM anchor_sources").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM anchor_documents").fetchone()[0] == 0


def test_key_rotation_and_tenant_deletion(client, runtime):
    tenant_id, old = tenant(client, "a")
    new = client.post(f"/v1/admin/tenants/{tenant_id}/key", headers=ADMIN_HEADERS).json()["api_key"]
    assert client.get("/v1/sources", headers=old).status_code == 401
    headers = {"Authorization": "Bearer " + new}
    source = client.post("/v1/sources", json=SOURCE, headers=headers).json()["id"]
    assert client.post("/v1/builds", json={"source_id": source}, headers=headers).status_code == 202
    assert client.delete("/v1/admin/tenants/" + tenant_id, headers=ADMIN_HEADERS).status_code == 409
    with psycopg.connect(runtime.settings.dsn) as db:
        db.execute("UPDATE anchor_jobs SET status = 'cancelled' WHERE tenant_id = %s", (tenant_id,))
    assert client.delete("/v1/admin/tenants/" + tenant_id, headers=ADMIN_HEADERS).status_code == 204
    assert client.get("/v1/sources", headers=headers).status_code == 401
    with psycopg.connect(runtime.settings.dsn) as db:
        assert (
            db.execute(
                "SELECT count(*) FROM anchor_sources WHERE tenant_id = %s", (tenant_id,)
            ).fetchone()[0]
            == 0
        )
    assert client.delete("/v1/admin/tenants/" + tenant_id, headers=ADMIN_HEADERS).status_code == 404


def test_naming_a_tenant_makes_creation_repeatable(client):
    tenant_id = str(UUID(int=7))
    body = {"id": tenant_id, "name": "project", "allowed_sources": ["demo:5432"]}
    first = client.post("/v1/admin/tenants", json=body, headers=ADMIN_HEADERS).json()
    headers = {"Authorization": "Bearer " + first["api_key"]}
    source = client.post("/v1/sources", json=SOURCE, headers=headers).json()["id"]
    second = client.post("/v1/admin/tenants", json=body, headers=ADMIN_HEADERS).json()
    assert second["id"] == tenant_id and second["api_key"] != first["api_key"]
    assert client.get("/v1/sources", headers=headers).status_code == 401
    renewed = {"Authorization": "Bearer " + second["api_key"]}
    # Data and its encryption key survive the repeat.
    assert [s["id"] for s in client.get("/v1/sources", headers=renewed).json()["items"]] == [source]
    reserved = {**body, "id": str(DEFAULT_TENANT)}
    assert client.post("/v1/admin/tenants", json=reserved, headers=ADMIN_HEADERS).status_code == 409


def test_admin_surface_is_private(client):
    assert not any("admin" in path for path in client.get("/openapi.json").json()["paths"])
    for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer " + "x" * 40}):
        assert (
            client.post("/v1/admin/tenants", json={"name": "x"}, headers=headers).status_code == 401
        )
    _, tenant_key = tenant(client)
    assert (
        client.post("/v1/admin/tenants", json={"name": "x"}, headers=tenant_key).status_code == 401
    )
    assert client.get("/v1/sources", headers=ADMIN_HEADERS).status_code == 401
    invalid = {"name": "x", "allowed_sources": ["not an endpoint"]}
    assert client.post("/v1/admin/tenants", json=invalid, headers=ADMIN_HEADERS).status_code == 422
    with pytest.raises(RuntimeError, match="at least 32"):
        from anchor_server.routes.admin import admin_router

        admin_router(client.app.state.runtime, "short")


def test_model_settings_are_per_tenant(client, runtime):
    runtime.resolver = type(runtime.resolver)(
        runtime.settings, {"ANCHOR_LLM_MODEL": "gpt-6.2-sol", "OPENAI_API_KEY": "operator-secret"}
    )
    own_models = {
        "chat": {"provider": "anthropic", "model": "claude-sonnet-5-6", "api_key": "tenant-secret"}
    }
    own_id, own = tenant(client, "own", models=own_models)
    plain_id, plain = tenant(client, "plain")

    assert client.get("/v1/settings/models", headers=own).json()["source"] == "workspace"
    # A tenant without settings of its own keeps using the deployment's.
    inherited = client.get("/v1/settings/models", headers=plain).json()
    assert (inherited["source"], inherited["chat"]["model"]) == ("server", "gpt-6.2-sol")
    store = runtime.system
    assert runtime.resolver.models_for(store.scoped(UUID(own_id))).chat.provider == "anthropic"
    assert runtime.resolver.models_for(store.scoped(UUID(plain_id))).chat.provider == "openai"
    with psycopg.connect(runtime.settings.dsn) as db:
        (sealed,) = db.execute(
            "SELECT models FROM anchor_tenants WHERE id = %s", (own_id,)
        ).fetchone()
    assert b"tenant-secret" not in bytes(sealed)

    # A tenant brings its own key for a first-party provider, but cannot make the
    # server call an address of its choosing unless the operator allowed it.
    byok = {"chat": {"provider": "openai", "model": "gpt-6-luna", "api_key": "plain-secret"}}
    assert (
        client.put("/v1/settings/models", json=byok, headers=plain).json()["source"] == "workspace"
    )
    custom = {
        "chat": {
            "provider": "openai-compatible",
            "model": "m",
            "base_url": "http://169.254.169.254/v1",
        }
    }
    denied = client.put("/v1/settings/models", json=custom, headers=plain)
    assert (denied.status_code, denied.json()["error"]["code"]) == (403, "endpoint_not_allowed")
    assert (
        client.put(
            f"/v1/admin/tenants/{plain_id}/models", json=custom, headers=ADMIN_HEADERS
        ).status_code
        == 204
    )
    assert (
        client.get("/v1/settings/models", headers=plain).json()["chat"]["base_url"]
        == "http://169.254.169.254/v1"
    )

    # The operator can switch a tenant's models off, and back to the defaults.
    assert (
        client.put(f"/v1/admin/tenants/{own_id}/models", json={}, headers=ADMIN_HEADERS).status_code
        == 204
    )
    assert client.get("/v1/settings/models", headers=own).json() == {
        "chat": None,
        "embedding": None,
        "source": "none",
    }
    assert runtime.resolver.models_for(store.scoped(UUID(own_id))).chat is None, (
        "never the operator's key"
    )
    assert (
        client.delete(f"/v1/admin/tenants/{own_id}/models", headers=ADMIN_HEADERS).status_code
        == 204
    )
    assert client.get("/v1/settings/models", headers=own).json()["source"] == "server"
    bad = {"chat": {"provider": "anthropic", "model": "m"}, "PATH": "/tmp"}
    assert (
        client.put(
            f"/v1/admin/tenants/{own_id}/models", json=bad, headers=ADMIN_HEADERS
        ).status_code
        == 422
    )

    # Settings written by an earlier release are reported, not silently ignored.
    legacy = runtime.system.database.seal(UUID(own_id), b'{"ANCHOR_MODELS_ENABLED": "true"}')
    with psycopg.connect(runtime.settings.dsn) as db:
        db.execute("UPDATE anchor_tenants SET models = %s WHERE id = %s", (legacy, own_id))
    stale = client.get("/v1/settings/models", headers=own)
    assert (stale.status_code, stale.json()["error"]["code"]) == (409, "models_outdated")
