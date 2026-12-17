"""Run one pinned NVIDIA interpreter per operation. Only the control plane is public."""

import base64
import json
import os
import signal
import subprocess
import threading
import time
from contextlib import closing, contextmanager, suppress
from urllib.parse import urlsplit
from uuid import UUID

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from .provider_settings import MODEL_VARIABLE, require_models, settings
from .source import validate
from .store import Store, StoreError


def database(job):
    return "anchor_build_" + UUID(job["id"]).hex


def _limit(name, default, maximum):
    raw = os.getenv(name, str(default))
    if raw.isascii() and raw.isdecimal() and len(raw) <= len(str(maximum)):
        value = int(raw)
        if 1 <= value <= maximum:
            return value
    raise ValueError(f"{name} must be an integer from 1 to {maximum}.")


def _check(deadline, cancelled):
    if cancelled():
        raise StoreError(409, "cancelled", "Operation cancelled.")
    if time.monotonic() >= deadline:
        raise StoreError(504, "engine_timeout", "Engine timed out.")


def _stderr():
    """Engine diagnostics stay hidden unless an operator opts in to debugging them."""
    return (
        None if os.getenv("ANCHOR_ENGINE_STDERR") == "inherit" else subprocess.DEVNULL
    )


def _kill(proc):
    with suppress(ProcessLookupError):
        if os.name == "posix":
            # Migration scripts spawn their own clients. Only target our new session.
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()


@contextmanager
def _process(command, env, deadline, cancelled, *, pipes=False):
    _check(deadline, cancelled)
    stream = subprocess.PIPE if pipes else subprocess.DEVNULL
    with subprocess.Popen(
        command,
        stdin=stream,
        stdout=stream,
        stderr=_stderr(),
        start_new_session=os.name == "posix",
        env=env,
    ) as proc:
        done = threading.Event()
        failure = None

        def supervise():
            # Also enforce shutdown while blocked on stdin, EOF or a slow SSE reader.
            nonlocal failure
            while not done.wait(min(0.5, max(0, deadline - time.monotonic()))):
                try:
                    _check(deadline, cancelled)
                except Exception as exc:  # noqa: BLE001 - relay to the worker, never log in the thread
                    failure = exc
                    if not done.is_set():
                        _kill(proc)
                    return

        monitor = threading.Thread(target=supervise, daemon=True)
        try:
            monitor.start()
            yield proc
            returncode = proc.wait()
        except OSError:
            # A watchdog kill can break the input pipe before the request is sent.
            if failure is not None:
                raise failure from None
            raise
        finally:
            done.set()
            if proc.poll() is None:
                _kill(proc)
            if monitor.is_alive():
                monitor.join()
        if failure is not None:
            raise failure from None
        _check(deadline, cancelled)
        if returncode:
            raise StoreError(502, "engine_failed", "Engine operation failed.")


