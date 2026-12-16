"""Transactional state for one Anchor workspace."""

from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from cryptography.fernet import Fernet, InvalidToken
from psycopg.rows import dict_row

_SOURCE = "id::text, host, port, database, 'connected' AS status"
_JOB = "id::text, source_id::text, status, error, digest"
_ACTIVE = ("queued", "ingesting", "compiling", "validating")
_PREVIOUS = {"compiling": "ingesting", "validating": "compiling", "ready": "validating"}


class StoreError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


def _uuid(value: str) -> UUID:
    try:
        return UUID(value)
    except (ValueError, AttributeError, TypeError):
        raise StoreError(404, "not_found", "Resource not found.") from None


def _required(row: dict | None) -> dict:
    if row is None:
        raise StoreError(404, "not_found", "Resource not found.")
    return row


def _lock_workspace(db):
    # Serialize admission, deletion and pointer changes across API requests.
    if not db.execute("SELECT singleton FROM anchor_workspace FOR UPDATE").fetchone():
        raise StoreError(503, "missing_workspace", "Workspace is not initialized.")


def _locked_job(db, id: str) -> dict:
    return _required(
        db.execute(
            f"SELECT {_JOB} FROM anchor_jobs WHERE id = %s FOR UPDATE", (_uuid(id),)
        ).fetchone()
    )


def _expect(job: dict, target: str):
    if job["status"] != _PREVIOUS.get(target):
        raise StoreError(409, "invalid_transition", "Build cannot enter this state.")


