"""Resolve a bearer token to the store of the workspace it belongs to."""

from __future__ import annotations

import secrets
from typing import Protocol

from .store import Store


class Tenancy(Protocol):
    def resolve(self, token: str) -> Store | None: ...


class SingleTenant:
    """One workspace guarded by the process-wide key."""

    def __init__(self, store: Store, key: str):
        if not key.startswith("anchor_") or len(key) < 32:
            raise RuntimeError("Missing or malformed workspace key.")
        self._store = store
        self._key = key.encode()

    def resolve(self, token: str) -> Store | None:
        return self._store if secrets.compare_digest(token.encode(), self._key) else None


class MultiTenant:
    """Many workspaces in one deployment. Each tenant's key is stored as a digest."""

    def __init__(self, store: Store):
        self._system = store.system()

    def resolve(self, token: str) -> Store | None:
        tenant = self._system.tenants.for_key(token)
        return self._system.scoped(tenant) if tenant else None


def same_secret(presented: str, expected: str) -> bool:
    return secrets.compare_digest(presented.encode(), expected.encode())
