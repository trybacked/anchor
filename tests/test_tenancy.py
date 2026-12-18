"""Many tenants share one control database, one API pool and one worker."""

import secrets
from uuid import UUID, uuid4

import psycopg
import pytest
from cryptography.fernet import Fernet, InvalidToken
from fastapi.testclient import TestClient

from apps.api import source
from apps.api.engine import Engine
from apps.api.main import create_app
from apps.api.store import DEFAULT_TENANT, Store, StoreError
from apps.api.tenancy import MultiTenant

ADMIN = "admin_" + secrets.token_hex(32)
ROLE = "anchor_app"
LEGACY = """
CREATE TABLE anchor_sources (id uuid PRIMARY KEY, host text NOT NULL, port integer NOT NULL,
    database text NOT NULL, credential bytea NOT NULL);
CREATE TABLE anchor_jobs (id uuid PRIMARY KEY,
    source_id uuid NOT NULL REFERENCES anchor_sources ON DELETE CASCADE,
    idempotency_key text UNIQUE, status text NOT NULL, error text, digest text);
CREATE UNIQUE INDEX anchor_one_active ON anchor_jobs ((true))
    WHERE status IN ('queued', 'ingesting', 'compiling', 'validating');
CREATE TABLE anchor_snapshots (job_id uuid PRIMARY KEY REFERENCES anchor_jobs ON DELETE CASCADE,
    native bytea NOT NULL);
CREATE TABLE anchor_workspace (singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    published uuid REFERENCES anchor_snapshots ON DELETE SET NULL);
INSERT INTO anchor_workspace DEFAULT VALUES;
CREATE TABLE anchor_engine_databases (job_id uuid PRIMARY KEY);
"""


def server(tmp_path_factory, name):
    pgserver = pytest.importorskip("pgserver")
    return pgserver.get_server(tmp_path_factory.mktemp(name))


@pytest.fixture(scope="module")
def dsn(tmp_path_factory):
    instance = server(tmp_path_factory, "tenants")
    try:
        yield instance.get_uri()
    finally:
        instance.cleanup()


@pytest.fixture
def store(dsn):
    store = Store(dsn, Fernet.generate_key(), role=ROLE)
    store.migrate()
    with psycopg.connect(dsn) as db:
        db.execute(
            "TRUNCATE anchor_sources CASCADE; DELETE FROM anchor_tenants WHERE key_digest IS NOT NULL"
        )
    return store


@pytest.fixture
def api(store, dsn, monkeypatch):
    monkeypatch.setattr(
        source,
        "validate",
        lambda url, allowed=None: {
            "host": "demo",
            "port": 5432,
            "database": "shop",
            "engine_url": url,
            "allowed": allowed,
        },
    )
    engine = Engine(store.system(), dsn)
    app = create_app(
        store, "", engine, worker=False, tenancy=MultiTenant(store), admin_key=ADMIN
    )
    with TestClient(app) as client:
        yield client, store, engine


def tenant(client, name="acme", allowed=("demo:5432",)):
    response = client.post(
        "/v1/admin/tenants",
        json={"name": name, "allowed_sources": list(allowed)},
        headers={"Authorization": "Bearer " + ADMIN},
    )
    assert response.status_code == 201
    body = response.json()
    return body["id"], {"Authorization": "Bearer " + body["api_key"]}


def test_tenants_only_see_their_own_rows(api):
    client, _, _ = api
    _, a = tenant(client, "a")
    _, b = tenant(client, "b")
    mine = client.post(
        "/v1/sources", json={"url": "postgresql://u:p@demo/shop"}, headers=a
    ).json()
    assert (
        client.post(
            "/v1/sources", json={"url": "postgresql://u:p@demo/shop"}, headers=b
        ).status_code
        == 201
    )
    assert [s["id"] for s in client.get("/v1/sources", headers=a).json()["items"]] == [
        mine["id"]
    ]
    assert client.get("/v1/sources/" + mine["id"], headers=b).status_code == 404
    assert client.delete("/v1/sources/" + mine["id"], headers=b).status_code == 404
    assert client.get("/v1/readiness", headers=b).json() == {
        "ready": False,
        "build_id": None,
    }


