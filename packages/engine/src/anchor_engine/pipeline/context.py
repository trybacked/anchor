"""What a build carries from stage to stage: options, models, progress and limits."""

from __future__ import annotations

import datetime
import threading
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from typing import Literal, TypeVar

from pydantic import BaseModel

from ..documents.base import DocumentLimits
from ..errors import ModelsNotConfigured
from ..llm import generate
from ..llm.base import Attachment, ChatModel, Checkpoint, Embedder, UsageLedger
from ..sources.base import ProfileOptions

T = TypeVar("T")
R = TypeVar("R")
M = TypeVar("M", bound=BaseModel)

Mode = Literal["auto", "deterministic", "llm"]
Stage = Literal["ingesting", "compiling", "validating"]
ProgressCallback = Callable[[str, str, int, int], None]


@dataclass(frozen=True)
class BuildOptions:
    """Everything a caller can decide about a build."""

    # ``auto`` uses a model when one is configured and heuristics otherwise.
    mode: Mode = "auto"
    name: str = ""
    # Business context from the operator, for example the industry or the currency.
    instructions: str = ""
    # Language for names and definitions. Default: follow the source material.
    language: str | None = None
    profile: ProfileOptions = field(default_factory=ProfileOptions)
    document_limits: DocumentLimits = field(default_factory=DocumentLimits)
    chunk_chars: int = 6000
    # Model requests issued in parallel.
    concurrency: int = 4
    # Propose joins the schema does not declare, kept only when the data agrees.
    infer_foreign_keys: bool = True
    metrics: bool = True
    # Metrics the model may add on its own for each group of related tables. The ones
    # that documents define are always written.
    max_metrics: int = 8


def _no_progress(stage: str, step: str, completed: int, total: int) -> None:
    return None


def _no_checkpoint() -> None:
    return None


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


@dataclass
class BuildContext:
    options: BuildOptions
    chat: ChatModel | None = None
    embedder: Embedder | None = None
    progress: ProgressCallback = _no_progress
    # Raises to stop the build: called between model requests and database reads.
    checkpoint: Checkpoint = _no_checkpoint
    clock: Callable[[], datetime.datetime] = _now
    ledger: UsageLedger = field(default_factory=UsageLedger)
    warnings: list[str] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def uses_model(self) -> bool:
        if self.options.mode == "deterministic":
            return False
        if self.chat is None:
            if self.options.mode == "llm":
                raise ModelsNotConfigured()
            return False
        return True

    def warn(self, message: str) -> None:
        with self._lock:
            if message not in self.warnings:
                self.warnings.append(message)

    def ask(
        self,
        *,
        system: str,
        prompt: str,
        output: type[M],
        attachments: Sequence[Attachment] = (),
    ) -> M:
        """One typed model request, counted and cancellable."""
        if self.chat is None:
            raise ModelsNotConfigured()
        return generate(
            self.chat,
            system=system,
            prompt=prompt,
            output=output,
            attachments=attachments,
            ledger=self.ledger,
            checkpoint=self.checkpoint,
        )

    def map(
        self,
        function: Callable[[T], R],
        items: Iterable[T],
        *,
        stage: Stage,
        step: str,
    ) -> list[R]:
        """Apply ``function`` to every item on a bounded pool, keeping order.

        Progress is reported as items finish. The first exception cancels work that
        has not started and is raised to the caller.
        """
        pending = list(items)
        total = len(pending)
        self.progress(stage, step, 0, total)
        if not pending:
            return []
        done = 0

        def run(item: T) -> R:
            nonlocal done
            self.checkpoint()
            result = function(item)
            with self._lock:
                done += 1
                self.progress(stage, step, done, total)
            return result

        workers = max(1, min(self.options.concurrency, total))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="anchor-build") as pool:
            futures = [pool.submit(run, item) for item in pending]
            finished, unfinished = wait(futures, return_when=FIRST_EXCEPTION)
            failed = next((f for f in finished if f.exception() is not None), None)
            if failed is not None:
                for future in unfinished:
                    future.cancel()
                raise failed.exception()  # type: ignore[misc]
            return [future.result() for future in futures]