class Store:
    def __init__(self, dsn: str, key: bytes):
        self._dsn = dsn
        self._cipher = Fernet(key)

    @contextmanager
    def _transaction(self):
        try:
            with psycopg.connect(self._dsn, row_factory=dict_row) as db:
                yield db
        except psycopg.Error:
            raise StoreError(
                503, "store_unavailable", "Workspace unavailable."
            ) from None

    def migrate(self) -> None:
        schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        with self._transaction() as db:
            db.execute(schema)

    def connect(self, metadata: dict, *, single: bool = False) -> dict:
        encrypted = self._cipher.encrypt(metadata["engine_url"].encode())
        with self._transaction() as db:
            _lock_workspace(db)
            if single and db.execute("SELECT 1 FROM anchor_sources").fetchone():
                raise StoreError(
                    409, "source_exists", "This workspace already has a source."
                )
            return db.execute(
                f"""INSERT INTO anchor_sources (id, host, port, database, credential)
                    VALUES (%s, %s, %s, %s, %s) RETURNING {_SOURCE}""",
                (
                    uuid4(),
                    metadata["host"],
                    metadata["port"],
                    metadata["database"],
                    encrypted,
                ),
            ).fetchone()

    def sources(self) -> list[dict]:
        with self._transaction() as db:
            return db.execute(
                f"SELECT {_SOURCE} FROM anchor_sources ORDER BY id"
            ).fetchall()

    def source(self, id: str) -> dict:
        with self._transaction() as db:
            return _required(
                db.execute(
                    f"SELECT {_SOURCE} FROM anchor_sources WHERE id = %s", (_uuid(id),)
                ).fetchone()
            )

    def credential(self, source_id: str) -> str:
        with self._transaction() as db:
            row = _required(
                db.execute(
                    "SELECT credential FROM anchor_sources WHERE id = %s",
                    (_uuid(source_id),),
                ).fetchone()
            )
        try:
            return self._cipher.decrypt(row["credential"]).decode()
        except (InvalidToken, UnicodeError):
            raise StoreError(
                500, "credential_error", "Cannot decrypt source credential."
            ) from None

    def remove(self, id: str) -> None:
        source_id = _uuid(id)
        with self._transaction() as db:
            _lock_workspace(db)
            if db.execute(
                "SELECT 1 FROM anchor_jobs WHERE source_id = %s AND status = ANY(%s)",
                (source_id, list(_ACTIVE)),
            ).fetchone():
                raise StoreError(409, "source_busy", "Source has an active build.")
            _required(
                db.execute(
                    "DELETE FROM anchor_sources WHERE id = %s RETURNING id",
                    (source_id,),
                ).fetchone()
            )

    def enqueue(self, source_id: str, key: str | None = None) -> dict:
        source = _uuid(source_id)
        if key is not None and (
            not key.strip() or len(key.encode()) > 1024 or "\0" in key
        ):
            raise StoreError(400, "invalid_key", "Invalid idempotency key.")
        with self._transaction() as db:
            _lock_workspace(db)
            if key is not None:
                existing = db.execute(
                    f"SELECT {_JOB} FROM anchor_jobs WHERE idempotency_key = %s", (key,)
                ).fetchone()
                if existing:
                    if existing["source_id"] != str(source):
                        raise StoreError(
                            409, "key_conflict", "Key used for another source."
                        )
                    return existing
            _required(
                db.execute(
                    "SELECT id FROM anchor_sources WHERE id = %s", (source,)
                ).fetchone()
            )
            if db.execute(
                "SELECT 1 FROM anchor_jobs WHERE status = ANY(%s)", (list(_ACTIVE),)
            ).fetchone():
                raise StoreError(409, "build_active", "A build is already active.")
            return db.execute(
                f"""INSERT INTO anchor_jobs (id, source_id, idempotency_key, status)
                    VALUES (%s, %s, %s, 'queued') RETURNING {_JOB}""",
                (uuid4(), source, key),
            ).fetchone()

    def job(self, id: str) -> dict:
        with self._transaction() as db:
            return _required(
                db.execute(
                    f"SELECT {_JOB} FROM anchor_jobs WHERE id = %s", (_uuid(id),)
                ).fetchone()
            )

    def cancel(self, id: str) -> dict:
        with self._transaction() as db:
            job = _locked_job(db, id)
            if job["status"] not in _ACTIVE:
                return job
            return db.execute(
                f"UPDATE anchor_jobs SET status = 'cancelled' WHERE id = %s RETURNING {_JOB}",
                (_uuid(id),),
            ).fetchone()

    def recover(self) -> None:
        with self._transaction() as db:
            db.execute(
                """UPDATE anchor_jobs SET status = 'failed', error = 'Build interrupted.'
                   WHERE status IN ('ingesting', 'compiling', 'validating')"""
            )

    def claim(self) -> dict | None:
        with self._transaction() as db:
            return db.execute(
                f"UPDATE anchor_jobs SET status = 'ingesting' WHERE status = 'queued' RETURNING {_JOB}"
            ).fetchone()

    def advance(self, id: str, status: str) -> dict:
        with self._transaction() as db:
            job = _locked_job(db, id)
            if status == "ready":
                raise StoreError(
                    409, "invalid_transition", "Publish a snapshot to finish."
                )
            _expect(job, status)
            return db.execute(
                f"UPDATE anchor_jobs SET status = %s WHERE id = %s RETURNING {_JOB}",
                (status, _uuid(id)),
            ).fetchone()

    def fail(self, id: str, error: str) -> None:
        """Accept only public worker messages; late failures cannot undo cancellation."""
        with self._transaction() as db:
            db.execute(
                """UPDATE anchor_jobs SET status = 'failed', error = %s
                   WHERE id = %s AND status = ANY(%s)""",
                (error, _uuid(id), list(_ACTIVE)),
            )

    def publish(self, id: str, native: bytes) -> dict:
        digest = sha256(native).hexdigest()
        job_id = _uuid(id)
        with self._transaction() as db:
            _lock_workspace(db)
            _expect(_locked_job(db, id), "ready")
            db.execute(
                "INSERT INTO anchor_snapshots (job_id, native) VALUES (%s, %s)",
                (job_id, native),
            )
            job = db.execute(
                f"""UPDATE anchor_jobs SET status = 'ready', digest = %s
                    WHERE id = %s RETURNING {_JOB}""",
                (digest, job_id),
            ).fetchone()
            db.execute("UPDATE anchor_workspace SET published = %s", (job_id,))
            return job

    def current(self) -> dict | None:
        with self._transaction() as db:
            return db.execute(
                f"SELECT {_JOB} FROM anchor_jobs JOIN anchor_workspace ON id = published"
            ).fetchone()

    def export(self, digest: str | None = None) -> bytes:
        with self._transaction() as db:
            row = _required(
                db.execute(
                    """SELECT native, digest FROM anchor_snapshots JOIN anchor_jobs ON job_id = id
                   WHERE CASE WHEN %s::text IS NULL THEN id = (SELECT published FROM anchor_workspace)
                              ELSE digest = %s END LIMIT 1""",
                    (digest, digest),
                ).fetchone()
            )
        if sha256(row["native"]).hexdigest() != row["digest"]:
            raise StoreError(
                500, "snapshot_corrupt", "Snapshot integrity check failed."
            )
        return row["native"]