def test_each_tenant_builds_publishes_and_reads_its_own_ontology(api, monkeypatch):
    client, store, _ = api
    keys = {name: tenant(client, name)[1] for name in ("a", "b")}
    sources = {
        name: client.post(
            "/v1/sources", json={"url": "postgresql://u:p@demo/shop"}, headers=h
        ).json()["id"]
        for name, h in keys.items()
    }
    monkeypatch.setenv("ANCHOR_MODELS_ENABLED", "true")
    monkeypatch.setenv("DEFAULT_MODELS_API_KEY", secrets.token_hex())
    jobs = {
        name: client.post(
            "/v1/builds", json={"source_id": sources[name]}, headers=h
        ).json()["id"]
        for name, h in keys.items()
    }
    # Both tenants may have a build active at once; the worker serves them oldest first.
    system = store.system()
    first, second = system.claim(), system.claim()
    assert [first["id"], second["id"]] == [jobs["a"], jobs["b"]]
    assert system.claim() is None
    assert client.get("/v1/builds/" + jobs["a"], headers=keys["b"]).status_code == 404
    for job in (first, second):
        system.advance(job["id"], "compiling")
        system.advance(job["id"], "validating")
    system.publish(first["id"], b"semantic_layer: {}\n")
    assert (
        client.get("/v1/readiness", headers=keys["a"]).json()["build_id"] == jobs["a"]
    )
    assert client.get("/v1/readiness", headers=keys["b"]).json()["ready"] is False
    assert client.post("/v1/export", headers=keys["b"]).status_code == 404
    assert (
        client.post("/v1/export", headers=keys["a"]).content == b"semantic_layer: {}\n"
    )
    assert (
        client.post(
            "/v1/builds", json={"source_id": sources["b"]}, headers=keys["b"]
        ).status_code
        == 409
    )


def test_plan_limit_allows_several_sources_each_with_its_own_ontology(api):
    client, store, _ = api
    id, headers = tenant(client, "plan")
    url = {"url": "postgresql://u:p@demo/shop"}
    assert client.post("/v1/sources", json=url, headers=headers).status_code == 201
    refused = client.post("/v1/sources", json=url, headers=headers)
    assert (refused.status_code, refused.json()["error"]["code"]) == (
        409,
        "source_limit",
    )
    assert (
        client.put(
            f"/v1/admin/tenants/{id}/max-sources",
            json={"max_sources": 2},
            headers={"Authorization": "Bearer " + ADMIN},
        ).status_code
        == 204
    )
    assert client.post("/v1/sources", json=url, headers=headers).status_code == 201
    assert client.post("/v1/sources", json=url, headers=headers).status_code == 409

    system, ids = (
        store.system(),
        [s["id"] for s in client.get("/v1/sources", headers=headers).json()["items"]],
    )
    for source_id, text in zip(
        ids, (b"semantic_layer: {}\n", b"data_layer: {}\n"), strict=True
    ):
        job = system.scoped(UUID(id)).enqueue(source_id)
        system.claim()
        system.advance(job["id"], "compiling")
        system.advance(job["id"], "validating")
        system.publish(job["id"], text)

    assert client.get("/v1/readiness", headers=headers).json()["ready"] is True
    ambiguous = client.post("/v1/export", headers=headers)
    assert (ambiguous.status_code, ambiguous.json()["error"]["code"]) == (
        409,
        "source_required",
    )
    for source_id, text in zip(
        ids, (b"semantic_layer: {}\n", b"data_layer: {}\n"), strict=True
    ):
        assert (
            client.post(
                "/v1/export", json={"source_id": source_id}, headers=headers
            ).content
            == text
        )
    assert (
        client.get("/v1/readiness?source_id=" + str(uuid4()), headers=headers).json()[
            "ready"
        ]
        is False
    )


def test_credentials_use_a_key_per_tenant(api, dsn):
    client, store, _ = api
    ids = {}
    for name in ("a", "b"):
        ids[name], headers = tenant(client, name)
        client.post(
            "/v1/sources",
            json={"url": f"postgresql://u:{name}@demo/shop"},
            headers=headers,
        )
    with psycopg.connect(dsn) as db:
        rows = db.execute(
            "SELECT tenant_id::text, credential FROM anchor_sources ORDER BY credential"
        ).fetchall()
    assert len(rows) == 2
    system = store.system()
    for tenant_id, token in rows:
        cipher = system._cipher(UUID(tenant_id))
        assert cipher.decrypt(bytes(token)).startswith(b"postgresql://u:")
        other = next(system._cipher(UUID(i)) for i in ids.values() if i != tenant_id)
        with pytest.raises(InvalidToken):
            other.decrypt(bytes(token))


def test_allowlist_is_per_tenant(api, monkeypatch):
    client, _, _ = api
    seen = []
    monkeypatch.setattr(
        source,
        "validate",
        lambda url, allowed=None: (
            seen.append(allowed)
            or {
                "host": "demo",
                "port": 5432,
                "database": "shop",
                "engine_url": url,
            }
        ),
    )
    _, open_ = tenant(client, "open", ["demo:5432"])
    _, closed = tenant(client, "closed", [])
    client.post(
        "/v1/sources", json={"url": "postgresql://u:p@demo/shop"}, headers=open_
    )
    client.post(
        "/v1/sources", json={"url": "postgresql://u:p@demo/shop"}, headers=closed
    )
    assert seen == [["demo:5432"], []]


