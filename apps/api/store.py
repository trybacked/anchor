"""Transactional state for the tenants of one Anchor deployment.

A Store is bound to one tenant and can only see that tenant's rows. The unbound
system store belongs to the worker and the tenant administration endpoints.
"""

import json
import secrets
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from cryptography.fernet import Fernet, InvalidToken
from psycopg import sql
from psycopg.rows import dict_row

DEFAULT_TENANT = UUID(int=0)

_SOURCE = "id::text, host, port, database, 'connected' AS status"
_JOB = "id::text, source_id::text, status, error, digest"
_JOB_OF_J = "j.id::text, j.source_id::text, j.status, j.error, j.digest"
_ACTIVE = ("queued", "ingesting", "compiling", "validating")
_PREVIOUS = {"compiling": "ingesting", "validating": "compiling", "ready": "validating"}
_SCHEMA_LOCK = 74629302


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


def _expect(job: dict, target: str):
    if job["status"] != _PREVIOUS.get(target):
        raise StoreError(409, "invalid_transition", "Build cannot enter this state.")


def _digest(key: str) -> str:
    return sha256(key.encode()).hexdigest()


def _scope(alias: str = "") -> str:
    """Restrict a statement to the bound tenant; the system store sees every tenant."""
    column = f"{alias}.tenant_id" if alias else "tenant_id"
    return f"(%(tenant)s::uuid IS NULL OR {column} = %(tenant)s)"


