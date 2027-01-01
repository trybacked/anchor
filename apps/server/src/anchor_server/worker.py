"""The build worker.

Workers share one queue in PostgreSQL. A worker claims the oldest queued build with
``FOR UPDATE SKIP LOCKED`` and holds a lease that it renews while it works. Any
number of workers, in any number of processes, can run side by side. A build whose
worker dies stops being renewed and is failed by the next worker that looks; it is
never retried automatically, because a retry can spend model budget twice.
"""

from __future__ import annotations

import socket
import threading
import traceback
from typing import Any
from uuid import UUID, uuid4

from anchor_engine import (
    BuildOptions,
    CancelledError,
    DeadlineExceeded,
    Document,
    DocumentLimits,
    EngineError,
    ProfileOptions,
    build,
)
from anchor_engine.retrieval.passages import to_bytes

from . import source_admission
from .errors import ApiError
from .runtime import Runtime

_INTERRUPTED = "Build interrupted."
_POLL_SECONDS = 1.0
_STAGES = ("ingesting", "compiling", "validating")


class _Tracker:
    """Carries one build's stage, progress and liveness between threads."""

    def __init__(self) -> None:
        self.stage = "ingesting"
        self.progress: dict[str, Any] | None = None
        self.saved: dict[str, Any] | None = None
        self.cancelled = threading.Event()
        self.finished = threading.Event()


class Worker:
    def __init__(self, runtime: Runtime, *, name: str | None = None):
        self._runtime = runtime
        self._jobs = runtime.system.jobs
        self._name = name or f"{socket.gethostname()}-{uuid4().hex[:8]}"
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        """Start the configured number of worker threads. Zero runs an API-only process."""
        for index in range(self._runtime.settings.workers):
            thread = threading.Thread(
                target=self._serve, name=f"anchor-worker-{index}", args=(index,), daemon=True
            )
            thread.start()
            self._threads.append(thread)

    def join(self, timeout: float) -> None:
        for thread in self._threads:
            thread.join(timeout=timeout)

    def _serve(self, index: int) -> None:
        stop = self._runtime.stop
        while not stop.is_set():
            try:
                worked = self.run_once(worker=f"{self._name}-{index}")
            except ApiError:
                # The store is unreachable. Wait and reconnect; leases recover the rest.
                worked = False
                stop.wait(3)
            if not worked:
                stop.wait(_POLL_SECONDS)

    def run_once(self, worker: str | None = None) -> bool:
        """Expire dead leases, then claim and run at most one build."""
        worker = worker or self._name
        self._jobs.expire()
        job = self._jobs.claim(worker, self._runtime.settings.job_lease)
        if job is None:
            return False
        self._run(job, worker)
        return True

    def _watch(self, job_id: str, worker: str, tracker: _Tracker) -> None:
        """Renew the lease and persist progress until the build ends.

        A lease that cannot be renewed means the build was cancelled or reassigned,
        so the build is told to stop at its next checkpoint.
        """
        lease = self._runtime.settings.job_lease
        ticks_per_renewal = max(1, int(lease / 3 / _POLL_SECONDS))
        tick = 0
        while not tracker.finished.wait(_POLL_SECONDS):
            tick += 1
            try:
                if tick % ticks_per_renewal == 0 and not self._jobs.heartbeat(
                    job_id, worker, lease
                ):
                    tracker.cancelled.set()
                    return
                progress = tracker.progress
                if progress is not None and progress != tracker.saved:
                    self._jobs.report(job_id, {"progress": progress})
                    tracker.saved = progress
            except ApiError:
                continue

    def _run(self, job: dict[str, Any], worker: str) -> None:
        runtime, settings = self._runtime, self._runtime.settings
        job_id = job["id"]
        tracker = _Tracker()
        store = runtime.system.scoped(UUID(job["tenant_id"]))
        request: dict[str, Any] = job["request"] or {}

        def on_progress(stage: str, step: str, completed: int, total: int) -> None:
            if stage not in _STAGES or tracker.cancelled.is_set():
                return
            # Walk the state machine one step at a time, even if a stage was skipped.
            while _STAGES.index(tracker.stage) < _STAGES.index(stage):
                following = _STAGES[_STAGES.index(tracker.stage) + 1]
                try:
                    self._jobs.advance(job_id, following)
                except ApiError:
                    # The build left the running states (cancelled, or failed by expiry).
                    tracker.cancelled.set()
                    return
                tracker.stage = following
            tracker.progress = {
                "stage": stage,
                "step": step,
                "completed": completed,
                "total": total,
            }

        watcher = threading.Thread(
            target=self._watch, args=(job_id, worker, tracker), name="anchor-lease", daemon=True
        )
        watcher.start()
        report: dict[str, Any] = {}
        check = runtime.checkpoint(settings.build_timeout, tracker.cancelled.is_set)
        try:
            with runtime.measured("build", job_id):
                models = runtime.resolver.models_for(store)
                database = (
                    runtime.open_source(store, job["source_id"]) if job["source_id"] else None
                )
                documents = [
                    Document(name=item["name"], data=item["data"], media_type=item["media_type"])
                    for item in store.documents.contents(request.get("document_ids") or [])
                ]
                result = build(
                    database=database,
                    documents=documents,
                    options=BuildOptions(
                        mode=request.get("mode", "auto"),
                        instructions=request.get("instructions") or "",
                        language=request.get("language"),
                        profile=ProfileOptions(examples=5 if settings.sample_values else 0),
                        document_limits=DocumentLimits(max_bytes=settings.max_document_bytes),
                        concurrency=settings.build_concurrency,
                    ),
                    chat=models.chat,
                    embedder=models.embedder,
                    progress=on_progress,
                    checkpoint=check,
                )
                report = {
                    "mode": result.mode,
                    "usage": result.usage.as_dict(),
                    "warnings": list(result.warnings),
                    "progress": None,
                }
                # Publishing after a cancellation or past the deadline would surprise the caller.
                check()
                self._jobs.publish(
                    job_id,
                    result.document,
                    vectors=result.embeddings.to_bytes() if result.embeddings else None,
                    passages=to_bytes(result.passages) if result.passages else None,
                    report=report,
                )
        except CancelledError:
            self._jobs.fail(job_id, _INTERRUPTED)
        except DeadlineExceeded:
            self._jobs.fail(job_id, f"Build timed out while {tracker.stage}.")
        except (EngineError, ApiError, source_admission.SourceError) as error:
            # These messages are written for callers and carry no private detail.
            self._jobs.fail(job_id, f"Build failed while {tracker.stage}: {error}")
        except Exception:  # noqa: BLE001 - a build must end in a recorded state whatever failed
            if settings.debug_errors:
                traceback.print_exc()
            self._jobs.fail(job_id, f"Build failed while {tracker.stage}.")
        finally:
            tracker.finished.set()
            watcher.join(timeout=5)