def test_empty_tenant_allowlist_denies_every_source(monkeypatch):
    monkeypatch.delenv("ANCHOR_ALLOWED_SOURCES", raising=False)
    with pytest.raises(source.SourceError, match="not allowed"):
        source.validate("postgresql://u:p@demo:5432/shop", [])


def test_row_level_security_blocks_queries_without_a_filter(api, dsn):
    client, store, _ = api
    a_id, a = tenant(client, "a")
    _, b = tenant(client, "b")
    client.post("/v1/sources", json={"url": "postgresql://u:p@demo/shop"}, headers=a)
    client.post("/v1/sources", json={"url": "postgresql://u:p@demo/shop"}, headers=b)
    with store.scoped(UUID(a_id))._transaction() as db:
        assert (
            db.execute("SELECT count(*) AS n FROM anchor_sources").fetchone()["n"] == 1
        )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("SELECT 1 FROM anchor_tenants")
    with psycopg.connect(dsn) as db:
        db.execute(f"SET LOCAL ROLE {ROLE}")
        assert db.execute("SELECT count(*) FROM anchor_sources").fetchone()[0] == 0


def test_key_rotation_and_tenant_deletion(api, dsn, monkeypatch):
    client, _, _ = api
    monkeypatch.setenv("ANCHOR_MODELS_ENABLED", "true")
    monkeypatch.setenv("DEFAULT_MODELS_API_KEY", secrets.token_hex())
    admin = {"Authorization": "Bearer " + ADMIN}
    tenant_id, old = tenant(client, "a")
    new = client.post(f"/v1/admin/tenants/{tenant_id}/key", headers=admin).json()[
        "api_key"
    ]
    assert client.get("/v1/sources", headers=old).status_code == 401
    headers = {"Authorization": "Bearer " + new}
    sid = client.post(
        "/v1/sources", json={"url": "postgresql://u:p@demo/shop"}, headers=headers
    ).json()["id"]
    assert (
        client.post("/v1/builds", json={"source_id": sid}, headers=headers).status_code
        == 202
    )
    assert (
        client.delete("/v1/admin/tenants/" + tenant_id, headers=admin).status_code
        == 409
    )
    with psycopg.connect(dsn) as db:
        db.execute(
            "UPDATE anchor_jobs SET status='cancelled' WHERE tenant_id=%s", (tenant_id,)
        )
    assert (
        client.delete("/v1/admin/tenants/" + tenant_id, headers=admin).status_code
        == 204
    )
    assert client.get("/v1/sources", headers=headers).status_code == 401
    with psycopg.connect(dsn) as db:
        assert (
            db.execute(
                "SELECT count(*) FROM anchor_sources WHERE tenant_id=%s", (tenant_id,)
            ).fetchone()[0]
            == 0
        )


def test_naming_a_tenant_makes_creation_repeatable(api):
    client, _, _ = api
    admin = {"Authorization": "Bearer " + ADMIN}
    tenant_id = str(UUID(int=7))
    body = {"id": tenant_id, "name": "project", "allowed_sources": ["demo:5432"]}
    first = client.post("/v1/admin/tenants", json=body, headers=admin).json()
    headers = {"Authorization": "Bearer " + first["api_key"]}
    sid = client.post(
        "/v1/sources", json={"url": "postgresql://u:p@demo/shop"}, headers=headers
    ).json()["id"]
    second = client.post("/v1/admin/tenants", json=body, headers=admin).json()
    assert second["id"] == tenant_id and second["api_key"] != first["api_key"]
    assert client.get("/v1/sources", headers=headers).status_code == 401
    renewed = {"Authorization": "Bearer " + second["api_key"]}
    # Data and its encryption key survive the repeat.
    assert [
        s["id"] for s in client.get("/v1/sources", headers=renewed).json()["items"]
    ] == [sid]
    reserved = {**body, "id": str(DEFAULT_TENANT)}
    assert (
        client.post("/v1/admin/tenants", json=reserved, headers=admin).status_code
        == 409
    )


