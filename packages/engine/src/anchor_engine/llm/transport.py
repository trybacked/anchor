"""One HTTP client for every provider: timeouts, bounded retries, safe errors."""

from __future__ import annotations

import random
import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx

from ..errors import (
    ModelAuthenticationError,
    ModelError,
    ModelRateLimited,
)
from .base import Checkpoint

RETRYABLE_STATUS = frozenset({408, 409, 429})
MAX_RETRY_AFTER = 60.0


def _provider_message(response: httpx.Response) -> str:
    """Best-effort provider diagnostic. Stored privately, never shown to callers."""
    try:
        body = response.json()
    except ValueError:
        return response.text[:500]
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        parts = [str(error.get(k)) for k in ("type", "code", "param", "message") if error.get(k)]
        return " | ".join(parts)[:1000]
    if isinstance(error, str):
        return error[:1000]
    return str(body)[:500]


def _retry_after(response: httpx.Response) -> float | None:
    try:
        value = float(response.headers.get("retry-after", ""))
    except ValueError:
        return None
    return min(max(value, 0.0), MAX_RETRY_AFTER)


class Transport:
    """Sends JSON requests to one provider origin.

    Retries connection failures and the statuses providers document as transient,
    honoring ``retry-after`` and ``x-should-retry``. Errors raised from here carry a
    fixed public message; the provider's own text is kept in ``detail``.
    """

    def __init__(
        self,
        base_url: str,
        headers: Mapping[str, str],
        *,
        provider: str,
        timeout: float = 600.0,
        max_retries: int = 2,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.provider = provider
        self._base_url = base_url.rstrip("/")
        self._headers = dict(headers)
        self._max_retries = max_retries
        self._sleep = sleep
        self._owned = client is None
        self._client = client or httpx.Client(
            timeout=httpx.Timeout(timeout, connect=10.0),
            follow_redirects=False,
            trust_env=True,
        )

    def close(self) -> None:
        if self._owned:
            self._client.close()

    def _delay(self, attempt: int, response: httpx.Response | None) -> float:
        hinted = _retry_after(response) if response is not None else None
        if hinted is not None:
            return hinted
        # Jitter spreads retries out; it has no security role.
        return min(8.0, 0.5 * 2**attempt) * random.uniform(0.75, 1.25)  # noqa: S311

    def _failure(self, response: httpx.Response) -> ModelError:
        status = response.status_code
        detail = _provider_message(response)
        name = self.provider
        if status in (401, 403):
            return ModelAuthenticationError(
                f"The {name} API rejected the configured credentials.",
                status=status,
                detail=detail,
            )
        if status == 429:
            return ModelRateLimited(
                f"The {name} API rate limit or quota was reached.",
                status=status,
                retryable=True,
                detail=detail,
            )
        if status == 404:
            return ModelError(
                f"The {name} API did not find the configured model or endpoint.",
                status=status,
                detail=detail,
            )
        if status >= 500 or status in RETRYABLE_STATUS:
            return ModelError(
                f"The {name} API is temporarily unavailable.",
                status=status,
                retryable=True,
                detail=detail,
            )
        return ModelError(f"The {name} API rejected the request.", status=status, detail=detail)

    def request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: Mapping[str, Any] | None = None,
        checkpoint: Checkpoint | None = None,
    ) -> Any:
        url = f"{self._base_url}/{path.lstrip('/')}"
        attempt = 0
        while True:
            if checkpoint is not None:
                checkpoint()
            response: httpx.Response | None = None
            try:
                response = self._client.request(
                    method, url, json=json, params=params, headers=self._headers
                )
            except httpx.TimeoutException:
                error: ModelError = ModelError(
                    f"The {self.provider} API timed out.", retryable=True
                )
            except httpx.HTTPError:
                error = ModelError(f"Cannot reach the {self.provider} API.", retryable=True)
            else:
                if response.is_success:
                    try:
                        return response.json()
                    except ValueError:
                        raise ModelError(
                            f"The {self.provider} API returned an invalid response."
                        ) from None
                error = self._failure(response)
                advice = response.headers.get("x-should-retry")
                if advice == "false":
                    error.retryable = False
                elif advice == "true":
                    error.retryable = True
            if not error.retryable or attempt >= self._max_retries:
                raise error
            self._sleep(self._delay(attempt, response))
            attempt += 1
