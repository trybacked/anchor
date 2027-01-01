"""Process-wide services shared by the API and the worker.

Holds what must exist once per process: the store, the model resolver, the cache
of parsed ontologies, the query concurrency limit and the shutdown signal.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from functools import cached_property
from typing import Any
from urllib.parse import urlsplit

from anchor_engine import (
    CancelledError,
    DeadlineExceeded,
    Embeddings,
    EngineError,
    Ontology,
    Overview,
    Passage,
    PostgresSource,
    SearchIndex,
    from_yaml,
    overview,
)
from anchor_engine.retrieval import passages as stored_passages

from . import source_admission
from .errors import ApiError
from .models import ModelResolver
from .settings import Settings
from .store import Store

_CACHED_ONTOLOGIES = 16
_KEPT_OVERVIEWS = 8


@dataclass(frozen=True)
class Published:
    """A published build, parsed and indexed once and then shared by requests."""

    job: dict[str, Any]
    ontology: Ontology
    index: SearchIndex

    @cached_property
    def terms(self) -> dict[str, dict[str, Any]]:
        """Terms as served, each with the metrics it owns. Prepared once, then shared."""
        owned: dict[str, list[dict[str, Any]]] = {}
        for metric in self.ontology.metrics:
            if metric.term:
                owned.setdefault(metric.term, []).append(metric.model_dump(mode="json"))
        return {
            term.id: {**term.model_dump(mode="json"), "metrics": owned.get(term.id, [])}
            for term in self.ontology.terms
        }

    def overview(self, budget: int) -> Overview:
        """Every agent asks for the same one when it starts: it is written once."""
        kept = self._overviews.get(budget)
        if kept is None:
            kept = overview(self.ontology, budget=budget)
            if len(self._overviews) < _KEPT_OVERVIEWS:
                self._overviews[budget] = kept
        return kept

    @cached_property
    def _overviews(self) -> dict[int, Overview]:
        return {}


class Runtime:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        env: Mapping[str, str] | None = None,
    ):
        self.settings = settings
        self.store = store
        self.system = store.system()
        self.resolver = ModelResolver(settings, os.environ if env is None else env)
        self.stop = threading.Event()
        self._slots = threading.BoundedSemaphore(settings.max_queries)
        self._published: OrderedDict[str, Published] = OrderedDict()
        self._lock = threading.Lock()

    def close(self) -> None:
        self.stop.set()
        self.resolver.close()
        self.store.close()

    # --- Published ontologies ------------------------------------------------

    def published(self, store: Store) -> Published:
        """The workspace's published ontology, or 409 when nothing is published."""
        job = store.jobs.current()
        if job is None:
            raise ApiError(409, "not_ready", "Publish a successful build first.")
        with self._lock:
            cached = self._published.get(job["id"])
            if cached is not None:
                self._published.move_to_end(job["id"])
                return cached
        ontology = from_yaml(store.jobs.export(job["digest"]))
        embeddings: Embeddings | None = None
        passages: list[Passage] = []
        vectors, texts = store.jobs.search_data(job["id"])
        # Corrupt search data must not take the ontology down: search works with less.
        if vectors is not None:
            with suppress(EngineError):
                embeddings = Embeddings.from_bytes(vectors)
        if texts is not None:
            with suppress(EngineError):
                passages = stored_passages.from_bytes(texts)
        index = SearchIndex(ontology, embeddings, passages)
        loaded = Published(job=job, ontology=ontology, index=index)
        with self._lock:
            self._published[job["id"]] = loaded
            while len(self._published) > _CACHED_ONTOLOGIES:
                self._published.popitem(last=False)
        return loaded

    # --- Sources -------------------------------------------------------------

    def open_source(self, store: Store, source_id: str) -> PostgresSource:
        """Connect to a registered source after re-checking that it is still admissible.

        Grants and the allowlist are checked again on every use, including after a
        redeploy, because registration only proves the state at that moment.
        """
        url = store.sources.credential(source_id)
        checked = source_admission.validate(
            urlsplit(url)._replace(query="").geturl(),
            store.tenants.allowed_sources(source_id),
        )
        if checked["engine_url"] != url:
            raise ApiError(409, "source_moved", "Source address changed. Re-register the source.")
        return PostgresSource(url, name=checked["database"])

    # --- Limits --------------------------------------------------------------

    @contextmanager
    def query_slot(self) -> Iterator[None]:
        """Bound concurrent searches and questions. Never queues: a full server says so."""
        if not self._slots.acquire(blocking=False):
            raise ApiError(429, "busy", "All query slots are busy.")
        try:
            yield
        finally:
            self._slots.release()

    def checkpoint(
        self, seconds: float, cancelled: Callable[[], bool] | None = None
    ) -> Callable[[], None]:
        """A function that raises once the deadline passes or the operation is cancelled."""
        deadline = time.monotonic() + seconds

        def check() -> None:
            if self.stop.is_set() or (cancelled is not None and cancelled()):
                raise CancelledError()
            if time.monotonic() >= deadline:
                raise DeadlineExceeded()

        return check

    # --- Observability -------------------------------------------------------

    def log(self, **event: Any) -> None:
        """One structured line on stdout. Only when the operator opted in, and never
        with request content: no paths, bodies, SQL, rows or prompts."""
        if self.settings.usage_logs:
            with suppress(OSError, ValueError):
                print(json.dumps(event), flush=True)  # noqa: T201 - opt-in usage log

    @contextmanager
    def measured(self, operation: str, build_id: str) -> Iterator[None]:
        started = time.monotonic()
        status = "failed"
        try:
            yield
            status = "success"
        except GeneratorExit:
            status = "cancelled"
            raise
        except CancelledError:
            status = "cancelled"
            raise
        except DeadlineExceeded:
            status = "timeout"
            raise
        except ApiError as error:
            status = "busy" if error.code == "busy" else "failed"
            raise
        finally:
            self.log(
                build_id=build_id,
                operation=operation,
                status=status,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
