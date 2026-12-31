"""Admission checks for dedicated PostgreSQL reporting sources."""

import os
import re
import socket
from collections.abc import Iterable
from ipaddress import ip_address
from typing import Any
from urllib.parse import quote, unquote, urlencode

import psycopg


class SourceError(ValueError):
    """A source validation failure safe to return to the caller."""


_URI = re.compile(
    r"postgres(?:ql)?://(?P<user>[A-Za-z_][A-Za-z_0-9]{0,62}):"
    r"(?P<password>(?:[A-Za-z0-9._~-]|%[0-9a-fA-F]{2})+)@"
    r"(?P<host>[A-Za-z0-9.-]+|\[[0-9a-fA-F:]+\])"
    r"(?::(?P<port>[1-9][0-9]{0,4}))?/"
    r"(?P<database>[A-Za-z_][A-Za-z_0-9-]{0,62})"
)

# Run with a catalog-only search path. The session's own default must be
# read-only before Anchor applies any transaction safeguards.
_CHECK = """
SELECT current_database(), current_user,
    current_user = session_user
    AND current_setting('default_transaction_read_only')::boolean
    AND current_setting('transaction_read_only')::boolean
    AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
    AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member = me.oid)
    AND NOT EXISTS (
        SELECT FROM pg_database d
        WHERE d.datdba = me.oid
           OR has_database_privilege(d.oid, 'CREATE,TEMPORARY')
              AND d.datname = current_database()
           OR d.datallowconn AND d.datname <> current_database()
              AND has_database_privilege(d.oid, 'CONNECT')
    )
    AND NOT EXISTS (
        SELECT FROM pg_namespace
        WHERE nspowner = me.oid OR has_schema_privilege(oid, 'CREATE')
    )
    AND NOT EXISTS (
        SELECT FROM pg_class c
        WHERE c.relowner = me.oid
           OR CASE
              WHEN c.relkind = 'S' THEN has_sequence_privilege(c.oid, 'USAGE,UPDATE')
              -- PostgreSQL grants PUBLIC update on this session-settings view.
              WHEN c.oid = 'pg_catalog.pg_settings'::regclass THEN false
              WHEN c.relkind IN ('r','p','v','m','f') THEN
                has_table_privilege(c.oid, 'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                OR has_any_column_privilege(c.oid, 'INSERT,UPDATE,REFERENCES')
                OR CASE WHEN current_setting('server_version_num')::int >= 170000
                        THEN has_table_privilege(c.oid, 'MAINTAIN') ELSE false END
              ELSE false END
    )
    AND NOT EXISTS (
        SELECT FROM pg_proc p
        WHERE p.proowner = me.oid
           OR p.prosecdef AND has_function_privilege(p.oid, 'EXECUTE')
    )
    AND EXISTS (
        SELECT FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r','p','v','m','f')
          AND n.nspname NOT LIKE 'pg_%' AND n.nspname <> 'information_schema'
          AND has_schema_privilege(n.oid, 'USAGE')
          AND has_table_privilege(c.oid, 'SELECT')
    )
FROM pg_roles me WHERE rolname = current_user
"""


def _allowlist(allowed: Iterable[str] | None) -> set[str]:
    """A tenant's own list wins; without one, the deployment-wide setting applies."""
    if allowed is None:
        allowed = os.getenv("ANCHOR_ALLOWED_SOURCES", "").split(",")
    return {item.strip().lower() for item in allowed}


def _engine_url(match: re.Match[str], port: int, allowed: set[str]) -> str:
    host = match["host"].lower()
    if f"{host}:{port}" not in allowed:
        raise SourceError("Source endpoint is not allowed.")

    password = unquote(match["password"], errors="strict")
    if not password.isprintable():
        raise SourceError("Invalid PostgreSQL URL.")

    # Only operator-trusted endpoints reach DNS. Pin the same address for
    # validation and future connector pools, retaining the name for TLS.
    addresses = socket.getaddrinfo(host.strip("[]"), port, type=socket.SOCK_STREAM)
    address = ip_address(addresses[0][4][0])
    if address.is_unspecified or address.is_multicast or address.is_link_local:
        raise SourceError("Unsupported source address.")
    options = urlencode({"hostaddr": str(address), "connect_timeout": 5})
    return (
        f"postgresql://{match['user']}:{quote(password, safe='')}@"
        f"{host}:{port}/{match['database']}?{options}"
    )


def validate(url: str, allowed: Iterable[str] | None = None) -> dict[str, Any]:
    """Return source metadata. Encrypt engine_url immediately; never serialize it publicly."""
    match = _URI.fullmatch(url) if isinstance(url, str) and len(url) <= 4096 else None
    if not match or int(match["port"] or 5432) > 65535:
        raise SourceError("Invalid PostgreSQL URL.")
    database = match["database"]
    if database.lower() in {"postgres", "template0", "template1"}:
        raise SourceError("A dedicated reporting database is required.")

    port = int(match["port"] or 5432)
    try:
        engine_url = _engine_url(match, port, _allowlist(allowed))
        options = "-c search_path=pg_catalog -c statement_timeout=5000"
        with psycopg.connect(engine_url, options=options) as conn:
            result = conn.execute(_CHECK).fetchone()
    except SourceError:
        raise
    except (psycopg.Error, OSError, ValueError, IndexError):
        # Do not attach driver diagnostics (which may include credentials).
        pass
    else:
        if result != (database, match["user"], True):
            raise SourceError(
                "A dedicated read-only PostgreSQL login with SELECT access is required."
            )
        return {
            "database": database,
            "host": match["host"].strip("[]").lower(),
            "port": port,
            "engine_url": engine_url,
        }
    raise SourceError("Could not validate PostgreSQL source.")
