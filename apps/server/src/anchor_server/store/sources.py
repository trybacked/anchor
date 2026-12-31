"""Registered database sources. Connection URLs are stored encrypted."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from ..errors import ApiError
from .core import Database, as_uuid, required, scope
from .tenants import ACTIVE

_SOURCE = "id::text, host, port, database, 'connected' AS status"


class Sources:
    def __init__(self, database: Database):
        self._db = database

    def add(self, metadata: dict[str, Any], *, single: bool = False) -> dict[str, Any]:
        """Register a validated source. ``single`` allows one source per workspace."""
        tenant = self._db.tenant
        credential = self._db.seal(tenant, metadata["engine_url"].encode())
        with self._db.transaction() as db:
            self._db.lock_workspace(db, tenant)
            if (
                single
                and self._db.run(db, f"SELECT 1 FROM anchor_sources WHERE {scope()}").fetchone()
            ):
                raise ApiError(409, "source_exists", "This workspace already has a source.")
            return required(
                db.execute(
                    f"""INSERT INTO anchor_sources (id, tenant_id, host, port, database, credential)
                        VALUES (%s, %s, %s, %s, %s, %s) RETURNING {_SOURCE}""",
                    (
                        uuid4(),
                        tenant,
                        metadata["host"],
                        metadata["port"],
                        metadata["database"],
                        credential,
                    ),
                ).fetchone()
            )

    def list(self) -> list[dict[str, Any]]:
        with self._db.transaction() as db:
            return self._db.run(
                db, f"SELECT {_SOURCE} FROM anchor_sources WHERE {scope()} ORDER BY id"
            ).fetchall()

    def get(self, id: str) -> dict[str, Any]:
        with self._db.transaction() as db:
            return required(
                self._db.run(
                    db,
                    f"SELECT {_SOURCE} FROM anchor_sources WHERE id = %(id)s AND {scope()}",
                    id=as_uuid(id),
                ).fetchone()
            )

    def credential(self, id: str) -> str:
        """The decrypted connection URL. Never log or return it."""
        with self._db.transaction() as db:
            row = required(
                self._db.run(
                    db,
                    "SELECT credential, tenant_id FROM anchor_sources "
                    f"WHERE id = %(id)s AND {scope()}",
                    id=as_uuid(id),
                ).fetchone()
            )
        try:
            return self._db.unseal(row["tenant_id"], row["credential"]).decode()
        except (ApiError, UnicodeError):
            raise ApiError(500, "credential_error", "Cannot decrypt source credential.") from None

    def remove(self, id: str) -> None:
        """Delete a source with its builds and snapshots. Refused during a build."""
        source_id = as_uuid(id)
        with self._db.transaction() as db:
            self._db.lock_workspace(db, self._db.tenant)
            if self._db.run(
                db,
                "SELECT 1 FROM anchor_jobs WHERE source_id = %(id)s "
                f"AND status = ANY(%(active)s) AND {scope()}",
                id=source_id,
                active=list(ACTIVE),
            ).fetchone():
                raise ApiError(409, "source_busy", "Source has an active build.")
            required(
                self._db.run(
                    db,
                    f"DELETE FROM anchor_sources WHERE id = %(id)s AND {scope()} RETURNING id",
                    id=source_id,
                ).fetchone()
            )