def test_admin_surface_is_private(api):
    client, _, _ = api
    assert not any(
        "admin" in path for path in client.get("/openapi.json").json()["paths"]
    )
    for headers in (
        {},
        {"Authorization": "Bearer wrong"},
        {"Authorization": "Bearer " + "x" * 40},
    ):
        assert (
            client.post(
                "/v1/admin/tenants", json={"name": "x"}, headers=headers
            ).status_code
            == 401
        )
    _, tenant_key = tenant(client)
    assert (
        client.post(
            "/v1/admin/tenants", json={"name": "x"}, headers=tenant_key
        ).status_code
        == 401
    )
    assert (
        client.get(
            "/v1/sources", headers={"Authorization": "Bearer " + ADMIN}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/v1/admin/tenants",
            json={"name": "x", "allowed_sources": ["not an endpoint"]},
            headers={"Authorization": "Bearer " + ADMIN},
        ).status_code
        == 422
    )


def test_legacy_single_workspace_database_upgrades_in_place(tmp_path_factory):
    instance = server(tmp_path_factory, "legacy")
    try:
        dsn = instance.get_uri()
        with psycopg.connect(dsn) as db:
            db.execute(LEGACY)
            db.execute(
                "INSERT INTO anchor_sources VALUES (gen_random_uuid(), 'demo', 5432, 'shop', 'x')"
            )
        key = Fernet.generate_key()
        store = Store(dsn, key)
        store.migrate()
        store.migrate()
        assert [s["host"] for s in store.sources()] == ["demo"]
        assert store.current() is None
        with psycopg.connect(dsn) as db:
            tenants = db.execute("SELECT id FROM anchor_tenants").fetchall()
            assert tenants == [(DEFAULT_TENANT,)]
            assert db.execute("SELECT tenant_id FROM anchor_workspace").fetchall() == [
                (DEFAULT_TENANT,)
            ]
        source_id = store.sources()[0]["id"]
        assert store.enqueue(source_id, "same")["status"] == "queued"
        with pytest.raises(StoreError):
            store.enqueue(source_id)
        other = store.system().create_tenant("other", [])
        assert store.scoped(UUID(other["id"])).sources() == []
    finally:
        instance.cleanup()


def test_model_settings_are_per_tenant(api, dsn, monkeypatch):
    client, _, engine = api
    monkeypatch.setattr(engine, "dsn", "host=h port=5 user=u password=p dbname=d")
    monkeypatch.setattr(
        "apps.api.engine.validate",
        lambda url, allowed=None: {"engine_url": url},
    )
    monkeypatch.setenv("ANCHOR_MODELS_ENABLED", "true")
    monkeypatch.setenv("DEFAULT_MODELS_API_KEY", "operator-secret")
    admin = {"Authorization": "Bearer " + ADMIN}
    own = {
        "ANCHOR_MODELS_ENABLED": "true",
        **{
            f"{role}_{field}": f"{role}-{field}"
            for role in ("REASONING", "NON_REASONING", "EMBED", "RERANK")
            for field in ("API_KEY", "ENDPOINT", "MODEL")
        },
    }
    created = client.post(
        "/v1/admin/tenants",
        json={"name": "own", "allowed_sources": ["demo:5432"], "models": own},
        headers=admin,
    ).json()
    _, plain = tenant(client, "plain")
    sources = {}
    for name, headers in (
        ("own", {"Authorization": "Bearer " + created["api_key"]}),
        ("plain", plain),
    ):
        sources[name] = client.post(
            "/v1/sources", json={"url": "postgresql://u:p@demo/shop"}, headers=headers
        ).json()["id"]

    env = engine._environment({"id": str(uuid4()), "source_id": sources["own"]})
    assert env["EMBED_MODEL"] == "EMBED-MODEL"
    assert "DEFAULT_MODELS_API_KEY" not in env
    # A tenant without settings of its own keeps using the deployment's.
    assert engine._environment({"id": str(uuid4()), "source_id": sources["plain"]})[
        "DEFAULT_MODELS_API_KEY"
    ] == ("operator-secret")

    with psycopg.connect(dsn) as db:
        sealed = db.execute(
            "SELECT models FROM anchor_tenants WHERE id = %s", (created["id"],)
        ).fetchone()[0]
    assert b"REASONING-API_KEY" not in bytes(sealed)

    off = {"ANCHOR_MODELS_ENABLED": "false"}
    assert (
        client.put(
            f"/v1/admin/tenants/{created['id']}/models", json=off, headers=admin
        ).status_code
        == 204
    )
    with pytest.raises(StoreError) as error:
        engine._environment({"id": str(uuid4()), "source_id": sources["own"]})
    assert error.value.code == "models_disabled"
    assert (
        client.put(
            f"/v1/admin/tenants/{created['id']}/models",
            json={"PATH": "/tmp"},
            headers=admin,
        ).status_code
        == 422
    )
