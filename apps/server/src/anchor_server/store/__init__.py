"""Transactional state for the tenants of one Anchor deployment, in PostgreSQL."""

from __future__ import annotations

from uuid import UUID

from .core import DEFAULT_TENANT, Database
from .documents import Documents
from .jobs import Jobs
from .schema import migrate
from .sources import Sources
from .tenants import Tenants

__all__ = ["DEFAULT_TENANT", "Store"]


class Store:
    """Repositories bound to one tenant, or to every tenant for the system store."""

    def __init__(
        self,
        dsn: str,
        key: bytes,
        *,
        tenant: UUID | None = DEFAULT_TENANT,
        role: str | None = None,
        pool_size: int = 10,
        _database: Database | None = None,
    ):
        self.database = _database or Database(
            dsn, key, tenant=tenant, role=role, pool_size=pool_size
        )
        self.tenants = Tenants(self.database)
        self.sources = Sources(self.database)
        self.documents = Documents(self.database)
        self.jobs = Jobs(self.database)

    @property
    def tenant(self) -> UUID:
        return self.database.tenant

    def scoped(self, tenant: UUID) -> Store:
        """The store of one tenant, sharing this store's connections."""
        return Store("", b"", _database=self.database.bound(tenant))

    def system(self) -> Store:
        """The store that sees every tenant: for workers and administration."""
        return Store("", b"", _database=self.database.bound(None))

    def migrate(self) -> list[str]:
        return migrate(self.database)

    def close(self) -> None:
        self.database.close()
