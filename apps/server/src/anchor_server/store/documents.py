"""Uploaded documents. Content is stored encrypted with the tenant's data key."""

from __future__ import annotations

from collections.abc import Sequence
from hashlib import sha256
from typing import Any
from uuid import uuid4

from ..errors import ApiError
from .core import Database, as_uuid, required, scope

# The repository has a method called ``list``, which hides the builtin inside the class.
Rows = list[dict[str, Any]]
Ids = list[str]

_DOCUMENT = "id::text, name, media_type, bytes, sha256, pages, created_at"


class Documents:
    def __init__(self, database: Database):
        self._db = database

    def add(
        self,
        *,
        name: str,
        media_type: str,
        data: bytes,
        pages: int | None,
        limit: int,
    ) -> tuple[dict[str, Any], bool]:
        """Store a document. Returns it and whether it is new.

        Uploading the same bytes twice returns the existing document, so retries
        and repeated syncs never create duplicates.
        """
        tenant = self._db.tenant
        digest = sha256(data).hexdigest()
        content = self._db.seal(tenant, data)
        with self._db.transaction() as db:
            self._db.lock_workspace(db, tenant)
            existing = self._db.run(
                db,
                f"SELECT {_DOCUMENT} FROM anchor_documents WHERE sha256 = %(sha)s AND {scope()}",
                sha=digest,
            ).fetchone()
            if existing:
                return existing, False
            count = required(
                self._db.run(
                    db, f"SELECT count(*) AS n FROM anchor_documents WHERE {scope()}"
                ).fetchone()
            )["n"]
            if count >= limit:
                raise ApiError(409, "document_limit", "This workspace has too many documents.")
            created = db.execute(
                f"""INSERT INTO anchor_documents
                        (id, tenant_id, name, media_type, bytes, sha256, pages, content)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING {_DOCUMENT}""",
                (uuid4(), tenant, name, media_type, len(data), digest, pages, content),
            ).fetchone()
            return required(created), True

    def list(self) -> Rows:
        with self._db.transaction() as db:
            return self._db.run(
                db,
                f"SELECT {_DOCUMENT} FROM anchor_documents WHERE {scope()} ORDER BY created_at, id",
            ).fetchall()

    def get(self, id: str) -> dict[str, Any]:
        with self._db.transaction() as db:
            return required(
                self._db.run(
                    db,
                    f"SELECT {_DOCUMENT} FROM anchor_documents WHERE id = %(id)s AND {scope()}",
                    id=as_uuid(id),
                ).fetchone()
            )

    def existing(self, ids: Sequence[str]) -> Ids:
        """The subset of ``ids`` that exist, in the given order."""
        wanted = [as_uuid(id) for id in ids]
        with self._db.transaction() as db:
            rows = self._db.run(
                db,
                f"SELECT id::text FROM anchor_documents WHERE id = ANY(%(ids)s) AND {scope()}",
                ids=wanted,
            ).fetchall()
        found = {row["id"] for row in rows}
        return [str(id) for id in wanted if str(id) in found]

    def contents(self, ids: Sequence[str]) -> Rows:
        """Documents with decrypted ``data``. Ids that no longer exist are skipped."""
        with self._db.transaction() as db:
            rows = self._db.run(
                db,
                "SELECT id::text, tenant_id, name, media_type, content FROM anchor_documents "
                f"WHERE id = ANY(%(ids)s) AND {scope()} ORDER BY created_at, id",
                ids=[as_uuid(id) for id in ids],
            ).fetchall()
        return [
            {
                "id": row["id"],
                "name": row["name"],
                "media_type": row["media_type"],
                "data": self._db.unseal(row["tenant_id"], row["content"]),
            }
            for row in rows
        ]

    def remove(self, id: str) -> None:
        """Delete a document. Ontologies already published from it are unaffected."""
        with self._db.transaction() as db:
            required(
                self._db.run(
                    db,
                    f"DELETE FROM anchor_documents WHERE id = %(id)s AND {scope()} RETURNING id",
                    id=as_uuid(id),
                ).fetchone()
            )
