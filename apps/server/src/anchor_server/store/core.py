"""Connections, tenant scoping and encryption shared by every repository.

A :class:`Database` is bound to one tenant and can only see that tenant's rows:
each transaction sets ``app.tenant_id`` (which row-level security policies read)
and every statement also filters on it explicitly. The unbound *system* database
belongs to the worker and to tenant administration.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID

import psycopg
from cryptography.fernet import Fernet, InvalidToken
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from ..errors import ApiError, not_found

DEFAULT_TENANT = UUID(int=0)
Connection = psycopg.Connection[dict[str, Any]]


def as_uuid(value: str | UUID) -> UUID:
    """Parse an identifier from a URL. An invalid id is simply not found."""
    if isinstance(value, UUID):
        return value
    try:
        return UUID(value)
    except (ValueError, AttributeError, TypeError):
        raise not_found() from None


def required(row: dict[str, Any] | None) -> dict[str, Any]:
    if row is None:
        raise not_found()
    return row


def scope(alias: str = "") -> str:
    """SQL that restricts a statement to the bound tenant; the system store sees all."""
    column = f"{alias}.tenant_id" if alias else "tenant_id"
    return f"(%(tenant)s::uuid IS NULL OR {column} = %(tenant)s)"


class _Pool:
    """A connection pool that opens on first use, so building an app needs no database."""

    def __init__(self, dsn: str, size: int):
        self._dsn = dsn
        self._size = size
        self._pool: ConnectionPool[Connection] | None = None
        self._lock = threading.Lock()

    def get(self) -> ConnectionPool[Connection]:
        with self._lock:
            if self._pool is None:
                self._pool = ConnectionPool(
                    self._dsn,
                    min_size=1,
                    max_size=self._size,
                    kwargs={"row_factory": dict_row},
                    timeout=10,
                    open=False,
                )
                self._pool.open(wait=False)
            return self._pool

    def close(self) -> None:
        with self._lock:
            if self._pool is not None:
                self._pool.close()
                self._pool = None


class Database:
    def __init__(
        self,
        dsn: str,
        key: bytes,
        *,
        tenant: UUID | None = DEFAULT_TENANT,
        role: str | None = None,
        pool_size: int = 10,
        _pool: _Pool | None = None,
    ):
        """``role`` is a non-owner database role. Switching to it makes the row-level
        security policies binding, as a second barrier behind the explicit filters."""
        self._key = key
        self._master = Fernet(key)
        self._tenant = tenant
        self.role = role
        self._pool = _pool or _Pool(dsn, pool_size)

    def bound(self, tenant: UUID | None) -> Database:
        """The same database seen as ``tenant`` (``None`` for the system view)."""
        return Database("", self._key, tenant=tenant, role=self.role, _pool=self._pool)

    def close(self) -> None:
        self._pool.close()

    @property
    def tenant(self) -> UUID:
        if self._tenant is None:
            raise ApiError(500, "tenant_required", "Operation needs a tenant.")
        return self._tenant

    @property
    def is_system(self) -> bool:
        return self._tenant is None

    @contextmanager
    def transaction(self, *, scoped: bool = True) -> Iterator[Connection]:
        """One transaction. Any driver error becomes a 503 without its diagnostics."""
        try:
            with self._pool.get().connection() as db:
                if scoped and self._tenant is not None:
                    db.execute("SELECT set_config('app.tenant_id', %s, true)", (str(self._tenant),))
                    if self.role:
                        db.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(self.role)))
                yield db
        except (psycopg.Error, PoolTimeout):
            raise ApiError(503, "store_unavailable", "Workspace unavailable.") from None

    def run(self, db: Connection, statement: str, **params: Any) -> psycopg.Cursor[dict[str, Any]]:
        """Execute a statement that uses :func:`scope` with the bound tenant filled in."""
        return db.execute(statement, {"tenant": self._tenant, **params})

    def lock_workspace(self, db: Connection, tenant: UUID) -> None:
        """Serialize admission, deletion and publication within one tenant."""
        if not db.execute(
            "SELECT 1 FROM anchor_workspace WHERE tenant_id = %s FOR UPDATE", (tenant,)
        ).fetchone():
            raise ApiError(503, "missing_workspace", "Workspace is not initialized.")

    def cipher(self, tenant: UUID) -> Fernet:
        """The tenant's data key, unwrapped with the server key."""
        with self.transaction(scoped=False) as db:
            row = required(
                db.execute(
                    "SELECT data_key FROM anchor_tenants WHERE id = %s", (tenant,)
                ).fetchone()
            )
        if row["data_key"] is None:
            return self._master
        return Fernet(self._master.decrypt(bytes(row["data_key"])))

    def seal(self, tenant: UUID, data: bytes) -> bytes:
        return self.cipher(tenant).encrypt(data)

    def unseal(self, tenant: UUID, token: bytes) -> bytes:
        try:
            return self.cipher(tenant).decrypt(bytes(token))
        except InvalidToken:
            raise ApiError(500, "decryption_failed", "Cannot decrypt stored data.") from None

    def wrap_new_key(self) -> bytes:
        return self._master.encrypt(Fernet.generate_key())
