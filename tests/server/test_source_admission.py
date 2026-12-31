import os
import secrets
import socket
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

from anchor_server import source_admission as source

URL = "postgresql://anchor_reader:dummy%40value@demo:5432/anchor_demo"
EXAMPLES = Path(__file__).resolve().parents[2] / "examples" / "store"


@pytest.fixture
def endpoint(monkeypatch):
    monkeypatch.setenv("ANCHOR_ALLOWED_SOURCES", "demo:5432")
    resolve = MagicMock(return_value=[(None, None, None, "", ("172.18.0.2", 5432))])
    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    connect = MagicMock()
    monkeypatch.setattr(psycopg, "connect", connect)
    return resolve, connect


@pytest.mark.parametrize(
    "url",
    [
        URL + "?options=-c%20role%3Dadmin",
        URL + "?hostaddr=127.0.0.1",
        URL + "#",
        URL + "%3Fservice%3Dother",
        URL + "\n",
        URL.replace("dummy", "%00"),
        URL.replace("dummy", "%ZZ"),
        URL.replace("demo:", "demo.evil:"),
        URL.replace("demo:", "demo,other:"),
        URL.replace("demo:", "127.0.0.1:"),
        URL.replace("5432", "5433"),
        URL.replace("anchor_demo", "postgres"),
        URL.replace("anchor_demo", "dbname=other"),
        URL.replace("anchor_reader", "-c role=x"),
    ],
)
def test_reject_before_resolution(endpoint, url):
    resolve, connect = endpoint
    with pytest.raises(source.SourceError):
        source.validate(url)
    resolve.assert_not_called()
    connect.assert_not_called()


def test_no_implicit_trust(endpoint, monkeypatch):
    monkeypatch.delenv("ANCHOR_ALLOWED_SOURCES")
    with pytest.raises(source.SourceError):
        source.validate(URL)
    endpoint[0].assert_not_called()


def test_pinned_connection(endpoint):
    resolve, connect = endpoint
    conn = connect.return_value.__enter__.return_value
    conn.execute.return_value.fetchone.return_value = (
        "anchor_demo",
        "anchor_reader",
        True,
    )
    result = source.validate(URL.replace("postgresql", "postgres").replace(":5432", ""))
    engine_url = result.pop("engine_url")
    assert result == {"database": "anchor_demo", "host": "demo", "port": 5432}
    assert engine_url == connect.call_args.args[0]
    assert conninfo_to_dict(engine_url) == {
        "user": "anchor_reader",
        "password": "dummy@value",
        "host": "demo",
        "port": "5432",
        "dbname": "anchor_demo",
        "hostaddr": "172.18.0.2",
        "connect_timeout": "5",
    }
    resolve.assert_called_once()


def test_driver_diagnostics_are_private(endpoint):
    endpoint[1].side_effect = psycopg.OperationalError(URL)
    with pytest.raises(source.SourceError) as error:
        source.validate(URL)
    assert "dummy" not in str(error.value)
    assert error.value.__context__ is None


def test_dedicated_cluster(tmp_path, monkeypatch):
    """Optional integration test using only a fresh local pgserver wheel cluster."""
    pgserver = pytest.importorskip("pgserver")
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("initdb refuses to run as root")
    binaries = Path(pgserver.__file__).parent / "pginstall" / "bin"
    data = tmp_path / "cluster"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    admin = secrets.token_hex()
    password = secrets.token_hex()
    monkeypatch.setenv("ANCHOR_ALLOWED_SOURCES", f"127.0.0.1:{port}")
    url = f"postgresql://anchor_reader:{password}@127.0.0.1:{port}/anchor_demo"

    def run(command, *args, stdin=None):
        subprocess.run(
            [str(binaries / command), *args],
            input=stdin,
            text=True,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=45,
            env={**os.environ, "PGPASSWORD": admin},
        )

    pwfile = tmp_path / "bootstrap"
    pwfile.write_text(admin, encoding="ascii")
    try:
        run(
            "initdb",
            "-D",
            data,
            "-U",
            "postgres",
            "-A",
            "scram-sha-256",
            f"--pwfile={pwfile}",
            "--no-sync",
            "-E",
            "UTF8",
            "--no-locale",
        )
    finally:
        pwfile.unlink()
    run(
        "pg_ctl",
        "-D",
        data,
        "-l",
        tmp_path / "server.log",
        "-o",
        f"-h 127.0.0.1 -p {port}",
        "-w",
        "start",
    )
    try:
        run(
            "psql",
            "-X",
            "-h",
            "127.0.0.1",
            "-p",
            str(port),
            "-U",
            "postgres",
            "-d",
            "postgres",
            "-f",
            "-",
            stdin=f"\\set reader_password {password}\n"
            + (EXAMPLES / "init.sql").read_text(encoding="utf-8"),
        )
        validated = source.validate(url)
        with psycopg.connect(validated["engine_url"]) as reader:
            sql = (EXAMPLES / "reference.sql").read_text(encoding="utf-8")
            assert reader.execute(sql).fetchall() == [(140,)]

        with psycopg.connect(
            host="127.0.0.1",
            port=port,
            dbname="anchor_demo",
            user="postgres",
            password=admin,
            autocommit=True,
        ) as owner:
            for grant, revoke in [
                (
                    "GRANT UPDATE (name) ON customers TO anchor_reader",
                    "REVOKE UPDATE (name) ON customers FROM anchor_reader",
                ),
                (
                    "GRANT DELETE ON orders TO PUBLIC",
                    "REVOKE DELETE ON orders FROM PUBLIC",
                ),
                (
                    "GRANT CONNECT ON DATABASE postgres TO anchor_reader",
                    "REVOKE CONNECT ON DATABASE postgres FROM anchor_reader",
                ),
                (
                    "ALTER ROLE anchor_reader RESET default_transaction_read_only",
                    "ALTER ROLE anchor_reader SET default_transaction_read_only = on",
                ),
            ]:
                owner.execute(grant)
                with pytest.raises(source.SourceError, match="read-only"):
                    source.validate(url)
                owner.execute(revoke)
                source.validate(url)
    finally:
        run("pg_ctl", "-D", data, "-m", "immediate", "-w", "stop")
