"""Helpers for tests that run the server against an embedded PostgreSQL."""

from __future__ import annotations

import secrets

import psycopg
from cryptography.fernet import Fernet

from anchor_server.runtime import Runtime
from anchor_server.settings import Settings
from anchor_server.store import Store

KEY = "anchor_" + secrets.token_hex(32)
ADMIN = "admin_" + secrets.token_hex(32)
ROLE = "anchor_app"
RESET = """
DELETE FROM anchor_jobs;
DELETE FROM anchor_sources;
DELETE FROM anchor_documents;
DELETE FROM anchor_tenants WHERE key_digest IS NOT NULL;
UPDATE anchor_tenants SET models = NULL;
"""


def make_runtime(dsn: str, **overrides: object) -> Runtime:
    settings = Settings(
        dsn=dsn, encryption_key=Fernet.generate_key(), **{"api_key": KEY, **overrides}
    )
    store = Store(dsn, settings.encryption_key, role=settings.app_role)
    store.migrate()
    with psycopg.connect(dsn) as db:
        db.execute(RESET)
    return Runtime(settings, store, env={})
