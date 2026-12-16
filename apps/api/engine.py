"""Run one pinned NVIDIA interpreter per operation. Only the control plane is public."""

import base64
import json
import os
import subprocess
import threading
import time
from contextlib import closing
from queue import Empty, Queue
from urllib.parse import urlsplit
from uuid import UUID

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from .source import validate
from .store import Store, StoreError


def database(job):
    return "anchor_build_" + UUID(job["id"]).hex


def require_models():
    if os.getenv("ANCHOR_MODELS_ENABLED") != "true" or not all(
        os.getenv(f"{role}_API_KEY") or os.getenv("DEFAULT_MODELS_API_KEY")
        for role in ("REASONING", "NON_REASONING", "EMBED", "RERANK")
    ):
        raise StoreError(
            503, "models_disabled", "Configure providers and enable models first."
        )


def _messages(proc, cancelled, timeout):
    lines = Queue()

    def read():
        try:
            for line in proc.stdout:
                lines.put(line)
        finally:
            lines.put(None)

    threading.Thread(target=read, daemon=True).start()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cancelled():
            raise StoreError(409, "cancelled", "Operation cancelled.")
        try:
            line = lines.get(timeout=1)
        except Empty:
            continue
        if line is None:
            if proc.wait(timeout=10):
                raise StoreError(502, "engine_failed", "Engine operation failed.")
            return
        yield json.loads(line)
    raise StoreError(504, "engine_timeout", "Engine timed out.")


class Engine:
    def __init__(self, store: Store, dsn: str):
        self.store = store
        self.dsn = dsn
        self.stop = threading.Event()
        self.slots = threading.BoundedSemaphore(2)

    def _environment(self, job):
        require_models()
        url = self.store.credential(job["source_id"])
        # Re-check grants and allowlist on each operation, including after redeploy.
        checked = validate(urlsplit(url)._replace(query="").geturl())
        if checked["engine_url"] != url:
            raise StoreError(
                409, "source_moved", "Source address changed. Re-register the source."
            )
        config = conninfo_to_dict(self.dsn)
        env = {k: v for k, v in os.environ.items() if not k.startswith("ANCHOR_") and v}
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

    def _run(self, env, request, cancelled):
        with subprocess.Popen(
            [env["ENGINE_PYTHON"], "-m", "engine.nvidia.child"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
        ) as proc:
            try:
                proc.stdin.write(json.dumps(request).encode())
                proc.stdin.close()
                yield from _messages(
                    proc, cancelled, 7200 if request["operation"] == "build" else 900
                )
            finally:
                if proc.poll() is None:
                    proc.kill()

    def query(self, job, operation, **payload):
        if not self.slots.acquire(blocking=False):
            raise StoreError(429, "busy", "All query slots are busy.")
        try:
            env = self._environment(job)
            with closing(
                self._run(env, {"operation": operation, **payload}, self.stop.is_set)
            ) as events:
                final = None
                for event in events:
                    if event.get("type") == "progress":
                        yield event
                    else:
                        final = event
                if final is None:
                    raise StoreError(502, "no_result", "Engine returned no result.")
                yield final
        finally:
            self.slots.release()

    def build(self, job, db):
        job_id = job["id"]
        stage = "ingesting"
        try:
            env = self._environment(job)
            db.execute(
                sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database(job)))
            )
            db.execute("INSERT INTO anchor_engine_databases VALUES (%s)", (job_id,))
            subprocess.run(
                ["/opt/migrate.sh"],
                env=env,
                check=True,
                timeout=180,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

            def cancelled():
                db.execute("SELECT 1")  # still holding the worker lease
                return (
                    self.stop.is_set()
                    or self.store.job(job_id)["status"] == "cancelled"
                )

            native = None
            with closing(self._run(env, {"operation": "build"}, cancelled)) as events:
                for event in events:
                    if "stage" in event:
                        stage = event["stage"]
                        self.store.advance(job_id, stage)
                    else:
                        native = base64.b64decode(event["native"], validate=True)
            if not native or cancelled():
                raise ValueError("Missing publication")
            self.store.publish(job_id, native)
        except Exception:  # noqa: BLE001 - persist a terminal state without sensitive diagnostics
            self.store.fail(
                job_id,
                f"Build failed while {stage}. Check source access, migrations and model configuration.",
            )

    def retire(self, db):
        rows = db.execute("""SELECT job_id::text FROM anchor_engine_databases
            WHERE job_id IS DISTINCT FROM (SELECT published FROM anchor_workspace)
            AND NOT EXISTS (SELECT FROM anchor_jobs WHERE id=job_id
                AND status IN ('ingesting','compiling','validating'))""").fetchall()
        for (job_id,) in rows:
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
                            job = self.store.claim()
                            if job:
                                self.build(job, db)
                            else:
                                self.stop.wait(1)
            except (psycopg.Error, StoreError):
                pass  # reconnect; the next lease owner recovers interrupted jobs
            self.stop.wait(3)
