"""Compose file mounts or PaaS env (e.g. Railway Postgres + variables)."""

import os
from pathlib import Path
from urllib.parse import unquote, urlparse

from cryptography.fernet import Fernet
from psycopg.conninfo import make_conninfo

_FERNET_HELP = (
    "ANCHOR_ENCRYPTION_KEY must be a Fernet key (44 characters, url-safe base64). "
    'Generate with: python -c "from cryptography.fernet import Fernet; '
    'print(Fernet.generate_key().decode())"'
)

_POSTGRES_HELP = (
    "Set DATABASE_URL, or POSTGRES_HOST with POSTGRES_USER and POSTGRES_DB "
    "(Railway: link the Postgres plugin or set PGHOST/PGUSER/PGDATABASE)."
)


def _postgres_fields() -> dict[str, str]:
    url = (
        os.getenv("DATABASE_URL")
        or os.getenv("DATABASE_PRIVATE_URL")
        or os.getenv("DATABASE_PUBLIC_URL")
        or os.getenv("POSTGRES_URL")
    )
    if url:
        parsed = urlparse(url)
        if parsed.scheme not in ("postgres", "postgresql") or not parsed.hostname:
            raise RuntimeError("DATABASE_URL must be a postgres URL.")
        return {
            "host": parsed.hostname,
            "port": str(parsed.port or 5432),
            "user": unquote(parsed.username or ""),
            "dbname": unquote(parsed.path.lstrip("/") or ""),
            "password": unquote(parsed.password or ""),
        }

    fields = {
        "host": os.getenv("POSTGRES_HOST") or os.getenv("PGHOST"),
        "port": os.getenv("POSTGRES_PORT") or os.getenv("PGPORT") or "5432",
        "user": os.getenv("POSTGRES_USER") or os.getenv("PGUSER"),
        "dbname": os.getenv("POSTGRES_DB") or os.getenv("PGDATABASE"),
        "password": os.getenv("POSTGRES_PASSWORD") or os.getenv("PGPASSWORD") or "",
    }
    if not fields["host"] or not fields["user"] or not fields["dbname"]:
        raise RuntimeError(_POSTGRES_HELP)
    return fields


def _optional_file(root: Path, name: str) -> str | None:
    path = root / name
    if path.is_file():
        return path.read_text().strip()
    return None


def workspace_dsn(root: Path) -> str:
    fields = _postgres_fields()
    password = _optional_file(root, "db_password") or fields["password"]
    if not password:
        raise RuntimeError(
            "Set POSTGRES_PASSWORD or PGPASSWORD, or mount db_password under "
            f"ANCHOR_SECRETS_DIR ({root})."
        )
    return make_conninfo(
        host=fields["host"],
        port=fields["port"],
        user=fields["user"],
        dbname=fields["dbname"],
        password=password,
        connect_timeout=5,
    )


def _validate_fernet(raw: bytes) -> bytes:
    try:
        Fernet(raw)
    except ValueError as exc:
        raise RuntimeError(_FERNET_HELP) from exc
    return raw


def workspace_secrets(
    root: Path, *, require_api_key: bool = True
) -> tuple[bytes, str | None]:
    key_path = root / "encryption_key"
    if key_path.is_file():
        encryption_key = _validate_fernet(key_path.read_bytes().strip())
    else:
        text = os.getenv("ANCHOR_ENCRYPTION_KEY")
        if not text:
            raise RuntimeError(
                f"Set ANCHOR_ENCRYPTION_KEY or mount {key_path} under ANCHOR_SECRETS_DIR."
            )
        encryption_key = _validate_fernet(text.strip().encode("ascii"))

    api_key = _optional_file(root, "api_key") or os.getenv("ANCHOR_API_KEY")
    if not api_key and not require_api_key:
        return encryption_key, None
    if not api_key:
        raise RuntimeError(
            f"Set ANCHOR_API_KEY or mount {root / 'api_key'} under ANCHOR_SECRETS_DIR."
        )
    return encryption_key, api_key.strip()
