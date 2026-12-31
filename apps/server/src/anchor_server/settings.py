"""Server configuration, read once at startup.

Secrets come from files under ``ANCHOR_SECRETS_DIR`` (Docker Compose) or from the
environment (platforms such as Railway). Every numeric limit is validated here so
that a bad value stops the process at startup instead of failing a request later.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
from cryptography.fernet import Fernet
from psycopg.conninfo import conninfo_to_dict, make_conninfo

_FERNET_HELP = (
    "ANCHOR_ENCRYPTION_KEY must be a Fernet key (44 characters, url-safe base64). "
    'Generate one with: python -c "from cryptography.fernet import Fernet; '
    'print(Fernet.generate_key().decode())"'
)
_POSTGRES_HELP = (
    "Set DATABASE_URL, or POSTGRES_HOST with POSTGRES_USER and POSTGRES_DB "
    "(PGHOST, PGUSER and PGDATABASE are also read)."
)
_DATABASE_URLS = ("DATABASE_URL", "DATABASE_PRIVATE_URL", "DATABASE_PUBLIC_URL", "POSTGRES_URL")


def limit(env: Mapping[str, str], name: str, default: int, maximum: int, minimum: int = 1) -> int:
    """An integer setting within bounds. The error never echoes the offending value."""
    raw = env.get(name, str(default))
    if raw.isascii() and raw.isdecimal() and len(raw) <= len(str(maximum)):
        value = int(raw)
        if minimum <= value <= maximum:
            return value
    raise ValueError(f"{name} must be an integer from {minimum} to {maximum}.")


def flag(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    if raw in ("true", "false"):
        return raw == "true"
    raise ValueError(f"{name} must be true or false.")


def _postgres_fields(env: Mapping[str, str]) -> dict[str, str]:
    """Connection parameters of the metadata database, before secrets are applied."""
    url = next((env[name] for name in _DATABASE_URLS if env.get(name)), None)
    if url:
        if not url.startswith(("postgres://", "postgresql://")):
            raise RuntimeError("DATABASE_URL must be a postgres URL.")
        try:
            # libpq parses the URL, so sslmode and every other option is honoured.
            fields = {name: str(value) for name, value in conninfo_to_dict(url).items()}
        except psycopg.Error:
            raise RuntimeError("DATABASE_URL must be a postgres URL.") from None
        if not fields.get("host"):
            raise RuntimeError("DATABASE_URL must be a postgres URL.")
        return fields
    fields = {
        "host": env.get("POSTGRES_HOST") or env.get("PGHOST") or "",
        "port": env.get("POSTGRES_PORT") or env.get("PGPORT") or "5432",
        "user": env.get("POSTGRES_USER") or env.get("PGUSER") or "",
        "dbname": env.get("POSTGRES_DB") or env.get("PGDATABASE") or "",
        "password": env.get("POSTGRES_PASSWORD") or env.get("PGPASSWORD") or "",
    }
    if not fields["host"] or not fields["user"] or not fields["dbname"]:
        raise RuntimeError(_POSTGRES_HELP)
    return fields


def _secret_file(root: Path, name: str) -> str | None:
    path = root / name
    return path.read_text().strip() if path.is_file() else None


def metadata_dsn(env: Mapping[str, str], secrets: Path) -> str:
    """Connection string of the metadata database."""
    fields = _postgres_fields(env)
    password = _secret_file(secrets, "db_password") or fields.get("password")
    # A Unix socket authenticates the operating-system user and needs no password.
    local_socket = fields["host"].startswith("/")
    if not password and not local_socket:
        raise RuntimeError(
            "Set POSTGRES_PASSWORD or PGPASSWORD, or mount db_password under "
            f"ANCHOR_SECRETS_DIR ({secrets})."
        )
    if password:
        fields["password"] = password
    fields.setdefault("connect_timeout", "5")
    return make_conninfo(**fields)


def encryption_key(env: Mapping[str, str], secrets: Path) -> bytes:
    raw = _secret_file(secrets, "encryption_key") or env.get("ANCHOR_ENCRYPTION_KEY", "").strip()
    if not raw:
        raise RuntimeError(f"Set ANCHOR_ENCRYPTION_KEY or mount {secrets / 'encryption_key'}.")
    try:
        key = raw.encode("ascii")
        Fernet(key)
    except (ValueError, UnicodeError):
        raise RuntimeError(_FERNET_HELP) from None
    return key


@dataclass(frozen=True)
class Settings:
    """Everything the process needs to know. Immutable after startup."""

    dsn: str = field(repr=False)
    encryption_key: bytes = field(repr=False)
    api_key: str | None = field(default=None, repr=False)
    admin_key: str | None = field(default=None, repr=False)
    multi_tenant: bool = False
    app_role: str | None = None
    port: int = 8000

    build_timeout: int = 7200
    query_timeout: int = 900
    max_queries: int = 4
    workers: int = 1
    job_lease: int = 60
    build_concurrency: int = 4
    pool_size: int = 10
    shutdown: int = 15

    sample_values: bool = True
    max_document_bytes: int = 32 * 1024 * 1024
    max_documents: int = 200

    # Whether a workspace key may store its own provider settings.
    workspace_models: bool = True
    # Custom model endpoints a workspace may use: origins, or "*" for any.
    model_endpoints: tuple[str, ...] = ("*",)
    usage_logs: bool = False
    # Print tracebacks of unexpected build failures to stderr. They can contain data.
    debug_errors: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        secrets = Path(env.get("ANCHOR_SECRETS_DIR", "/run/anchor"))
        if not secrets.is_absolute():
            raise RuntimeError("ANCHOR_SECRETS_DIR must be absolute.")
        multi_tenant = flag(env, "ANCHOR_MULTI_TENANT", False)
        api_key = _secret_file(secrets, "api_key") or env.get("ANCHOR_API_KEY", "").strip() or None
        admin_key = env.get("ANCHOR_ADMIN_KEY", "").strip() or None
        if multi_tenant:
            if not admin_key:
                raise RuntimeError("Set ANCHOR_ADMIN_KEY to manage tenants.")
            api_key = None
        elif not api_key:
            raise RuntimeError(f"Set ANCHOR_API_KEY or mount {secrets / 'api_key'}.")
        endpoints = env.get("ANCHOR_MODEL_ENDPOINTS")
        if endpoints is None:
            # One trusted workspace may point at any endpoint. Tenants may not, by default.
            endpoints = "" if multi_tenant else "*"
        return cls(
            dsn=metadata_dsn(env, secrets),
            encryption_key=encryption_key(env, secrets),
            api_key=api_key,
            admin_key=admin_key,
            multi_tenant=multi_tenant,
            app_role=env.get("ANCHOR_APP_ROLE") or None,
            port=limit(env, "PORT", 8000, 65535),
            build_timeout=limit(env, "ANCHOR_BUILD_TIMEOUT_SECONDS", 7200, 86400),
            query_timeout=limit(env, "ANCHOR_QUERY_TIMEOUT_SECONDS", 900, 86400),
            max_queries=limit(env, "ANCHOR_MAX_QUERIES", 4, 64),
            workers=limit(env, "ANCHOR_WORKERS", 1, 32, minimum=0),
            job_lease=limit(env, "ANCHOR_JOB_LEASE_SECONDS", 60, 3600, minimum=5),
            build_concurrency=limit(env, "ANCHOR_BUILD_CONCURRENCY", 4, 32),
            pool_size=limit(env, "ANCHOR_DB_POOL_SIZE", 10, 200, minimum=2),
            shutdown=limit(env, "ANCHOR_SHUTDOWN_SECONDS", 15, 300),
            sample_values=flag(env, "ANCHOR_SAMPLE_VALUES", True),
            max_document_bytes=limit(
                env, "ANCHOR_MAX_DOCUMENT_BYTES", 32 * 1024 * 1024, 1024 * 1024 * 1024, 1024
            ),
            max_documents=limit(env, "ANCHOR_MAX_DOCUMENTS", 200, 100_000),
            workspace_models=flag(env, "ANCHOR_WORKSPACE_MODELS", True),
            model_endpoints=tuple(
                item.strip().rstrip("/").lower() for item in endpoints.split(",") if item.strip()
            ),
            usage_logs=flag(env, "ANCHOR_USAGE_LOGS", False),
            debug_errors=flag(env, "ANCHOR_DEBUG_ERRORS", False),
        )
