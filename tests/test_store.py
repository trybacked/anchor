from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from uuid import UUID

import psycopg
import pytest
from cryptography.fernet import Fernet

from apps.api.store import Store, StoreError

METADATA = {
    "host": "demo",
    "port": 5432,
    "database": "reporting",
    "engine_url": "postgresql://reader:private@demo:5432/reporting",
}


@pytest.fixture(scope="module")
def dsn(tmp_path_factory):
    pgserver = pytest.importorskip("pgserver")
    server = pgserver.get_server(tmp_path_factory.mktemp("anchor-pg"))
    try:
        yield server.get_uri()
    finally:
        server.cleanup()


@pytest.fixture
def key():
    return Fernet.generate_key()


@pytest.fixture
def store(dsn, key):
    store = Store(dsn, key)
    store.migrate()
    with psycopg.connect(dsn) as db:
        db.execute("TRUNCATE anchor_sources CASCADE")
        db.execute("UPDATE anchor_tenants SET max_sources = 5")
    store.migrate()
    return store


def validating(store, source_id):
    id = store.enqueue(source_id)["id"]
    assert store.claim()["id"] == id
    store.advance(id, "compiling")
    store.advance(id, "validating")
    return id


def test_private_credential_and_durable_metadata(store, dsn, key):
    source = store.connect(METADATA)
    id = source["id"]
    assert str(UUID(id)) == id
    assert source == {
        "id": id,
        "host": "demo",
        "port": 5432,
        "database": "reporting",
        "status": "connected",
    }
    assert store.sources() == [store.source(id)] == [source]
    assert Store(dsn, key).credential(id) == METADATA["engine_url"]
    with psycopg.connect(dsn) as db:
        (token,) = db.execute("SELECT credential FROM anchor_sources").fetchone()
        assert Fernet(key).decrypt(token).decode() == METADATA["engine_url"]
    with pytest.raises(StoreError) as exc:
        Store(dsn, Fernet.generate_key()).credential(id)
    assert exc.value.status == 500
    assert "private" not in str(exc.value)
    with pytest.raises(StoreError) as exc:
        store.source("invalid")
    assert exc.value.status == 404


def test_sources_are_capped_by_the_tenant_limit(store, dsn):
    with psycopg.connect(dsn) as db:
        db.execute("UPDATE anchor_tenants SET max_sources = 2")
    first, second = store.connect(METADATA)["id"], store.connect(METADATA)["id"]
    with pytest.raises(StoreError) as exc:
        store.connect(METADATA)
    assert (exc.value.status, exc.value.code) == (409, "source_limit")
    store.remove(first)
    assert store.connect(METADATA)["id"] != second


def test_single_admission_and_claim(store):
    source = store.connect(METADATA)["id"]
    other = store.connect(METADATA)["id"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = list(pool.map(lambda _: store.enqueue(source, "retry"), range(4)))
        assert jobs == [jobs[0]] * 4
        job = jobs[0]
        assert job == {
            "id": job["id"],
            "source_id": source,
            "status": "queued",
            "error": None,
            "digest": None,
        }
        for key in ("retry", None):
            with pytest.raises(StoreError) as exc:
                store.enqueue(other, key)
            assert exc.value.status == 409
        with pytest.raises(StoreError):
            store.remove(source)
        claims = list(pool.map(lambda _: store.claim(), range(4)))
        assert claims.count(None) == 3
        assert {**job, "status": "ingesting"} in claims
    cancelled = store.cancel(job["id"])
    assert cancelled["status"] == "cancelled"
    store.fail(job["id"], "Late error")
    assert store.enqueue(source, "retry") == store.cancel(job["id"]) == cancelled
    assert store.enqueue(other)["id"] != job["id"]


def test_recovery_and_transition_guards(store, dsn, key):
    source = store.connect(METADATA)["id"]
    queued = store.enqueue(source)
    id = queued["id"]
    restarted = Store(dsn, key)
    restarted.recover()
    assert restarted.job(id) == queued
    assert restarted.claim()["status"] == "ingesting"
    for status in ("validating", "ready", "unknown"):
        with pytest.raises(StoreError):
            store.advance(id, status)
    with pytest.raises(StoreError):
        store.publish(id, b"premature")
    store.recover()
    assert store.job(id)["status"] == "failed"
    assert store.current() is None
    with pytest.raises(StoreError):
        store.export()
    id = validating(store, source)
    store.cancel(id)
    with pytest.raises(StoreError):
        store.publish(id, b"late")
    assert store.current() is None


def test_publication_history_and_cascade(store, dsn, key):
    source = store.connect(METADATA)["id"]
    raw = b"terms: []\r\n"
    first = store.publish(validating(store, source), raw)
    assert first["status"] == "ready"
    assert first["digest"] == sha256(raw).hexdigest()
    assert Store(dsn, key).current() == first
    assert store.cancel(first["id"]) == first
    with pytest.raises(StoreError):
        store.publish(first["id"], b"replacement")
    failed = validating(store, source)
    store.fail(failed, "Validation failed.")
    assert store.job(failed)["error"] == "Validation failed."
    assert store.current() == first
    assert store.export() == raw
    other = store.connect(METADATA)["id"]
    latest = store.publish(validating(store, other), b"terms: []\n")
    assert store.current(source) == first
    assert store.current(other) == latest
    assert store.published() == [latest, first]
    with pytest.raises(StoreError) as exc:
        store.current()
    assert exc.value.code == "source_required"
    assert store.export(source_id=other) == b"terms: []\n"
    assert store.export(first["digest"]) == raw
    store.remove(source)
    assert store.current() == latest
    for method, value in (
        (store.export, first["digest"]),
        (store.job, failed),
        (store.credential, source),
    ):
        with pytest.raises(StoreError) as exc:
            method(value)
        assert exc.value.status == 404
    store.remove(other)
    assert store.current() is None
    assert store.sources() == []
    with psycopg.connect(dsn) as db:
        assert not db.execute("SELECT 1 FROM anchor_snapshots").fetchone()
        assert not db.execute("SELECT 1 FROM anchor_jobs").fetchone()


def test_pointer_failure_rolls_back_snapshot_and_job(store, dsn):
    source = store.connect(METADATA)["id"]
    previous = store.publish(validating(store, source), b"first")
    pending = validating(store, source)
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute(
            "ALTER TABLE anchor_published ADD CONSTRAINT reject_update "
            "CHECK (job_id IS NULL) NOT VALID"
        )
        try:
            with pytest.raises(StoreError) as exc:
                store.publish(pending, b"second")
            assert "reject_update" not in str(exc.value)
            assert store.job(pending)["status"] == "validating"
            assert store.current() == previous
            assert store.export() == b"first"
        finally:
            db.execute("ALTER TABLE anchor_published DROP CONSTRAINT reject_update")
    assert store.publish(pending, b"second") == store.current()


def test_export_checks_bytes(store, dsn):
    source = store.connect(METADATA)["id"]
    job = store.publish(validating(store, source), b"terms: []")
    with psycopg.connect(dsn) as db:
        db.execute("UPDATE anchor_snapshots SET native = %s", (b"corrupted",))
    for digest in (None, job["digest"]):
        with pytest.raises(StoreError) as exc:
            store.export(digest)
        assert exc.value.code == "snapshot_corrupt"
