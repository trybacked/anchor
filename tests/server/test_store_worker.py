"""Durable state and the worker: admission, leases, publication and recovery."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from uuid import UUID

import psycopg
import pytest
from cryptography.fernet import Fernet

from anchor_engine import CancelledError, Models
from anchor_engine.errors import ModelAuthenticationError
from anchor_engine.testing import ScriptedChat
from anchor_server.errors import ApiError
from anchor_server.store import DEFAULT_TENANT, Store
from anchor_server.store.schema import available
from anchor_server.worker import Worker
from support.store import store_responder

METADATA = {
    "host": "demo",
    "port": 5432,
    "database": "reporting",
    "engine_url": "postgresql://reader:private@demo:5432/reporting",
}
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


@pytest.fixture
def store(runtime) -> Store:
    return runtime.store


def validating(store: Store, source_id: str | None) -> str:
    """Drive a new build to the last state before publication."""
    job_id = store.jobs.enqueue(source_id, None, {})["id"]
    assert store.system().jobs.claim("worker", 60)["id"] == job_id
    store.jobs.advance(job_id, "compiling")
    store.jobs.advance(job_id, "validating")
    return job_id


def test_credentials_are_encrypted_and_ids_are_opaque(store, runtime):
    source = store.sources.add(METADATA)
    assert str(UUID(source["id"])) == source["id"]
    assert source == {
        "id": source["id"],
        "host": "demo",
        "port": 5432,
        "database": "reporting",
        "status": "connected",
    }
    assert store.sources.list() == [store.sources.get(source["id"])] == [source]
    assert store.sources.credential(source["id"]) == METADATA["engine_url"]
    with psycopg.connect(runtime.settings.dsn) as db:
        (token,) = db.execute("SELECT credential FROM anchor_sources").fetchone()
    assert (
        Fernet(runtime.settings.encryption_key).decrypt(bytes(token)).decode()
        == METADATA["engine_url"]
    )
    stranger = Store(runtime.settings.dsn, Fernet.generate_key())
    try:
        with pytest.raises(ApiError) as error:
            stranger.sources.credential(source["id"])
        assert error.value.status == 500 and "private" not in str(error.value)
    finally:
        stranger.close()
    for bad in ("invalid", "", "../x"):
        with pytest.raises(ApiError) as error:
            store.sources.get(bad)
        assert error.value.status == 404


def test_one_active_build_idempotency_and_fair_claims(store):
    source = store.sources.add(METADATA)["id"]
    other = store.sources.add(METADATA)["id"]
    system = store.system()
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = list(
            pool.map(lambda _: store.jobs.enqueue(source, "retry", {"mode": "auto"}), range(4))
        )
        assert all(job["id"] == jobs[0]["id"] for job in jobs)
        job = jobs[0]
        assert (job["status"], job["error"], job["digest"], job["request"]) == (
            "queued",
            None,
            None,
            {"mode": "auto"},
        )
        for key in ("retry", None):
            with pytest.raises(ApiError) as error:
                store.jobs.enqueue(other, key, {})
            assert error.value.status == 409
        with pytest.raises(ApiError):
            store.sources.remove(source)
        claims = list(pool.map(lambda n: system.jobs.claim(f"w{n}", 60), range(4)))
    assert [claim is None for claim in claims].count(True) == 3
    claimed = next(claim for claim in claims if claim)
    assert (claimed["id"], claimed["status"]) == (job["id"], "ingesting")
    cancelled = store.jobs.cancel(job["id"])
    assert cancelled["status"] == "cancelled" and cancelled["finished_at"]
    store.jobs.fail(job["id"], "Late error")
    assert store.jobs.get(job["id"])["error"] is None, "a late failure cannot undo cancellation"
    assert store.jobs.enqueue(source, "retry", {})["status"] == "cancelled", (
        "the key replays the original"
    )
    assert store.jobs.enqueue(other, None, {})["id"] != job["id"]
    for key in ("", " ", "x" * 1025, "a\0b"):
        with pytest.raises(ApiError) as error:
            store.jobs.enqueue(source, key, {})
        assert error.value.code in ("invalid_key", "build_active")


def test_transitions_publication_history_and_cascade(store):
    source = store.sources.add(METADATA)["id"]
    job_id = store.jobs.enqueue(source, None, {})["id"]
    for status in ("compiling", "validating", "ready", "unknown"):
        with pytest.raises(ApiError):
            store.jobs.advance(job_id, status)
    with pytest.raises(ApiError):
        store.jobs.publish(job_id, b"premature")
    store.jobs.cancel(job_id)

    raw = b"terms: []\r\n"
    first = store.jobs.publish(
        validating(store, source), raw, vectors=b"vectors", report={"mode": "llm"}
    )
    assert first["status"] == "ready" and first["digest"] == sha256(raw).hexdigest()
    assert first["report"] == {"mode": "llm"} and store.jobs.current()["id"] == first["id"]
    assert store.jobs.search_data(first["id"]) == (b"vectors", None)
    assert store.jobs.cancel(first["id"])["status"] == "ready"
    with pytest.raises(ApiError):
        store.jobs.publish(first["id"], b"replacement")

    failed = validating(store, source)
    store.jobs.fail(failed, "Validation failed.", {"warnings": ["w"]})
    assert store.jobs.get(failed)["error"] == "Validation failed."
    assert store.jobs.current()["id"] == first["id"] and store.jobs.export() == raw

    cancelled = validating(store, source)
    store.jobs.cancel(cancelled)
    with pytest.raises(ApiError):
        store.jobs.publish(cancelled, b"late")

    latest = store.jobs.publish(validating(store, None), b"terms: []\n")
    assert latest["source_id"] is None and store.jobs.current()["id"] == latest["id"]
    assert store.jobs.export(first["digest"]) == raw and store.jobs.search_data(latest["id"]) == (
        None,
        None,
    )
    assert next(job["id"] for job in store.jobs.list()) == latest["id"]

    store.sources.remove(source)
    assert store.jobs.current()["id"] == latest["id"], "a document-only build survives"
    for call, value in (
        (store.jobs.export, first["digest"]),
        (store.jobs.get, failed),
        (store.sources.credential, source),
    ):
        with pytest.raises(ApiError) as error:
            call(value)
        assert error.value.status == 404


def test_a_failed_pointer_update_rolls_back_the_whole_publication(store, runtime):
    source = store.sources.add(METADATA)["id"]
    previous = store.jobs.publish(validating(store, source), b"first")
    pending = validating(store, source)
    with psycopg.connect(runtime.settings.dsn, autocommit=True) as db:
        db.execute(
            "ALTER TABLE anchor_workspace ADD CONSTRAINT reject_update CHECK (published IS NULL) NOT VALID"
        )
        try:
            with pytest.raises(ApiError) as error:
                store.jobs.publish(pending, b"second", vectors=b"v")
            assert "reject_update" not in str(error.value)
            assert store.jobs.get(pending)["status"] == "validating"
            assert store.jobs.current()["id"] == previous["id"] and store.jobs.export() == b"first"
            assert store.jobs.search_data(pending) == (None, None)
        finally:
            db.execute("ALTER TABLE anchor_workspace DROP CONSTRAINT reject_update")
    assert store.jobs.publish(pending, b"second")["id"] == store.jobs.current()["id"]
    with psycopg.connect(runtime.settings.dsn) as db:
        db.execute("UPDATE anchor_snapshots SET native = %s", (b"corrupted",))
    with pytest.raises(ApiError) as error:
        store.jobs.export()
    assert error.value.code == "snapshot_corrupt"


def test_migrations_are_versioned_and_adopt_older_databases(postgres_server):
    assert [version for version, _ in available()] == [
        "0001_baseline",
        "0002_native_engine",
        "0003_passages",
    ]
    with psycopg.connect(postgres_server.get_uri(), autocommit=True) as db:
        db.execute("DROP DATABASE IF EXISTS legacy")
        db.execute("CREATE DATABASE legacy")
    dsn = postgres_server.get_uri("legacy")
    with psycopg.connect(dsn) as db:
        db.execute(LEGACY)
        db.execute(
            "INSERT INTO anchor_sources VALUES (gen_random_uuid(), 'demo', 5432, 'shop', 'x')"
        )
    store = Store(dsn, Fernet.generate_key())
    try:
        assert store.migrate() == ["0001_baseline", "0002_native_engine", "0003_passages"]
        assert store.migrate() == [], "nothing left to apply"
        assert [source["host"] for source in store.sources.list()] == ["demo"]
        assert store.jobs.current() is None
        with psycopg.connect(dsn) as db:
            assert db.execute("SELECT id FROM anchor_tenants").fetchall() == [(DEFAULT_TENANT,)]
            assert db.execute("SELECT tenant_id FROM anchor_workspace").fetchall() == [
                (DEFAULT_TENANT,)
            ]
        source_id = store.sources.list()[0]["id"]
        assert store.jobs.enqueue(source_id, "same", {})["status"] == "queued"
        with pytest.raises(ApiError):
            store.jobs.enqueue(source_id, None, {})
        other = store.system().tenants.create("other", [])
        assert store.scoped(UUID(other["id"])).sources.list() == []
    finally:
        store.close()


def scripted_runtime(runtime, monkeypatch, responder):
    chat = ScriptedChat(responder)
    monkeypatch.setattr(runtime.resolver, "models_for", lambda store: Models(chat=chat))
    return chat


def test_worker_reports_safe_reasons_for_failed_builds(runtime, store, monkeypatch):
    document, _ = store.documents.add(
        name="policy.md",
        media_type="text/markdown",
        data=b"Voucher: A prepaid credit for customers.",
        pages=None,
        limit=10,
    )
    request = {"mode": "auto", "document_ids": [document["id"]]}

    def unauthorized(request):
        raise ModelAuthenticationError(
            "The anthropic API rejected the configured credentials.", status=401, detail="sk-secret"
        )

    scripted_runtime(runtime, monkeypatch, unauthorized)
    job = store.jobs.enqueue(None, None, request)
    assert Worker(runtime).run_once()
    failed = store.jobs.get(job["id"])
    assert failed["status"] == "failed" and "sk-secret" not in failed["error"]
    assert (
        failed["error"]
        == "Build failed while compiling: The anthropic API rejected the configured credentials."
    )

    def crash(request):
        raise RuntimeError("private stack detail")

    scripted_runtime(runtime, monkeypatch, crash)
    job = store.jobs.enqueue(None, None, request)
    Worker(runtime).run_once()
    assert store.jobs.get(job["id"])["error"] == "Build failed while compiling."

    monkeypatch.setattr(runtime.resolver, "models_for", lambda store: Models())
    job = store.jobs.enqueue(None, None, {"mode": "llm", "document_ids": [document["id"]]})
    Worker(runtime).run_once()
    assert store.jobs.get(job["id"])["error"].endswith("Configure a model provider first.")

    store.documents.remove(document["id"])
    job = store.jobs.enqueue(None, None, request)
    Worker(runtime).run_once()
    assert "Provide a database source, documents or both." in store.jobs.get(job["id"])["error"]
    assert store.jobs.current() is None, "nothing was ever published"


def test_cancellation_timeouts_and_shutdown_stop_a_running_build(runtime, store, monkeypatch):
    document, _ = store.documents.add(
        name="policy.md",
        media_type="text/markdown",
        data=b"Voucher: A prepaid credit for customers.",
        pages=None,
        limit=10,
    )
    request = {"mode": "auto", "document_ids": [document["id"]]}
    respond = store_responder("public")

    job = store.jobs.enqueue(None, None, request)

    def cancel_midway(request):
        store.jobs.cancel(job["id"])
        return respond(request)

    scripted_runtime(runtime, monkeypatch, cancel_midway)
    Worker(runtime).run_once()
    cancelled = store.jobs.get(job["id"])
    assert (cancelled["status"], cancelled["error"]) == ("cancelled", None)
    assert store.jobs.current() is None, "a cancelled build never publishes"

    runtime.settings = type(runtime.settings)(**{**runtime.settings.__dict__, "build_timeout": 1})

    def slow(request):
        import time

        time.sleep(1.2)
        return respond(request)

    scripted_runtime(runtime, monkeypatch, slow)
    job = store.jobs.enqueue(None, None, request)
    Worker(runtime).run_once()
    assert store.jobs.get(job["id"])["error"] == "Build timed out while compiling."

    def shutdown(request):
        runtime.stop.set()
        return respond(request)

    scripted_runtime(runtime, monkeypatch, shutdown)
    job = store.jobs.enqueue(None, None, request)
    Worker(runtime).run_once()
    assert store.jobs.get(job["id"])["error"] == "Build interrupted."
    with pytest.raises(CancelledError):
        runtime.checkpoint(60)()
    runtime.stop.clear()


def test_dead_workers_lose_their_lease_and_builds_are_not_retried(runtime, store):
    system = store.system()
    job = store.jobs.enqueue(None, None, {"document_ids": []})
    claimed = system.jobs.claim("dead-worker", 60)
    assert claimed["id"] == job["id"] and system.jobs.heartbeat(job["id"], "dead-worker", 60)
    assert not system.jobs.heartbeat(job["id"], "another-worker", 60), "only the owner renews"
    assert system.jobs.expire() == 0, "a live lease is left alone"
    with psycopg.connect(runtime.settings.dsn) as db:
        db.execute("UPDATE anchor_jobs SET lease_expires_at = now() - interval '1 second'")
    assert not Worker(runtime).run_once(), "expiry fails the build; nothing is re-queued"
    expired = store.jobs.get(job["id"])
    assert (expired["status"], expired["error"]) == ("failed", "Build interrupted.")
    assert not system.jobs.heartbeat(job["id"], "dead-worker", 60)

    queued = store.jobs.enqueue(None, None, {})
    assert system.jobs.expire() == 0 and store.jobs.get(queued["id"])["status"] == "queued"
    system.jobs.claim("w", 60)
    system.jobs.report(
        queued["id"],
        {"progress": {"stage": "ingesting", "step": "catalog", "completed": 1, "total": 2}},
    )
    system.jobs.report(queued["id"], {"usage": {"requests": 3}})
    assert store.jobs.get(queued["id"])["report"] == {
        "progress": {"stage": "ingesting", "step": "catalog", "completed": 1, "total": 2},
        "usage": {"requests": 3},
    }


def test_query_slots_never_queue(runtime):
    slots = [runtime.query_slot() for _ in range(runtime.settings.max_queries)]
    for slot in slots:
        slot.__enter__()
    with pytest.raises(ApiError) as error, runtime.query_slot():
        pass
    assert (error.value.status, error.value.code) == (429, "busy")
    for slot in slots:
        slot.__exit__(None, None, None)
    with runtime.query_slot():
        pass
