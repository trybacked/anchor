"""Tenants: keys, source allowlists and model settings."""

from __future__ import annotations

import secrets
from hashlib import sha256
from uuid import UUID, uuid4

from ..errors import ApiError
from .core import Database, as_uuid, required, scope

ACTIVE = ("queued", "ingesting", "compiling", "validating")


def key_digest(key: str) -> str:
    return sha256(key.encode()).hexdigest()


def new_api_key() -> str:
    return "anchor_" + secrets.token_hex(32)


class Tenants:
    def __init__(self, database: Database):
        self._db = database

    # Administration. Call these on the system store only.

    def create(
        self, name: str, allowed_sources: list[str], id: UUID | None = None
    ) -> dict[str, str]:
        """Create a tenant and return its key once.

        Naming the tenant makes the call repeatable: a known tenant keeps its data
        and gets a fresh key and the new allowlist.
        """
        tenant, api_key = id or uuid4(), new_api_key()
        with self._db.transaction(scoped=False) as db:
            created = db.execute(
                """INSERT INTO anchor_tenants (id, name, key_digest, data_key, allowed_sources)
                   VALUES (%s, %s, %s, %s, %s)
                   ON CONFLICT (id) DO UPDATE SET key_digest = excluded.key_digest,
                       allowed_sources = excluded.allowed_sources
                       WHERE anchor_tenants.key_digest IS NOT NULL
                   RETURNING id""",
                (
                    tenant,
                    name,
                    key_digest(api_key),
                    self._db.wrap_new_key(),
                    [source.lower() for source in allowed_sources],
                ),
            ).fetchone()
            if not created:
                raise ApiError(409, "reserved_tenant", "Tenant id is reserved.")
            db.execute(
                "INSERT INTO anchor_workspace (tenant_id) VALUES (%s) ON CONFLICT DO NOTHING",
                (tenant,),
            )
        return {"id": str(tenant), "name": name, "api_key": api_key}

    def for_key(self, key: str) -> UUID | None:
        with self._db.transaction(scoped=False) as db:
            row = db.execute(
                "SELECT id FROM anchor_tenants WHERE key_digest = %s", (key_digest(key),)
            ).fetchone()
        return row["id"] if row else None

    def rotate_key(self, id: str) -> str:
        api_key = new_api_key()
        with self._db.transaction(scoped=False) as db:
            required(
                db.execute(
                    "UPDATE anchor_tenants SET key_digest = %s "
                    "WHERE id = %s AND key_digest IS NOT NULL RETURNING id",
                    (key_digest(api_key), as_uuid(id)),
                ).fetchone()
            )
        return api_key

    def set_allowed_sources(self, id: str, allowed_sources: list[str]) -> None:
        with self._db.transaction(scoped=False) as db:
            required(
                db.execute(
                    "UPDATE anchor_tenants SET allowed_sources = %s "
                    "WHERE id = %s AND key_digest IS NOT NULL RETURNING id",
                    ([source.lower() for source in allowed_sources], as_uuid(id)),
                ).fetchone()
            )

    def delete(self, id: str) -> None:
        tenant = as_uuid(id)
        with self._db.transaction(scoped=False) as db:
            required(
                db.execute(
                    "SELECT 1 FROM anchor_workspace WHERE tenant_id = %s FOR UPDATE", (tenant,)
                ).fetchone()
            )
            if db.execute(
                "SELECT 1 FROM anchor_jobs WHERE tenant_id = %s AND status = ANY(%s)",
                (tenant, list(ACTIVE)),
            ).fetchone():
                raise ApiError(409, "build_active", "Tenant has an active build.")
            required(
                db.execute(
                    "DELETE FROM anchor_tenants WHERE id = %s AND key_digest IS NOT NULL RETURNING id",
                    (tenant,),
                ).fetchone()
            )

    # Settings of the bound tenant, or of the tenant that owns a source.

    def _tenant_of(self, source_id: str | None) -> UUID:
        if source_id is None:
            return self._db.tenant
        with self._db.transaction(scoped=False) as db:
            row = self._db.run(
                db,
                f"SELECT tenant_id FROM anchor_sources WHERE id = %(id)s AND {scope()}",
                id=as_uuid(source_id),
            ).fetchone()
        tenant: UUID = required(row)["tenant_id"]
        return tenant

    def allowed_sources(self, source_id: str | None = None) -> list[str] | None:
        """The tenant's allowlist. ``None`` defers to the deployment-wide setting."""
        tenant = self._tenant_of(source_id)
        with self._db.transaction(scoped=False) as db:
            row = db.execute(
                "SELECT allowed_sources FROM anchor_tenants WHERE id = %s", (tenant,)
            ).fetchone()
        allowed: list[str] | None = required(row)["allowed_sources"]
        return allowed

    def models(self, tenant: UUID | None = None) -> bytes | None:
        """The tenant's stored model settings, decrypted. ``None`` when it has none."""
        tenant = tenant or self._db.tenant
        with self._db.transaction(scoped=False) as db:
            row = required(
                db.execute("SELECT models FROM anchor_tenants WHERE id = %s", (tenant,)).fetchone()
            )
        if row["models"] is None:
            return None
        return self._db.unseal(tenant, row["models"])

    def set_models(self, settings: bytes | None, tenant: UUID | str | None = None) -> None:
        """Store (or clear, with ``None``) model settings, encrypted with the tenant key."""
        target = as_uuid(tenant) if tenant is not None else self._db.tenant
        sealed = None if settings is None else self._db.seal(target, settings)
        with self._db.transaction(scoped=False) as db:
            required(
                db.execute(
                    "UPDATE anchor_tenants SET models = %s WHERE id = %s RETURNING id",
                    (sealed, target),
                ).fetchone()
            )
