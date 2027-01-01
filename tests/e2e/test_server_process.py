"""The server as a real process: ``anchor-server serve`` and ``anchor-server worker``.

Everything else tests the ASGI app in process. This starts the same command the
container image runs, talks to it over real HTTP with the SDK and the CLI, and
stops it with SIGTERM.
"""

import json
import os
import secrets
import signal
import socket
import subprocess
import sys
import time
from hashlib import sha256
from pathlib import Path

import psycopg
import pytest
from cryptography.fernet import Fernet

import anchor_engine
from anchor import Anchor, APIError

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="stops the server with SIGTERM, as a container runtime does"
)
ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "examples" / "store" / "policy.pdf"


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.fixture
def environment(postgres_server, tmp_path):
    """A fresh metadata database and the settings of one workspace."""
    name = "process_" + secrets.token_hex(4)
    with psycopg.connect(postgres_server.get_uri(), autocommit=True) as db:
        db.execute(f'CREATE DATABASE "{name}"')
    port = free_port()
    key = "anchor_local_" + secrets.token_urlsafe(32)
    return {
        "PATH": os.environ["PATH"],
        # The embedded server listens on a Unix socket, which libpq accepts as a host.
        "DATABASE_URL": postgres_server.get_uri(name),
        "ANCHOR_API_KEY": key,
        "ANCHOR_ENCRYPTION_KEY": Fernet.generate_key().decode(),
        "ANCHOR_SECRETS_DIR": str(tmp_path / "no-secret-files"),
        "ANCHOR_HOST": "127.0.0.1",
        "PORT": str(port),
        "ANCHOR_SHUTDOWN_SECONDS": "5",
        "ANCHOR_BASE_URL": f"http://127.0.0.1:{port}",
    }


def start(environment, *command, **overrides):
    return subprocess.Popen(
        [sys.executable, "-m", "anchor_server", *command],
        env={**environment, **overrides},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def stop(process) -> tuple[int, str, str]:
    process.send_signal(signal.SIGTERM)
    try:
        out, err = process.communicate(timeout=30)
    except subprocess.TimeoutExpired:
        process.kill()
        out, err = process.communicate()
        pytest.fail("the server did not stop on SIGTERM:\n" + err[-2000:])
    return process.returncode, out, err


def wait_until_healthy(process, environment) -> None:
    import httpx

    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            pytest.fail("the server exited during startup:\n" + process.stderr.read()[-3000:])
        try:
            if (
                httpx.get(environment["ANCHOR_BASE_URL"] + "/v1/health", timeout=2).status_code
                == 200
            ):
                return
        except httpx.HTTPError:
            time.sleep(0.2)
    pytest.fail("the server did not become healthy")


def client(environment) -> Anchor:
    return Anchor(api_key=environment["ANCHOR_API_KEY"], base_url=environment["ANCHOR_BASE_URL"])


def cli(environment, *args) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "anchor.cli", *args],
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_serve_builds_from_a_pdf_and_stops_cleanly(environment, tmp_path):
    server = start(environment, "serve", ANCHOR_USAGE_LOGS="true")
    try:
        wait_until_healthy(server, environment)
        with client(environment) as anchor:
            assert anchor.readiness().ready is False
            with pytest.raises(APIError) as refused:
                Anchor(
                    api_key="anchor_local_" + "x" * 43, base_url=environment["ANCHOR_BASE_URL"]
                ).readiness()
            assert refused.value.status == 401

            # The documented CLI flow, against the live process.
            uploaded = cli(environment, "upload", str(POLICY))
            assert uploaded.returncode == 0, uploaded.stderr
            assert json.loads(uploaded.stdout)["pages"] == 1
            built = cli(environment, "build", "--mode", "deterministic", "--wait")
            assert built.returncode == 0, built.stderr
            build = json.loads(built.stdout.splitlines()[-1])
            assert (build["status"], build["mode"]) == ("ready", "deterministic")

            assert anchor.readiness().ready is True
            names = {term.name for term in anchor.terms().items}
            assert {"Customer", "Order", "Payment", "Refund"} <= names
            (net,) = [m for m in anchor.metrics().items if m.id == "net_revenue"]
            assert net.sql is None and net.evidence[0].page == 1
            assert anchor.search("refund").items[0].name == "Refund"
            with pytest.raises(APIError) as no_model:
                anchor.ask("What is net revenue?")
            assert no_model.value.code == "models_disabled"

            exported = tmp_path / "ontology.yaml"
            saved = cli(environment, "export", str(exported))
            assert saved.returncode == 0, saved.stderr
            ontology = anchor_engine.from_yaml(exported.read_bytes())
            assert ontology.generator.mode == "deterministic"
            assert sha256(exported.read_bytes()).hexdigest() == build["digest"]
    finally:
        code, out, err = stop(server)
    # uvicorn finishes its graceful shutdown, then re-raises the signal it was stopped with.
    assert code in (0, -signal.SIGTERM), err[-2000:]
    assert "Application shutdown complete" in err
    # Usage logs name operations and never carry content.
    events = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    assert {"build", "search"} <= {event.get("operation") for event in events}
    assert environment["ANCHOR_API_KEY"] not in out + err and "Net revenue" not in out


def test_dedicated_worker_process_and_migrate_command(environment):
    migrated = subprocess.run(
        [sys.executable, "-m", "anchor_server", "migrate"],
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert migrated.returncode == 0, migrated.stderr
    assert "0001_baseline, 0002_native_engine" in migrated.stdout
    again = subprocess.run(
        [sys.executable, "-m", "anchor_server", "migrate"],
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert "schema is current" in again.stdout

    # An API without workers queues; a separate worker process does the build.
    api = start(environment, "serve", ANCHOR_WORKERS="0")
    worker = None
    try:
        wait_until_healthy(api, environment)
        with client(environment) as anchor:
            document = anchor.upload(POLICY)
            job = anchor.build(document_ids=[document.id], mode="deterministic")
            time.sleep(1.5)
            assert anchor.status(job.id).status == "queued", "nothing should pick the build up yet"
            worker = start(environment, "worker")
            done = job.wait(timeout=90)
            assert (done.status, done.mode) == ("ready", "deterministic")
            assert anchor.readiness().build_id == job.id
    finally:
        codes = [stop(process)[0] for process in (worker, api) if process is not None]
    assert codes[0] == 0, "the worker exits normally once it has drained"
    assert codes[-1] in (0, -signal.SIGTERM)


def test_a_misconfigured_server_says_what_is_wrong_in_one_line(environment):
    for change, message in (
        ({"DATABASE_URL": "mysql://host/db"}, "DATABASE_URL must be a postgres URL."),
        ({"ANCHOR_ENCRYPTION_KEY": "short"}, "ANCHOR_ENCRYPTION_KEY must be a Fernet key"),
        ({"ANCHOR_API_KEY": ""}, "Set ANCHOR_API_KEY"),
        ({"ANCHOR_MAX_QUERIES": "many"}, "ANCHOR_MAX_QUERIES"),
        ({"ANCHOR_LLM_MODEL": "some-model"}, "ANCHOR_LLM_PROVIDER"),
    ):
        result = subprocess.run(
            [sys.executable, "-m", "anchor_server", "serve"],
            env={**environment, **change},
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 2, (change, result.stderr[-500:])
        assert result.stderr.startswith("anchor-server: ") and message in result.stderr
        assert "Traceback" not in result.stderr and len(result.stderr.splitlines()) == 1
        assert environment["ANCHOR_ENCRYPTION_KEY"] not in result.stderr
