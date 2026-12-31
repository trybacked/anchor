"""A real PostgreSQL control plane with scripted models and a local source."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from anchor_engine import Models, PostgresSource
from anchor_engine.testing import HashingEmbedder, ScriptedChat
from anchor_server import source_admission
from anchor_server.app import create_app
from anchor_server.runtime import Runtime
from support.server import KEY, make_runtime
from support.store import store_responder


@pytest.fixture
def runtime(postgres: str) -> Iterator[Runtime]:
    runtime = make_runtime(postgres)
    try:
        yield runtime
    finally:
        runtime.close()


@pytest.fixture
def client(runtime: Runtime) -> Iterator[TestClient]:
    with TestClient(create_app(runtime, worker=False)) as client:
        client.headers["Authorization"] = "Bearer " + KEY
        yield client


@pytest.fixture
def admitted(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Accept any source URL at registration, recording the allowlist that applied."""
    seen: list[object] = []

    def validate(url: str, allowed: object = None) -> dict[str, object]:
        seen.append(allowed)
        return {"host": "demo", "port": 5432, "database": "store", "engine_url": url}

    monkeypatch.setattr(source_admission, "validate", validate)
    return seen


@pytest.fixture
def scripted(runtime: Runtime, store_url: str, monkeypatch: pytest.MonkeyPatch) -> ScriptedChat:
    """Give every workspace a scripted model and the synthetic store as its source."""
    chat = ScriptedChat(store_responder("public"))
    models = Models(chat=chat, embedder=HashingEmbedder())
    monkeypatch.setattr(runtime.resolver, "models_for", lambda store: models)
    monkeypatch.setattr(
        runtime, "open_source", lambda store, source_id: PostgresSource(store_url, name="store")
    )
    return chat
