"""The synchronous Anchor client. One method per REST operation."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from os import PathLike
from pathlib import Path
from typing import Any, Self, TypeVar
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ValidationError

from .config import resolve, timeout_seconds
from .errors import (
    AnchorTimeout,
    APIError,
    ConfigurationError,
    IntegrityError,
    ProtocolError,
    StreamError,
    TransportError,
    api_error,
)
from .models import (
    Answer,
    AvailableModels,
    Build,
    Context,
    Document,
    Json,
    Metric,
    ModelSettings,
    Overview,
    Page,
    Progress,
    Readiness,
    Relationship,
    Result,
    Rule,
    Source,
    Term,
)

M = TypeVar("M", bound=BaseModel)


def _segment(value: str) -> str:
    if not value or value in (".", ".."):
        raise ConfigurationError("Invalid identifier.")
    return quote(value, safe="")


def _api_error(response: httpx.Response) -> APIError:
    try:
        body = response.read()
        error = json.loads(body)["error"]
    except (ValueError, KeyError, TypeError):
        error = {}
    if not isinstance(error, dict):
        error = {}
    code = error.get("code")
    request_id = response.headers.get("X-Request-ID") or error.get("request_id")
    key = response.request.headers.get("authorization", "").removeprefix("Bearer ")

    def safe_field(value: object, pattern: str) -> str | None:
        if (
            isinstance(value, str)
            and re.fullmatch(pattern, value)
            and not (value.lower().startswith("anchor_") or (key and key in value))
        ):
            return value
        return None

    return api_error(
        response.status_code,
        safe_field(code, r"[a-z][a-z0-9_]{0,63}"),
        safe_field(request_id, r"[A-Za-z0-9_-]{1,80}"),
    )


@contextmanager
def _safe_response() -> Iterator[None]:
    try:
        yield
    except httpx.TimeoutException:
        raise AnchorTimeout(
            "Anchor request timed out. Check connectivity or increase the timeout."
        ) from None
    except (httpx.HTTPError, httpx.InvalidURL):
        raise TransportError(
            "Cannot reach Anchor. Check ANCHOR_BASE_URL and connectivity."
        ) from None
    except (ValidationError, ValueError, TypeError):
        raise ProtocolError("Invalid Anchor response.") from None


class Anchor:
    """Client for one Anchor workspace.

    Reads ``ANCHOR_API_KEY`` and ``ANCHOR_BASE_URL`` unless given explicitly.
    Requests never follow redirects and are never retried automatically.
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        *,
        timeout: float | None = None,
        transport: httpx.BaseTransport | None = None,
    ):
        key, endpoint = resolve(api_key, base_url)
        self.timeout = timeout_seconds(timeout)
        self._http = httpx.Client(
            base_url=endpoint,
            headers={"Authorization": f"Bearer {key}"},
            follow_redirects=False,
            trust_env=False,
            transport=transport,
            timeout=self.timeout,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        with _safe_response():
            response = self._http.request(method, path, **kwargs)
            if not response.is_success:
                raise _api_error(response)
            return response

    def _read(self, model: type[M], path: str, method: str = "GET", **kwargs: Any) -> M:
        response = self._request(method, path, **kwargs)
        with _safe_response():
            return model.model_validate_json(response.content)

    def _page(self, model: type[M], path: str, skip: int, limit: int) -> M:
        return self._read(model, path, params={"skip": skip, "limit": limit})

    # --- Sources -------------------------------------------------------------

    def connect(self, url: str) -> Source:
        """Register a read-only PostgreSQL source. The URL is a secret."""
        return self._read(Source, "sources", "POST", json={"url": url})

    def sources(self, skip: int = 0, limit: int = 50) -> Page[Source]:
        return self._page(Page[Source], "sources", skip, limit)

    def source(self, id: str) -> Source:
        return self._read(Source, f"sources/{_segment(id)}")

    def remove_source(self, id: str) -> None:
        self._request("DELETE", f"sources/{_segment(id)}")

    # --- Documents -----------------------------------------------------------

    def upload(
        self,
        file: str | PathLike[str] | bytes,
        *,
        name: str | None = None,
        media_type: str | None = None,
    ) -> Document:
        """Upload a document to learn from: PDF, Word, PowerPoint, Excel, HTML, Markdown, text.

        Pass a path, or bytes together with ``name``. The server picks the parser from
        the file name and content; ``media_type`` only matters for a name without a
        recognized extension. Uploading the same bytes again returns the existing document.
        """
        if isinstance(file, bytes):
            if not name:
                raise ConfigurationError("Pass name= when uploading bytes.")
            data = file
        else:
            path = Path(file)
            try:
                data = path.read_bytes()
            except OSError:
                raise ConfigurationError("Cannot read the file to upload.") from None
            name = name or path.name
        return self._read(
            Document,
            "documents",
            "POST",
            params={"name": name},
            content=data,
            headers={"Content-Type": media_type or "application/octet-stream"},
        )

    def documents(self, skip: int = 0, limit: int = 50) -> Page[Document]:
        return self._page(Page[Document], "documents", skip, limit)

    def document(self, id: str) -> Document:
        return self._read(Document, f"documents/{_segment(id)}")

    def remove_document(self, id: str) -> None:
        self._request("DELETE", f"documents/{_segment(id)}")

    # --- Builds --------------------------------------------------------------

    def _job(self, method: str, path: str, **kwargs: Any) -> Build:
        job = self._read(Build, path, method, **kwargs)
        job._poll = self._status
        return job

    def build(
        self,
        source_id: str | None = None,
        *,
        document_ids: Sequence[str] | None = None,
        mode: str | None = None,
        instructions: str | None = None,
        language: str | None = None,
        idempotency_key: str | None = None,
    ) -> Build:
        """Start a build from a source, documents or both.

        ``document_ids=None`` uses every uploaded document; ``[]`` uses none.
        ``mode`` is ``auto`` (default), ``llm`` or ``deterministic``.
        """
        body: dict[str, Any] = {}
        if source_id is not None:
            body["source_id"] = source_id
        if document_ids is not None:
            body["document_ids"] = list(document_ids)
        for key, value in (("mode", mode), ("instructions", instructions), ("language", language)):
            if value is not None:
                body[key] = value
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key else {}
        return self._job("POST", "builds", json=body, headers=headers)

    def builds(self, skip: int = 0, limit: int = 50) -> Page[Build]:
        """Builds of this workspace, newest first."""
        return self._page(Page[Build], "builds", skip, limit)

    def _status(self, id: str, remaining: float) -> Build:
        return self._job("GET", f"builds/{_segment(id)}", timeout=min(self.timeout, remaining))

    def status(self, id: str) -> Build:
        return self._status(id, self.timeout)

    def cancel(self, id: str) -> Build:
        return self._job("DELETE", f"builds/{_segment(id)}")

    def readiness(self) -> Readiness:
        return self._read(Readiness, "readiness")

    # --- Ontology ------------------------------------------------------------

    def ontology(self) -> Json:
        """The complete published ontology document."""
        response = self._request("GET", "ontology")
        with _safe_response():
            document = response.json()
            if not isinstance(document, dict):
                raise ProtocolError("Expected an ontology document.")
            return document

    def terms(self, skip: int = 0, limit: int = 50) -> Page[Term]:
        return self._page(Page[Term], "ontology/terms", skip, limit)

    def get(self, term_id: str) -> Term:
        return self._read(Term, f"ontology/terms/{_segment(term_id)}")

    def relationships(self, skip: int = 0, limit: int = 50) -> Page[Relationship]:
        return self._page(Page[Relationship], "ontology/relationships", skip, limit)

    def metrics(self, skip: int = 0, limit: int = 50) -> Page[Metric]:
        return self._page(Page[Metric], "ontology/metrics", skip, limit)

    def rules(self, skip: int = 0, limit: int = 50) -> Page[Rule]:
        return self._page(Page[Rule], "ontology/rules", skip, limit)

    def search(self, query: str, limit: int = 50) -> Page[Term]:
        return self._read(Page[Term], "search", "POST", json={"query": query, "limit": limit})

    def overview(self, budget: int | None = None) -> Overview:
        """The ontology at a glance: read it once when an agent starts.

        A small ontology comes whole and ``complete`` is true: nothing else needs to be
        looked up. A large one comes as a map, to use with :meth:`context`. ``budget``
        is the longest text to return, in characters.
        """
        params = {} if budget is None else {"budget": budget}
        return self._read(Overview, "overview", params=params)

    def context(self, question: str, budget: int | None = None) -> Context:
        """Everything an agent needs to know for a question, as a short text.

        Definitions, measures with their SQL, rules in force, tables, joins and
        document passages, each with its source. No chat model is called. ``budget``
        is the longest text to return, in characters.
        """
        body: dict[str, Any] = {"question": question}
        if budget is not None:
            body["budget"] = budget
        return self._read(Context, "context", "POST", json=body)

    def ask(self, question: str) -> Answer:
        return self._read(Answer, "ask", "POST", json={"question": question, "stream": False})

    def stream(self, question: str) -> Iterator[Progress | Result]:
        """Ask with progress events. Consume the iterator to the end to confirm completion."""
        payload = {"question": question, "stream": True}
        with (
            _safe_response(),
            self._http.stream(
                "POST", "ask", json=payload, headers={"Accept": "text/event-stream"}
            ) as response,
        ):
            if not response.is_success:
                raise _api_error(response)
            completed = False
            for line in response.iter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]" and completed:
                    return
                if completed or data == "[DONE]":
                    break
                event = json.loads(data)
                if not isinstance(event, dict):
                    break
                if event.get("type") == "error":
                    code = event.get("code")
                    safe = isinstance(code, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", code)
                    raise StreamError(code if safe else None)
                if event.get("type") == "result":
                    completed = True
                    yield Result.model_validate(event)
                else:
                    yield Progress.model_validate(event)
            raise ProtocolError("Incomplete or invalid Anchor stream.")

    def export(self, digest: str | None = None) -> bytes:
        """The published YAML bytes, verified against the server's SHA-256."""
        payload = {} if digest is None else {"digest": digest}
        response = self._request("POST", "export", json=payload)
        expected = response.headers.get("X-Content-SHA256", "").lower()
        if hashlib.sha256(response.content).hexdigest() != expected or (
            digest is not None and expected != digest
        ):
            raise IntegrityError("Export checksum missing or incorrect.")
        return response.content

    # --- Models --------------------------------------------------------------

    def models(self) -> ModelSettings:
        """The models in effect for this workspace. Keys are never returned."""
        return self._read(ModelSettings, "settings/models")

    def configure_models(
        self,
        *,
        chat: dict[str, Any] | None = None,
        embedding: dict[str, Any] | None = None,
    ) -> ModelSettings:
        """Connect a provider key and choose models for this workspace.

        ``chat`` takes ``provider`` (``openai``, ``anthropic`` or ``openai-compatible``),
        ``model`` and ``api_key``, plus optional ``base_url`` and ``effort``.
        ``embedding`` takes ``model`` and optionally ``provider``, ``api_key``,
        ``base_url`` and ``dimensions``. Omit ``api_key`` to keep the stored one.
        Keys are stored encrypted on the server and never returned.
        """
        body = {name: value for name, value in (("chat", chat), ("embedding", embedding)) if value}
        return self._read(ModelSettings, "settings/models", "PUT", json=body)

    def reset_models(self) -> None:
        """Forget this workspace's model settings and return to the server defaults."""
        self._request("DELETE", "settings/models")

    def available_models(
        self,
        *,
        provider: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
    ) -> AvailableModels:
        """Model ids a provider offers to a key.

        Without arguments, lists the models of the provider this workspace already
        uses. With ``provider`` (and usually ``api_key``), checks that key and lists
        its models without storing anything: call this first, then save the choice
        with :meth:`configure_models`.
        """
        if provider is None:
            if api_key is not None or base_url is not None:
                raise ConfigurationError("Pass provider= together with api_key= or base_url=.")
            return self._read(AvailableModels, "settings/models/available")
        body = {"provider": provider, "api_key": api_key, "base_url": base_url}
        return self._read(
            AvailableModels,
            "settings/models/available",
            "POST",
            json={name: value for name, value in body.items() if value is not None},
        )