class Store:
    def __init__(
        self,
        dsn: str,
        key: bytes,
        *,
        tenant: UUID | None = DEFAULT_TENANT,
        role: str | None = None,
    ):
        """`role` is a non-owner database role. Switching to it makes the row-level
        security policies binding, as a second barrier behind the explicit filters."""
        self._dsn = dsn
        self._key = key
        self._master = Fernet(key)
        self._tenant = tenant
        self._role = role

    def scoped(self, tenant: UUID) -> "Store":
        return Store(self._dsn, self._key, tenant=tenant, role=self._role)

    def system(self) -> "Store":
        return Store(self._dsn, self._key, tenant=None, role=self._role)

    @property
    def tenant(self) -> UUID:
        if self._tenant is None:
            raise StoreError(500, "tenant_required", "Operation needs a tenant.")
        return self._tenant

    @contextmanager
    def _transaction(self, *, scoped: bool = True):
        try:
            with psycopg.connect(self._dsn, row_factory=dict_row) as db:
                if scoped and self._tenant is not None:
                    db.execute(
                        "SELECT set_config('app.tenant_id', %s, true)",
                        (str(self._tenant),),
                    )
                    if self._role:
                        db.execute(
                            sql.SQL("SET LOCAL ROLE {}").format(
                                sql.Identifier(self._role)
                            )
                        )
                yield db
        except psycopg.Error:
            raise StoreError(
                503, "store_unavailable", "Workspace unavailable."
            ) from None

    def _run(self, db, statement: str, **params):
        return db.execute(statement, {"tenant": self._tenant, **params})

    def _locked_job(self, db, id: str) -> dict:
        return _required(
            self._run(
                db,
                f"SELECT {_JOB} FROM anchor_jobs WHERE id = %(id)s AND {_scope()} FOR UPDATE",
                id=_uuid(id),
            ).fetchone()
        )

    def _lock_workspace(self, db, tenant: UUID):
        # Serialize admission, deletion and pointer changes within one tenant.
        if not db.execute(
            "SELECT 1 FROM anchor_workspace WHERE tenant_id = %s FOR UPDATE", (tenant,)
        ).fetchone():
            raise StoreError(503, "missing_workspace", "Workspace is not initialized.")

    def _source_limit(self, tenant: UUID, ceiling: int) -> int:
        """The tenant's own limit, else the deployment-wide one."""
        with self._transaction(scoped=False) as db:
            row = _required(
                db.execute(
                    "SELECT max_sources FROM anchor_tenants WHERE id = %s", (tenant,)
                ).fetchone()
            )
        return row["max_sources"] or ceiling

    def _cipher(self, tenant: UUID) -> Fernet:
        with self._transaction(scoped=False) as db:
            row = _required(
                db.execute(
                    "SELECT data_key FROM anchor_tenants WHERE id = %s", (tenant,)
                ).fetchone()
            )
        if row["data_key"] is None:
            return self._master
        return Fernet(self._master.decrypt(bytes(row["data_key"])))

    def migrate(self) -> None:
        schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        with self._transaction(scoped=False) as db:
            # Replicas start together; DDL must not interleave.
            db.execute("SELECT pg_advisory_xact_lock(%s)", (_SCHEMA_LOCK,))
            db.execute(schema)
            if self._role:
                if not db.execute(
                    "SELECT 1 FROM pg_roles WHERE rolname = %s", (self._role,)
                ).fetchone():
                    db.execute(
                        sql.SQL("CREATE ROLE {} NOLOGIN").format(
                            sql.Identifier(self._role)
                        )
                    )
                db.execute(
                    sql.SQL(
                        "GRANT SELECT, INSERT, UPDATE, DELETE ON anchor_sources, anchor_jobs, "
                        "anchor_snapshots, anchor_workspace, anchor_published TO {}"
                    ).format(sql.Identifier(self._role))
                )

    # Tenant administration. Only the system store may call these.

    def create_tenant(
        self,
        name: str,
        allowed_sources: list[str],
        id: UUID | None = None,
        max_sources: int | None = None,
    ) -> dict:
        """Naming the tenant makes the call repeatable: a known tenant keeps its data,
        gets a fresh key and the new allowlist."""
        tenant, api_key = id or uuid4(), "anchor_" + secrets.token_hex(32)
        data_key = self._master.encrypt(Fernet.generate_key())
        with self._transaction(scoped=False) as db:
            created = db.execute(
                """INSERT INTO anchor_tenants (id, name, key_digest, data_key, allowed_sources, max_sources)
                   VALUES (%s, %s, %s, %s, %s, %s)
                   ON CONFLICT (id) DO UPDATE SET key_digest = excluded.key_digest,
                       allowed_sources = excluded.allowed_sources,
                       max_sources = coalesce(%s, anchor_tenants.max_sources)
                       WHERE anchor_tenants.key_digest IS NOT NULL
                   RETURNING id""",
                (
                    tenant,
                    name,
                    _digest(api_key),
                    data_key,
                    [s.lower() for s in allowed_sources],
                    max_sources,
                    max_sources,
                ),
            ).fetchone()
            if not created:
                raise StoreError(409, "reserved_tenant", "Tenant id is reserved.")
            db.execute(
                "INSERT INTO anchor_workspace (tenant_id) VALUES (%s) ON CONFLICT DO NOTHING",
                (tenant,),
            )
        return {"id": str(tenant), "name": name, "api_key": api_key}

    def tenant_for_key(self, key: str) -> UUID | None:
        with self._transaction(scoped=False) as db:
            row = db.execute(
                "SELECT id FROM anchor_tenants WHERE key_digest = %s", (_digest(key),)
            ).fetchone()
        return row["id"] if row else None

    def rotate_tenant_key(self, id: str) -> str:
        api_key = "anchor_" + secrets.token_hex(32)
        with self._transaction(scoped=False) as db:
            _required(
                db.execute(
                    "UPDATE anchor_tenants SET key_digest = %s WHERE id = %s AND key_digest IS NOT NULL RETURNING id",
                    (_digest(api_key), _uuid(id)),
                ).fetchone()
            )
        return api_key

    def set_allowed_sources(self, id: str, allowed_sources: list[str]) -> None:
        with self._transaction(scoped=False) as db:
            _required(
                db.execute(
                    "UPDATE anchor_tenants SET allowed_sources = %s WHERE id = %s AND key_digest IS NOT NULL RETURNING id",
                    ([s.lower() for s in allowed_sources], _uuid(id)),
                ).fetchone()
            )

    def set_max_sources(self, id: str, max_sources: int) -> None:
        with self._transaction(scoped=False) as db:
            _required(
                db.execute(
                    "UPDATE anchor_tenants SET max_sources = %s WHERE id = %s AND key_digest IS NOT NULL RETURNING id",
                    (max_sources, _uuid(id)),
                ).fetchone()
            )

    def delete_tenant(self, id: str) -> None:
        tenant = _uuid(id)
        with self._transaction(scoped=False) as db:
            _required(
                db.execute(
                    "SELECT 1 FROM anchor_workspace WHERE tenant_id = %s FOR UPDATE",
                    (tenant,),
                ).fetchone()
            )
            if db.execute(
                "SELECT 1 FROM anchor_jobs WHERE tenant_id = %s AND status = ANY(%s)",
                (tenant, list(_ACTIVE)),
            ).fetchone():
                raise StoreError(409, "build_active", "Tenant has an active build.")
            _required(
                db.execute(
                    "DELETE FROM anchor_tenants WHERE id = %s AND key_digest IS NOT NULL RETURNING id",
                    (tenant,),
                ).fetchone()
            )

    def allowed_sources(self, source_id: str | None = None) -> list[str] | None:
        """The tenant's allowlist; None defers to the deployment-wide setting."""
        with self._transaction(scoped=False) as db:
            if source_id is None:
                row = db.execute(
                    "SELECT allowed_sources FROM anchor_tenants WHERE id = %s",
                    (self.tenant,),
                ).fetchone()
            else:
                row = self._run(
                    db,
                    f"""SELECT t.allowed_sources FROM anchor_sources s
                        JOIN anchor_tenants t ON t.id = s.tenant_id
                        WHERE s.id = %(id)s AND {_scope("s")}""",
                    id=_uuid(source_id),
                ).fetchone()
        return _required(row)["allowed_sources"]

    def set_models(self, id: str, models: dict[str, str]) -> None:
        tenant = _uuid(id)
        sealed = self._cipher(tenant).encrypt(json.dumps(models).encode())
        with self._transaction(scoped=False) as db:
            _required(
                db.execute(
                    "UPDATE anchor_tenants SET models = %s WHERE id = %s AND key_digest IS NOT NULL RETURNING id",
                    (sealed, tenant),
                ).fetchone()
            )

    def model_environment(self, source_id: str | None = None) -> dict[str, str] | None:
        """The tenant's model settings; None defers to the process environment."""
        with self._transaction(scoped=False) as db:
            if source_id is None:
                row = db.execute(
                    "SELECT id, models FROM anchor_tenants WHERE id = %s",
                    (self.tenant,),
                ).fetchone()
            else:
                row = self._run(
                    db,
                    f"""SELECT t.id, t.models FROM anchor_sources s
                        JOIN anchor_tenants t ON t.id = s.tenant_id
                        WHERE s.id = %(id)s AND {_scope("s")}""",
                    id=_uuid(source_id),
                ).fetchone()
        row = _required(row)
        if row["models"] is None:
            return None
        return json.loads(self._cipher(row["id"]).decrypt(bytes(row["models"])))

    # Workspace operations, scoped to the bound tenant.

    def connect(self, metadata: dict, ceiling: int = 1) -> dict:
        tenant = self.tenant
        encrypted = self._cipher(tenant).encrypt(metadata["engine_url"].encode())
        with self._transaction() as db:
            self._lock_workspace(db, tenant)
            held = self._run(
                db, f"SELECT count(*) AS n FROM anchor_sources WHERE {_scope()}"
            ).fetchone()["n"]
            if held >= self._source_limit(tenant, ceiling):
                raise StoreError(
                    409, "source_limit", "This workspace reached its source limit."
                )
            return db.execute(
                f"""INSERT INTO anchor_sources (id, tenant_id, host, port, database, credential)
                    VALUES (%s, %s, %s, %s, %s, %s) RETURNING {_SOURCE}""",
                (
                    uuid4(),
                    tenant,
                    metadata["host"],
                    metadata["port"],
                    metadata["database"],
                    encrypted,
                ),
            ).fetchone()

    def sources(self) -> list[dict]:
        with self._transaction() as db:
            return self._run(
                db, f"SELECT {_SOURCE} FROM anchor_sources WHERE {_scope()} ORDER BY id"
            ).fetchall()

    def source(self, id: str) -> dict:
        with self._transaction() as db:
            return _required(
                self._run(
                    db,
                    f"SELECT {_SOURCE} FROM anchor_sources WHERE id = %(id)s AND {_scope()}",
                    id=_uuid(id),
                ).fetchone()
            )

    def credential(self, source_id: str) -> str:
        with self._transaction() as db:
            row = _required(
                self._run(
                    db,
                    f"SELECT credential, tenant_id FROM anchor_sources WHERE id = %(id)s AND {_scope()}",
                    id=_uuid(source_id),
                ).fetchone()
            )
        try:
            return (
                self._cipher(row["tenant_id"])
                .decrypt(bytes(row["credential"]))
                .decode()
            )
        except (InvalidToken, UnicodeError):
            raise StoreError(
                500, "credential_error", "Cannot decrypt source credential."
            ) from None

    def remove(self, id: str) -> None:
        source_id = _uuid(id)
        with self._transaction() as db:
            self._lock_workspace(db, self.tenant)
            if self._run(
                db,
                f"SELECT 1 FROM anchor_jobs WHERE source_id = %(id)s AND status = ANY(%(active)s) AND {_scope()}",
                id=source_id,
                active=list(_ACTIVE),
            ).fetchone():
                raise StoreError(409, "source_busy", "Source has an active build.")
            _required(
                self._run(
                    db,
                    f"DELETE FROM anchor_sources WHERE id = %(id)s AND {_scope()} RETURNING id",
                    id=source_id,
                ).fetchone()
            )

    def enqueue(self, source_id: str, key: str | None = None) -> dict:
        source = _uuid(source_id)
        if key is not None and (
            not key.strip() or len(key.encode()) > 1024 or "\0" in key
        ):
            raise StoreError(400, "invalid_key", "Invalid idempotency key.")
        tenant = self.tenant
        with self._transaction() as db:
            self._lock_workspace(db, tenant)
            if key is not None:
                existing = self._run(
                    db,
                    f"SELECT {_JOB} FROM anchor_jobs WHERE idempotency_key = %(key)s AND {_scope()}",
                    key=key,
                ).fetchone()
                if existing:
                    if existing["source_id"] != str(source):
                        raise StoreError(
                            409, "key_conflict", "Key used for another source."
                        )
                    return existing
            _required(
                self._run(
                    db,
                    f"SELECT id FROM anchor_sources WHERE id = %(id)s AND {_scope()}",
                    id=source,
                ).fetchone()
            )
            if self._run(
                db,
                f"SELECT 1 FROM anchor_jobs WHERE status = ANY(%(active)s) AND {_scope()}",
                active=list(_ACTIVE),
            ).fetchone():
                raise StoreError(409, "build_active", "A build is already active.")
            return db.execute(
                f"""INSERT INTO anchor_jobs (id, tenant_id, source_id, idempotency_key, status)
                    VALUES (%s, %s, %s, %s, 'queued') RETURNING {_JOB}""",
                (uuid4(), tenant, source, key),
            ).fetchone()

    def job(self, id: str) -> dict:
        with self._transaction() as db:
            return _required(
                self._run(
                    db,
                    f"SELECT {_JOB} FROM anchor_jobs WHERE id = %(id)s AND {_scope()}",
                    id=_uuid(id),
                ).fetchone()
            )

    def cancel(self, id: str) -> dict:
        with self._transaction() as db:
            job = self._locked_job(db, id)
            if job["status"] not in _ACTIVE:
                return job
            return db.execute(
                f"UPDATE anchor_jobs SET status = 'cancelled' WHERE id = %s RETURNING {_JOB}",
                (_uuid(id),),
            ).fetchone()

    # Worker operations. Run them on the system store to serve every tenant.

    def recover(self) -> None:
        with self._transaction() as db:
            self._run(
                db,
                f"""UPDATE anchor_jobs SET status = 'failed', error = 'Build interrupted.'
                    WHERE status IN ('ingesting', 'compiling', 'validating') AND {_scope()}""",
            )

    def claim(self) -> dict | None:
        """Oldest queued build first, so one busy tenant cannot starve the others."""
        with self._transaction() as db:
            return self._run(
                db,
                f"""UPDATE anchor_jobs SET status = 'ingesting' WHERE id = (
                        SELECT id FROM anchor_jobs WHERE status = 'queued' AND {_scope()}
                        ORDER BY created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
                    ) RETURNING {_JOB}""",
            ).fetchone()

    def advance(self, id: str, status: str) -> dict:
        with self._transaction() as db:
            job = self._locked_job(db, id)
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
            self._run(
                db,
                f"""UPDATE anchor_jobs SET status = 'failed', error = %(error)s
                    WHERE id = %(id)s AND status = ANY(%(active)s) AND {_scope()}""",
                error=error,
                id=_uuid(id),
                active=list(_ACTIVE),
            )

    def publish(self, id: str, native: bytes) -> dict:
        digest = sha256(native).hexdigest()
        job_id = _uuid(id)
        with self._transaction() as db:
            tenant = _required(
                self._run(
                    db,
                    f"SELECT tenant_id FROM anchor_jobs WHERE id = %(id)s AND {_scope()}",
                    id=job_id,
                ).fetchone()
            )["tenant_id"]
            self._lock_workspace(db, tenant)
            _expect(self._locked_job(db, id), "ready")
            db.execute(
                "INSERT INTO anchor_snapshots (job_id, tenant_id, native) VALUES (%s, %s, %s)",
                (job_id, tenant, native),
            )
            job = db.execute(
                f"""UPDATE anchor_jobs SET status = 'ready', digest = %s
                    WHERE id = %s RETURNING {_JOB}""",
                (digest, job_id),
            ).fetchone()
            db.execute(
                """INSERT INTO anchor_published (tenant_id, source_id, job_id)
                   VALUES (%s, %s, %s)
                   ON CONFLICT (tenant_id, source_id) DO UPDATE SET job_id = excluded.job_id""",
                (tenant, job["source_id"], job_id),
            )
            return job

    def published(self, source_id: str | None = None) -> list[dict]:
        """The builds being served, newest first; one source when named."""
        with self._transaction() as db:
            return self._run(
                db,
                f"""SELECT {_JOB_OF_J} FROM anchor_published p JOIN anchor_jobs j ON j.id = p.job_id
                    WHERE {_scope("p")} AND (%(source)s::uuid IS NULL OR p.source_id = %(source)s)
                    ORDER BY j.created_at DESC, j.id""",
                source=_uuid(source_id) if source_id else None,
            ).fetchall()

    def current(self, source_id: str | None = None) -> dict | None:
        """The build to serve. Without a source, only an unambiguous workspace answers."""
        builds = self.published(source_id)
        if len(builds) > 1:
            raise StoreError(409, "source_required", "Choose a source.")
        return builds[0] if builds else None

    def export(self, digest: str | None = None, source_id: str | None = None) -> bytes:
        if digest is None:
            digest = _required(self.current(source_id))["digest"]
        with self._transaction() as db:
            row = _required(
                self._run(
                    db,
                    f"""SELECT native, digest FROM anchor_snapshots s JOIN anchor_jobs j ON j.id = s.job_id
                        WHERE {_scope("j")}
                          AND j.digest = %(digest)s
                        LIMIT 1""",
                    digest=digest,
                ).fetchone()
            )
        if sha256(bytes(row["native"])).hexdigest() != row["digest"]:
            raise StoreError(
                500, "snapshot_corrupt", "Snapshot integrity check failed."
            )
        return bytes(row["native"])
