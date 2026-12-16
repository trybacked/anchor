"""Exercise the worker with local stand-ins, never a provider or live source."""

import json
import os
import subprocess
import sys
import time
from unittest.mock import MagicMock, Mock, call
from uuid import uuid4

import pytest

from apps.api.engine import Engine
from apps.api.store import StoreError

JOB = {"id": str(uuid4()), "source_id": "private-source"}
LIMITS = {
    "ANCHOR_BUILD_TIMEOUT_SECONDS": 86400,
    "ANCHOR_QUERY_TIMEOUT_SECONDS": 86400,
    "ANCHOR_MAX_QUERIES": 64,
}


@pytest.fixture(autouse=True)
def defaults(monkeypatch):
    for name in (*LIMITS, "ANCHOR_USAGE_LOGS"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def worker(monkeypatch):
    monkeypatch.setenv("ANCHOR_USAGE_LOGS", "true")
    monkeypatch.setenv("ANCHOR_MAX_QUERIES", "1")
    engine = Engine(Mock(), "private-dsn")
    engine.store.job.return_value = {"status": "ingesting"}
    monkeypatch.setattr(engine, "_environment", lambda _: {"ENGINE_PYTHON": "stub"})
    return engine


def child(monkeypatch, script):
    """Substitute isolated Python for both migrate.sh and the pinned engine."""
    popen = subprocess.Popen
    children = []

    def start(command, **kwargs):
        kwargs["env"] = os.environ.copy()
        proc = popen([sys.executable, "-I", "-c", script], **kwargs)
        children.append(proc)
        return proc

    monkeypatch.setattr(subprocess, "Popen", start)
    return children


def events(capsys):
    captured = capsys.readouterr()
    assert not captured.err
    result = []
    for line in captured.out.splitlines():
        event = json.loads(line)
        assert set(event) == {"operation", "status", "duration_ms", "build_id"}
        assert event["build_id"] == JOB["id"]
        assert isinstance(event["duration_ms"], int) and event["duration_ms"] >= 0
        result.append((event["operation"], event["status"]))
    return result


def test_defaults_and_opt_in(capsys):
    worker = Engine(Mock(), "")
    assert (worker.build_timeout, worker.query_timeout) == (7200, 900)
    assert [worker.slots.acquire(False) for _ in range(3)] == [True, True, False]
    worker.stop.set()
    with pytest.raises(StoreError) as exc:
        list(worker.query(JOB, "ask"))
    assert exc.value.code == "cancelled"
    assert events(capsys) == []


@pytest.mark.parametrize("name", LIMITS)
def test_limits(monkeypatch, name):
    for value in ("", "0", "-1", "1.5", "private-value", str(LIMITS[name] + 1)):
        monkeypatch.setenv(name, value)
        with pytest.raises(ValueError, match=name) as exc:
            Engine(Mock(), "")
        assert "private-value" not in str(exc.value)
    for value in (1, LIMITS[name]):
        monkeypatch.setenv(name, str(value))
        Engine(Mock(), "")


def test_recover_only_with_lease_before_claim(worker, monkeypatch):
    db = MagicMock()
    db.execute.return_value.fetchone.side_effect = [(False,), (True,)]
    db.execute.return_value.fetchall.return_value = []
    monkeypatch.setattr("apps.api.engine.psycopg.connect", MagicMock(return_value=db))
    db.__enter__.return_value = db
    monkeypatch.setattr(worker.stop, "wait", Mock())
    worker.store.claim.side_effect = worker.stop.set
    worker.serve()
    assert worker.store.method_calls == [call.recover(), call.claim()]


def test_stream_close_and_busy_release_slot(worker, monkeypatch, capsys):
    processes = child(
        monkeypatch,
        """import threading
print('{"type":"progress","stage":"searching"}', flush=True)
threading.Event().wait(10)
""",
    )
    stream = worker.query(JOB, "ask", question="private question")
    assert next(stream)["stage"] == "searching"
    with pytest.raises(StoreError) as exc:
        list(worker.query(JOB, "search", query="private query"))
    assert exc.value.status == 429
    stream.close()
    assert processes[0].poll() is not None
    assert worker.slots.acquire(False)
    assert events(capsys) == [("search", "busy"), ("ask", "cancelled")]


def test_shutdown_while_stream_is_paused(worker, monkeypatch, capsys):
    processes = child(
        monkeypatch,
        """import threading
print('{"type":"progress","stage":"searching"}', flush=True)
threading.Event().wait(10)
""",
    )
    stream = worker.query(JOB, "ask")
    next(stream)
    worker.stop.set()
    assert processes[0].wait(timeout=3) != 0
    with pytest.raises(StoreError) as exc:
        next(stream)
    assert exc.value.code == "cancelled"
    assert events(capsys) == [("ask", "cancelled")]


def test_timeout_discards_unconfirmed_result(worker, monkeypatch, capsys):
    processes = child(
        monkeypatch,
        """import threading
print('{"type":"result","answer":"private answer"}', flush=True)
threading.Event().wait(10)
""",
    )
    worker.query_timeout = 1
    started = time.monotonic()
    with pytest.raises(StoreError) as exc:
        next(worker.query(JOB, "ask", question="private question"))
    assert exc.value.status == 504
    assert time.monotonic() - started < 5
    assert processes[0].poll() is not None
    assert worker.slots.acquire(False)
    assert events(capsys) == [("ask", "timeout")]


@pytest.mark.parametrize("reason", ["stop", "cancel", "timeout", "lease"])
def test_interrupted_migration(worker, monkeypatch, capsys, reason):
    processes = child(monkeypatch, "import threading; threading.Event().wait(10)")
    worker.build_timeout = 1

    def current(_):
        if processes:
            if reason == "stop":
                worker.stop.set()
            if reason == "cancel":
                return {"status": "cancelled"}
            if reason == "lease":
                raise RuntimeError("private credentials")
        return {"status": "ingesting"}

    worker.store.job.side_effect = current
    started = time.monotonic()
    worker.build(JOB, Mock())
    assert time.monotonic() - started < 5
    assert len(processes) == 1 and processes[0].poll() is not None
    worker.store.publish.assert_not_called()
    worker.store.fail.assert_called_once()
    assert "private" not in worker.store.fail.call_args.args[1]
    expected = {"timeout": "timeout", "lease": "failed"}.get(reason, "cancelled")
    assert events(capsys) == [("build", expected)]


def test_success_events_do_not_include_content(worker, monkeypatch, capsys):
    def simulated(env, request, cancelled, deadline):
        if request["operation"] == "build":
            yield {"stage": "compiling"}
            yield {"stage": "validating"}
            yield {"native": "YWJj"}
        elif request["operation"] == "search":
            yield {"ids": ["private-term"]}
        else:
            yield {"type": "result", "answer": "private answer", "sql": "SELECT 1"}

    monkeypatch.setattr(worker, "_migrate", Mock())
    monkeypatch.setattr(worker, "_run", simulated)
    worker.build(JOB, Mock())
    worker.store.publish.assert_called_once_with(JOB["id"], b"abc")
    assert list(worker.query(JOB, "search", query="private query")) == [
        {"ids": ["private-term"]}
    ]
    assert (
        next(worker.query(JOB, "ask", question="private question"))["sql"] == "SELECT 1"
    )
    assert events(capsys) == [
        ("build", "success"),
        ("search", "success"),
        ("ask", "success"),
    ]


@pytest.mark.parametrize(
    "script",
    [
        "raise RuntimeError('private provider error')",
        "print('private diagnostic')",
        """print('{"type":"error","message":"private error"}')""",
    ],
)
def test_redacted_failure(worker, monkeypatch, capsys, script):
    child(monkeypatch, script)
    with pytest.raises(StoreError) as exc:
        list(worker.query(JOB, "ask", question="private question"))
    assert exc.value.status == 502
    assert "private" not in str(exc.value)
    assert events(capsys) == [("ask", "failed")]
