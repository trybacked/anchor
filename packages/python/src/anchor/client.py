from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Self, TypeVar
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ValidationError

from .config import resolve, timeout_seconds
from .errors import (
    AnchorError,
    AnchorTimeout,
    APIError,
    ConfigurationError,
    IntegrityError,
    ProtocolError,
    TransportError,
    api_error,
)
from .models import (
    Answer,
    Build,
    Document,
    Page,
    Progress,
    Readiness,
    Relationship,
    Result,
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
        if isinstance(value, str) and re.fullmatch(pattern, value) and not (
            value.lower().startswith("anchor_") or (key and key in value)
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

    def connect(self, url: str) -> Source:
        return self._read(Source, "sources", "POST", json={"url": url})

    def sources(self, skip: int = 0, limit: int = 50) -> Page[Source]:
        return self._read(
            Page[Source], "sources", params={"skip": skip, "limit": limit}
        )

    def source(self, id: str) -> Source:
        return self._read(Source, f"sources/{_segment(id)}")

    def remove_source(self, id: str) -> None:
        self._request("DELETE", f"sources/{_segment(id)}")

    def _job(self, method: str, path: str, **kwargs: Any) -> Build:
        job = self._read(Build, path, method, **kwargs)
        job._poll = self._status
        return job

    def build(self, source_id: str, *, idempotency_key: str | None = None) -> Build:
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key else {}
        return self._job(
            "POST", "builds", json={"source_id": source_id}, headers=headers
        )

    def _status(self, id: str, remaining: float) -> Build:
        return self._job(
            "GET", f"builds/{_segment(id)}", timeout=min(self.timeout, remaining)
        )

    def status(self, id: str) -> Build:
        return self._status(id, self.timeout)

    def cancel(self, id: str) -> Build:
        return self._job("DELETE", f"builds/{_segment(id)}")

    def readiness(self) -> Readiness:
        return self._read(Readiness, "readiness")

    def ontology(self) -> Document:
        response = self._request("GET", "ontology")
        with _safe_response():
            document = response.json()
            if not isinstance(document, dict):
                raise ProtocolError("Expected an ontology document.")
            return document

    def terms(self, skip: int = 0, limit: int = 50) -> Page[Term]:
        return self._read(
            Page[Term], "ontology/terms", params={"skip": skip, "limit": limit}
        )

    def relationships(self, skip: int = 0, limit: int = 50) -> Page[Relationship]:
        return self._read(
            Page[Relationship],
            "ontology/relationships",
            params={"skip": skip, "limit": limit},
        )

    def get(self, term_id: str) -> Term:
        return self._read(Term, f"ontology/terms/{_segment(term_id)}")

    def search(self, query: str, limit: int = 50) -> Page[Term]:
        return self._read(
            Page[Term], "search", "POST", json={"query": query, "limit": limit}
        )

    def ask(self, question: str) -> Answer:
        return self._read(
            Answer, "ask", "POST", json={"question": question, "stream": False}
        )

    def stream(self, question: str) -> Iterator[Progress | Result]:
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
                    raise AnchorError("Anchor stream reported an error.")
                if event.get("type") == "result":
                    completed = True
                    yield Result.model_validate(event)
                else:
                    yield Progress.model_validate(event)
            raise ProtocolError("Incomplete or invalid Anchor stream.")

    def export(self, digest: str | None = None) -> bytes:
        payload = {} if digest is None else {"digest": digest}
        response = self._request("POST", "export", json=payload)
        expected = response.headers.get("X-Content-SHA256", "").lower()
        if hashlib.sha256(response.content).hexdigest() != expected or (
            digest is not None and expected != digest
        ):
            raise IntegrityError("Export checksum missing or incorrect.")
        return response.content
