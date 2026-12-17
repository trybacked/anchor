"""Resolve a bearer token to the workspace store of the tenant it belongs to."""

import secrets
from typing import Protocol

from .store import Store


class Tenancy(Protocol):
    def resolve(self, token: str) -> Store | None: ...


class SingleTenant:
    """One workspace guarded by the process-wide key."""

    def __init__(self, store: Store, key: str):
        if not key.startswith("anchor_") or len(key) < 32:
            raise RuntimeError("Missing workspace key")
        self._store = store
        self._key = key.encode()

    def resolve(self, token: str) -> Store | None:
        return (
            self._store if secrets.compare_digest(token.encode(), self._key) else None
        )


class MultiTenant:
    """Many workspaces in one deployment; each tenant has its own key stored as a digest."""

    def __init__(self, store: Store):
        self._system = store.system()

    def resolve(self, token: str) -> Store | None:
        tenant = self._system.tenant_for_key(token)
        return self._system.scoped(tenant) if tenant else None
