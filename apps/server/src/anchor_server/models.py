"""Which model provider a workspace uses.

A workspace that stored its own settings uses exactly those and never falls back
to the operator's credentials. A workspace without settings uses the server's
environment (``ANCHOR_LLM_*`` and ``ANCHOR_EMBEDDING_*``). Without either, the
server still catalogs, builds deterministically and searches lexically.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Mapping
from hashlib import sha256
from typing import Any, Literal
from urllib.parse import urlsplit

from anchor_engine import ConfigurationError, Models, ModelSettings

from .errors import ApiError
from .settings import Settings
from .store import Store

_CACHED_CLIENTS = 32


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}".lower()


class ModelResolver:
    def __init__(self, settings: Settings, env: Mapping[str, str]):
        self._settings = settings
        # Parsed once: a malformed server configuration must stop startup, not a request.
        self._defaults = ModelSettings.from_env(env)
        self._clients: OrderedDict[str, Models] = OrderedDict()
        self._lock = threading.Lock()

    def close(self) -> None:
        with self._lock:
            for models in self._clients.values():
                models.close()
            self._clients.clear()

    def check(self, candidate: ModelSettings) -> None:
        """Refuse custom endpoints the operator has not allowed.

        A workspace-supplied ``base_url`` makes this server open connections to an
        address the caller chose. That is only acceptable for endpoints the operator
        listed in ``ANCHOR_MODEL_ENDPOINTS`` (or ``*`` in a single trusted workspace).
        """
        allowed = self._settings.model_endpoints
        if "*" in allowed:
            return
        for endpoint in candidate.endpoints():
            if _origin(endpoint) not in allowed and endpoint.lower() not in allowed:
                raise ApiError(
                    403, "endpoint_not_allowed", "This model endpoint is not allowed here."
                )

    def stored(self, store: Store) -> ModelSettings | None:
        raw = store.tenants.models()
        if raw is None:
            return None
        try:
            return ModelSettings.load_secret(raw)
        except (ConfigurationError, ValueError):
            raise ApiError(
                409,
                "models_outdated",
                "Stored model settings are from an earlier release. Configure models again.",
            ) from None

    def settings_for(self, store: Store) -> tuple[ModelSettings, Literal["workspace", "server"]]:
        own = self.stored(store)
        if own is not None:
            return own, "workspace"
        return self._defaults, "server"

    def describe(self, store: Store) -> dict[str, Any]:
        settings, origin = self.settings_for(store)
        view = settings.describe()
        configured = view["chat"] is not None or view["embedding"] is not None
        return {**view, "source": origin if configured else "none"}

    def models_for(self, store: Store) -> Models:
        """Live clients for a workspace. Cached by settings, so connections are reused."""
        settings, _ = self.settings_for(store)
        key = sha256(settings.dump_secret()).hexdigest()
        with self._lock:
            models = self._clients.get(key)
            if models is not None:
                self._clients.move_to_end(key)
                return models
            models = settings.build()
            self._clients[key] = models
            # Evicted clients are left to the garbage collector: a request may still hold one.
            while len(self._clients) > _CACHED_CLIENTS:
                self._clients.popitem(last=False)
            return models