class Engine:
    def __init__(self, store: Store, dsn: str):
        self.store = store
        self.dsn = dsn
        self.stop = threading.Event()
        self.build_timeout = _limit("ANCHOR_BUILD_TIMEOUT_SECONDS", 7200, 86400)
        self.query_timeout = _limit("ANCHOR_QUERY_TIMEOUT_SECONDS", 900, 86400)
        self.slots = threading.BoundedSemaphore(_limit("ANCHOR_MAX_QUERIES", 2, 64))
        self.usage_logs = os.getenv("ANCHOR_USAGE_LOGS") == "true"

    @contextmanager
    def _operation(self, job, operation, timeout):
        started = time.monotonic()
        status = "failed"
        try:
            deadline = started + timeout
            _check(deadline, self.stop.is_set)
            yield deadline
            status = "success"
        except GeneratorExit:
            status = "cancelled"
            raise
        except StoreError as exc:
            status = {
                "cancelled": "cancelled",
                "engine_timeout": "timeout",
                "busy": "busy",
            }.get(exc.code, "failed")
            raise
        except Exception:  # noqa: BLE001 - redact provider diagnostics at the API boundary
            raise StoreError(502, "engine_failed", "Engine operation failed.") from None
        finally:
            if self.usage_logs:
                with suppress(OSError, ValueError):
                    event = {
                        "build_id": str(UUID(job["id"])),
                        "operation": operation,
                        "status": status,
                        "duration_ms": int((time.monotonic() - started) * 1000),
                    }
                    print(json.dumps(event), flush=True)

    def _environment(self, job):
        models = settings(self.store, job["source_id"])
        require_models(models)
        url = self.store.credential(job["source_id"])
        # Re-check grants and allowlist on each operation, including after redeploy.
        checked = validate(
            urlsplit(url)._replace(query="").geturl(),
            self.store.allowed_sources(job["source_id"]),
        )
        if checked["engine_url"] != url:
            raise StoreError(
                409, "source_moved", "Source address changed. Re-register the source."
            )
        config = conninfo_to_dict(self.dsn)
        # A tenant's own settings replace, never extend, the operator's provider credentials.
        own = models is not os.environ
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith("ANCHOR_")
            and not (own and MODEL_VARIABLE.match(k))
            and v
        }
        if own:
            env.update(
                {k: v for k, v in models.items() if k != "ANCHOR_MODELS_ENABLED"}
            )
        return dict(
            env,
            POSTGRES_HOST=config["host"],
            POSTGRES_PORT=config["port"],
            POSTGRES_USER=config["user"],
            POSTGRES_PASSWORD=config["password"],
            POSTGRES_DB=database(job),
            POSTGRES_DATABASE=database(job),
            CONNECTION_STRINGS=checked["engine_url"],
        )

    def _run(self, env, request, cancelled, deadline):
        command = [env["ENGINE_PYTHON"], "-m", "engine.nvidia.child"]
        with _process(command, env, deadline, cancelled, pipes=True) as proc:
            proc.stdin.write(json.dumps(request).encode())
            proc.stdin.close()
            for line in proc.stdout:
                _check(deadline, self.stop.is_set)
                event = json.loads(line)
                if not isinstance(event, dict):
                    raise TypeError("Invalid engine response")
                yield event

    def _migrate(self, env, cancelled, deadline):
        deadline = min(deadline, time.monotonic() + 180)
        with _process(["/opt/migrate.sh"], env, deadline, cancelled):
            pass

    def query(self, job, operation, **payload):
        if operation not in ("ask", "search"):
            raise StoreError(400, "invalid_operation", "Unsupported query operation.")
        with self._operation(job, operation, self.query_timeout) as deadline:
            if not self.slots.acquire(blocking=False):
                raise StoreError(429, "busy", "All query slots are busy.")
            try:
                env = self._environment(job)
                request = {"operation": operation, **payload}
                with closing(
                    self._run(env, request, self.stop.is_set, deadline)
                ) as events:
                    final = None
                    for event in events:
                        if operation == "ask" and event.get("type") == "progress":
                            yield {"type": "progress", "stage": event["stage"]}
                        elif operation == "ask" and event.get("type") == "result":
                            final = event
                        elif operation == "search" and isinstance(
                            event.get("ids"), list
                        ):
                            final = {"ids": event["ids"]}
                        else:
                            raise ValueError("Invalid engine response")
                    if final is None:
                        raise StoreError(502, "no_result", "Engine returned no result.")
            finally:
                self.slots.release()
        yield final

    def build(self, job, db):
        job_id = job["id"]
        stage = "ingesting"

        def cancelled():
            if self.stop.is_set():
                return True
            db.execute("SELECT 1")  # still holding the worker lease
            status = self.store.job(job_id)["status"]
            return self.stop.is_set() or status == "cancelled"

        try:
            with self._operation(job, "build", self.build_timeout) as deadline:
                env = self._environment(job)
                _check(deadline, cancelled)
                # Register first so recovery can retire even a partially created build.
                db.execute("INSERT INTO anchor_engine_databases VALUES (%s)", (job_id,))
                db.execute(
                    sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database(job)))
                )
                stage = "migrating"
                self._migrate(env, cancelled, deadline)
                stage = "ingesting"
                native = None
                with closing(
                    self._run(env, {"operation": "build"}, cancelled, deadline)
                ) as events:
                    for event in events:
                        if event.get("stage") in ("compiling", "validating"):
                            stage = event["stage"]
                            self.store.advance(job_id, stage)
                        else:
                            native = base64.b64decode(event["native"], validate=True)
                _check(deadline, cancelled)
                if not native:
                    raise ValueError("Missing publication")
                self.store.publish(job_id, native)
        except StoreError as exc:
            message = {
                "cancelled": "Build interrupted.",
                "engine_timeout": f"Build timed out while {stage}.",
                "models_disabled": "Configure providers and enable models first.",
            }.get(
                exc.code,
                f"Build failed while {stage}. Check source access, migrations and model configuration.",
            )
            self.store.fail(job_id, message)

    def retire(self, db):
        rows = db.execute("""SELECT job_id::text FROM anchor_engine_databases
            WHERE job_id NOT IN (SELECT published FROM anchor_workspace WHERE published IS NOT NULL)
            AND NOT EXISTS (SELECT FROM anchor_jobs WHERE id=job_id
                AND status IN ('ingesting','compiling','validating'))""").fetchall()
        for (job_id,) in rows:
            if self.stop.is_set():
                break
            name = database({"id": job_id})
            try:
                db.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(name))
                )
            except psycopg.errors.ObjectInUse:
                continue
            db.execute("DELETE FROM anchor_engine_databases WHERE job_id=%s", (job_id,))

    def serve(self):
        while not self.stop.is_set():
            try:
                with psycopg.connect(self.dsn, autocommit=True) as db:
                    if db.execute("SELECT pg_try_advisory_lock(74629301)").fetchone()[
                        0
                    ]:
                        self.store.recover()
                        cleanup_at = 0
                        while not self.stop.is_set():
                            if time.monotonic() >= cleanup_at:
                                self.retire(db)
                                cleanup_at = time.monotonic() + 60
                            if self.stop.is_set():
                                break
                            job = self.store.claim()
                            if job:
                                self.build(job, db)
                            else:
                                self.stop.wait(1)
            except (psycopg.Error, StoreError):
                pass  # reconnect; the next lease owner recovers interrupted jobs
            self.stop.wait(3)
