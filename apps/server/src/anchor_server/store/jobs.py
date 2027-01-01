"""Builds: the queue, worker leases, snapshots and the published pointer.

State machine::

    queued -> ingesting -> compiling -> validating -> ready
                  \\___________\\____________\\-> failed | cancelled

Only ``ready`` publishes. A failed or cancelled rebuild leaves the previously
published ontology in place. One build per tenant can be active at a time.
"""

from __future__ import annotations

from hashlib import sha256
from typing import Any
from uuid import uuid4

from psycopg.types.json import Jsonb

from ..errors import ApiError
from .core import Connection, Database, as_uuid, required, scope
from .tenants import ACTIVE

_JOB = (
    "id::text, tenant_id::text, source_id::text, status, error, digest, request, report, "
    "created_at, started_at, finished_at"
)
_RUNNING = ("ingesting", "compiling", "validating")
_PREVIOUS = {"compiling": "ingesting", "validating": "compiling", "ready": "validating"}
_INTERRUPTED = "Build interrupted."


class Jobs:
    def __init__(self, database: Database):
        self._db = database

    def _locked(self, db: Connection, id: str) -> dict[str, Any]:
        return required(
            self._db.run(
                db,
                f"SELECT {_JOB} FROM anchor_jobs WHERE id = %(id)s AND {scope()} FOR UPDATE",
                id=as_uuid(id),
            ).fetchone()
        )

    # Workspace operations, scoped to the bound tenant.

    def enqueue(
        self, source_id: str | None, key: str | None, request: dict[str, Any]
    ) -> dict[str, Any]:
        """Queue a build. An ``Idempotency-Key`` returns the original job, even after failure."""
        source = as_uuid(source_id) if source_id is not None else None
        if key is not None and (not key.strip() or len(key.encode()) > 1024 or "\0" in key):
            raise ApiError(400, "invalid_key", "Invalid idempotency key.")
        tenant = self._db.tenant
        with self._db.transaction() as db:
            self._db.lock_workspace(db, tenant)
            if key is not None:
                existing = self._db.run(
                    db,
                    f"SELECT {_JOB} FROM anchor_jobs WHERE idempotency_key = %(key)s AND {scope()}",
                    key=key,
                ).fetchone()
                if existing:
                    if existing["source_id"] != (str(source) if source else None):
                        raise ApiError(409, "key_conflict", "Key used for another source.")
                    return existing
            if source is not None:
                required(
                    self._db.run(
                        db,
                        f"SELECT id FROM anchor_sources WHERE id = %(id)s AND {scope()}",
                        id=source,
                    ).fetchone()
                )
            if self._db.run(
                db,
                f"SELECT 1 FROM anchor_jobs WHERE status = ANY(%(active)s) AND {scope()}",
                active=list(ACTIVE),
            ).fetchone():
                raise ApiError(409, "build_active", "A build is already active.")
            return required(
                db.execute(
                    f"""INSERT INTO anchor_jobs
                            (id, tenant_id, source_id, idempotency_key, status, request)
                        VALUES (%s, %s, %s, %s, 'queued', %s) RETURNING {_JOB}""",
                    (uuid4(), tenant, source, key, Jsonb(request)),
                ).fetchone()
            )

    def get(self, id: str) -> dict[str, Any]:
        with self._db.transaction() as db:
            return required(
                self._db.run(
                    db,
                    f"SELECT {_JOB} FROM anchor_jobs WHERE id = %(id)s AND {scope()}",
                    id=as_uuid(id),
                ).fetchone()
            )

    def list(self) -> list[dict[str, Any]]:
        """Newest first."""
        with self._db.transaction() as db:
            return self._db.run(
                db,
                f"SELECT {_JOB} FROM anchor_jobs WHERE {scope()} ORDER BY created_at DESC, id",
            ).fetchall()

    def cancel(self, id: str) -> dict[str, Any]:
        """Request cancellation. A finished build is returned unchanged."""
        with self._db.transaction() as db:
            job = self._locked(db, id)
            if job["status"] not in ACTIVE:
                return job
            return required(
                db.execute(
                    f"""UPDATE anchor_jobs SET status = 'cancelled', finished_at = now(),
                            lease_expires_at = NULL
                        WHERE id = %s RETURNING {_JOB}""",
                    (as_uuid(id),),
                ).fetchone()
            )

    def current(self) -> dict[str, Any] | None:
        """The published build of the bound tenant."""
        with self._db.transaction() as db:
            return self._db.run(
                db,
                f"""SELECT {_JOB.replace("tenant_id", "j.tenant_id")} FROM anchor_jobs j
                    JOIN anchor_workspace w ON w.published = j.id
                    WHERE {scope("w")}""",
            ).fetchone()

    def export(self, digest: str | None = None) -> bytes:
        """The exact published bytes, verified against their recorded digest."""
        with self._db.transaction() as db:
            row = required(
                self._db.run(
                    db,
                    f"""SELECT native, digest FROM anchor_snapshots s
                        JOIN anchor_jobs j ON j.id = s.job_id
                        WHERE {scope("j")}
                          AND CASE WHEN %(digest)s::text IS NULL
                                   THEN j.id = (SELECT published FROM anchor_workspace w
                                                WHERE w.tenant_id = j.tenant_id)
                                   ELSE j.digest = %(digest)s END
                        LIMIT 1""",
                    digest=digest,
                ).fetchone()
            )
        document = bytes(row["native"])
        if sha256(document).hexdigest() != row["digest"]:
            raise ApiError(500, "snapshot_corrupt", "Snapshot integrity check failed.")
        return document

    def search_data(self, id: str) -> tuple[bytes | None, bytes | None]:
        """Vectors and passages of a published build. Either can be missing."""
        with self._db.transaction() as db:
            row = self._db.run(
                db,
                f"SELECT vectors, passages FROM anchor_indexes WHERE job_id = %(id)s AND {scope()}",
                id=as_uuid(id),
            ).fetchone()
        if row is None:
            return None, None
        vectors, passages = row["vectors"], row["passages"]
        return (
            None if vectors is None else bytes(vectors),
            None if passages is None else bytes(passages),
        )

    # Worker operations. Run them on the system store to serve every tenant.

    def expire(self) -> int:
        """Fail running builds whose worker stopped renewing its lease."""
        with self._db.transaction() as db:
            return self._db.run(
                db,
                f"""UPDATE anchor_jobs
                    SET status = 'failed', error = %(error)s, finished_at = now(),
                        lease_expires_at = NULL
                    WHERE status = ANY(%(running)s) AND {scope()}
                      AND (lease_expires_at IS NULL OR lease_expires_at < now())""",
                error=_INTERRUPTED,
                running=list(_RUNNING),
            ).rowcount

    def claim(self, worker: str, lease: int) -> dict[str, Any] | None:
        """Take the oldest queued build, so one busy tenant cannot starve the others."""
        with self._db.transaction() as db:
            return self._db.run(
                db,
                f"""UPDATE anchor_jobs
                    SET status = 'ingesting', worker = %(worker)s, started_at = now(),
                        lease_expires_at = now() + make_interval(secs => %(lease)s)
                    WHERE id = (
                        SELECT id FROM anchor_jobs WHERE status = 'queued' AND {scope()}
                        ORDER BY created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
                    ) RETURNING {_JOB}""",
                worker=worker,
                lease=lease,
            ).fetchone()

    def heartbeat(self, id: str, worker: str, lease: int) -> bool:
        """Renew the lease. False means the build was cancelled or taken away."""
        with self._db.transaction() as db:
            return bool(
                self._db.run(
                    db,
                    f"""UPDATE anchor_jobs
                        SET lease_expires_at = now() + make_interval(secs => %(lease)s)
                        WHERE id = %(id)s AND worker = %(worker)s
                          AND status = ANY(%(running)s) AND {scope()} RETURNING id""",
                    id=as_uuid(id),
                    worker=worker,
                    lease=lease,
                    running=list(_RUNNING),
                ).fetchone()
            )

    def advance(self, id: str, status: str) -> dict[str, Any]:
        with self._db.transaction() as db:
            job = self._locked(db, id)
            if status == "ready":
                raise ApiError(409, "invalid_transition", "Publish a snapshot to finish.")
            if job["status"] != _PREVIOUS.get(status):
                raise ApiError(409, "invalid_transition", "Build cannot enter this state.")
            return required(
                db.execute(
                    f"UPDATE anchor_jobs SET status = %s WHERE id = %s RETURNING {_JOB}",
                    (status, as_uuid(id)),
                ).fetchone()
            )

    def report(self, id: str, patch: dict[str, Any]) -> None:
        """Merge progress, usage or warnings into a running build's report."""
        with self._db.transaction() as db:
            self._db.run(
                db,
                f"""UPDATE anchor_jobs SET report = report || %(patch)s
                    WHERE id = %(id)s AND status = ANY(%(running)s) AND {scope()}""",
                id=as_uuid(id),
                patch=Jsonb(patch),
                running=list(_RUNNING),
            )

    def fail(self, id: str, error: str, report: dict[str, Any] | None = None) -> None:
        """Accept only public worker messages; late failures cannot undo cancellation."""
        with self._db.transaction() as db:
            self._db.run(
                db,
                f"""UPDATE anchor_jobs
                    SET status = 'failed', error = %(error)s, finished_at = now(),
                        lease_expires_at = NULL, report = report || %(report)s
                    WHERE id = %(id)s AND status = ANY(%(active)s) AND {scope()}""",
                error=error,
                id=as_uuid(id),
                report=Jsonb(report or {}),
                active=list(ACTIVE),
            )

    def publish(
        self,
        id: str,
        document: bytes,
        *,
        vectors: bytes | None = None,
        passages: bytes | None = None,
        report: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Store the snapshot, mark the build ready and move the published pointer.

        All three happen in one transaction: a reader sees either the previous
        ontology or the complete new one, never a mix.
        """
        digest = sha256(document).hexdigest()
        job_id = as_uuid(id)
        with self._db.transaction() as db:
            tenant = required(
                self._db.run(
                    db,
                    f"SELECT tenant_id FROM anchor_jobs WHERE id = %(id)s AND {scope()}",
                    id=job_id,
                ).fetchone()
            )["tenant_id"]
            self._db.lock_workspace(db, tenant)
            if self._locked(db, id)["status"] != _PREVIOUS["ready"]:
                raise ApiError(409, "invalid_transition", "Build cannot enter this state.")
            db.execute(
                "INSERT INTO anchor_snapshots (job_id, tenant_id, native) VALUES (%s, %s, %s)",
                (job_id, tenant, document),
            )
            if vectors is not None or passages is not None:
                db.execute(
                    "INSERT INTO anchor_indexes (job_id, tenant_id, vectors, passages)"
                    " VALUES (%s, %s, %s, %s)",
                    (job_id, tenant, vectors, passages),
                )
            job = required(
                db.execute(
                    f"""UPDATE anchor_jobs
                        SET status = 'ready', digest = %s, finished_at = now(),
                            lease_expires_at = NULL, report = report || %s
                        WHERE id = %s RETURNING {_JOB}""",
                    (digest, Jsonb(report or {}), job_id),
                ).fetchone()
            )
            db.execute(
                "UPDATE anchor_workspace SET published = %s WHERE tenant_id = %s", (job_id, tenant)
            )
            return job
