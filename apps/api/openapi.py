"""Run python -m apps.api.openapi to regenerate the versioned public schema."""

import secrets

from cryptography.fernet import Fernet

from .contract import API_SPEC, serialize
from .engine import Engine
from .main import create_app
from .store import Store


def schema() -> str:
    # Schema construction never enters the app lifespan or opens a database.
    store = Store("", Fernet.generate_key())
    app = create_app(
        store,
        "anchor_local_" + secrets.token_urlsafe(),
        Engine(store, ""),
        worker=False,
    )
    return serialize(app)


if __name__ == "__main__":
    API_SPEC.write_text(schema(), encoding="utf-8", newline="\n")
