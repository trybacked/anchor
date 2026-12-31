"""OpenAI and OpenAI-compatible endpoints (Chat Completions and Embeddings).

Chat Completions is used on purpose: it is the one wire format shared by OpenAI,
Azure OpenAI, Ollama, vLLM, LM Studio, OpenRouter, Groq, Mistral and most other
gateways, so a single adapter covers all of them through ``base_url``.

Compatible servers differ in which optional parameters they accept. The adapter
starts with the richest request and, when a server rejects one optional parameter,
steps down once and remembers the choice:

    json_schema  ->  json_object  ->  schema described in the prompt
    max_completion_tokens  <->  max_tokens
    reasoning_effort  ->  omitted
"""

from __future__ import annotations

import base64
from collections.abc import Sequence
from typing import Any

import httpx

from ..errors import ModelError
from .base import ChatRequest, ChatResponse, Finish, ModelInfo, Usage
from .schema import schema_instructions
from .transport import Transport

DEFAULT_BASE_URL = "https://api.openai.com/v1"
_EMBEDDING_BATCH = 128
_EMBEDDING_CHARS = 8000
_FORMATS = ("json_schema", "json_object", "text")


def _transport(
    provider: str,
    api_key: str | None,
    base_url: str,
    *,
    organization: str | None = None,
    timeout: float,
    max_retries: int,
    client: httpx.Client | None,
) -> Transport:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if organization:
        headers["OpenAI-Organization"] = organization
    return Transport(
        base_url,
        headers,
        provider=provider,
        timeout=timeout,
        max_retries=max_retries,
        client=client,
    )


class OpenAIChat:
    """A chat model behind the Chat Completions API."""

    def __init__(
        self,
        *,
        model: str,
        api_key: str | None = None,
        base_url: str = DEFAULT_BASE_URL,
        provider: str = "openai",
        effort: str | None = None,
        organization: str | None = None,
        timeout: float = 600.0,
        max_retries: int = 2,
        client: httpx.Client | None = None,
    ):
        self.provider = provider
        self.model = model
        self.effort = effort
        first_party = provider == "openai"
        # Only OpenAI itself is known to accept PDF file parts.
        self.supports_documents = first_party
        self._format = "json_schema"
        self._token_parameter = "max_completion_tokens" if first_party else "max_tokens"
        self._tried_tokens: set[str] = set()
        self._transport = _transport(
            provider,
            api_key,
            base_url,
            organization=organization,
            timeout=timeout,
            max_retries=max_retries,
            client=client,
        )

    def close(self) -> None:
        self._transport.close()

    def _content(self, request: ChatRequest) -> str | list[dict[str, Any]]:
        if not request.attachments:
            return request.prompt
        parts: list[dict[str, Any]] = []
        for attachment in request.attachments:
            encoded = base64.b64encode(attachment.data).decode("ascii")
            parts.append(
                {
                    "type": "file",
                    "file": {
                        "filename": attachment.name,
                        "file_data": f"data:{attachment.media_type};base64,{encoded}",
                    },
                }
            )
        parts.append({"type": "text", "text": request.prompt})
        return parts

    def _body(self, request: ChatRequest) -> dict[str, Any]:
        system = request.system
        body: dict[str, Any] = {"model": self.model}
        if request.schema is not None:
            if self._format == "json_schema":
                body["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": request.schema_name,
                        "strict": True,
                        "schema": request.schema,
                    },
                }
            else:
                system += schema_instructions(request.schema)
                if self._format == "json_object":
                    body["response_format"] = {"type": "json_object"}
        body["messages"] = [
            {"role": "system", "content": system},
            {"role": "user", "content": self._content(request)},
        ]
        if request.max_output_tokens is not None:
            body[self._token_parameter] = request.max_output_tokens
        if self.effort:
            body["reasoning_effort"] = self.effort
        return body

    def _step_down(self, body: dict[str, Any], error: ModelError) -> bool:
        """Drop one optional parameter the server refused. False when nothing is left."""
        detail = (error.detail or "").lower()
        token_parameter = self._token_parameter
        if token_parameter in body and token_parameter in detail:
            self._tried_tokens.add(token_parameter)
            fallback = {"max_tokens": "max_completion_tokens"}
            other = fallback.get(token_parameter, "max_tokens")
            if other in self._tried_tokens:
                return False
            self._token_parameter = other
            return True
        if "reasoning_effort" in body and "reasoning" in detail:
            self.effort = None
            return True
        if "response_format" in body and ("response_format" in detail or "json_schema" in detail):
            self._format = _FORMATS[_FORMATS.index(self._format) + 1]
            return True
        return False

    def complete(self, request: ChatRequest) -> ChatResponse:
        while True:
            body = self._body(request)
            try:
                data = self._transport.request(
                    "POST", "chat/completions", json=body, checkpoint=request.checkpoint
                )
            except ModelError as error:
                if error.status in (400, 422) and self._step_down(body, error):
                    continue
                raise
            return self._response(data)

    def _response(self, data: Any) -> ChatResponse:
        try:
            choice = data["choices"][0]
            message = choice["message"]
        except (KeyError, IndexError, TypeError):
            raise ModelError(f"The {self.provider} API returned an invalid response.") from None
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        usage = data.get("usage") or {}
        reason = choice.get("finish_reason")
        finish: Finish = "stop"
        if message.get("refusal") or reason == "content_filter":
            finish = "refusal"
        elif reason == "length":
            finish = "length"
        return ChatResponse(
            text=content or "",
            usage=Usage(
                requests=1,
                input_tokens=int(usage.get("prompt_tokens") or 0),
                output_tokens=int(usage.get("completion_tokens") or 0),
            ),
            finish=finish,
        )

    def list_models(self) -> list[ModelInfo]:
        data = self._transport.request("GET", "models")
        items = data.get("data", []) if isinstance(data, dict) else []
        ids = sorted(
            {str(item["id"]) for item in items if isinstance(item, dict) and item.get("id")}
        )
        return [ModelInfo(id=id) for id in ids]


class OpenAIEmbedder:
    """Embeddings from OpenAI or any endpoint that implements ``POST /embeddings``."""

    def __init__(
        self,
        *,
        model: str,
        api_key: str | None = None,
        base_url: str = DEFAULT_BASE_URL,
        provider: str = "openai",
        dimensions: int | None = None,
        timeout: float = 120.0,
        max_retries: int = 2,
        client: httpx.Client | None = None,
    ):
        self.provider = provider
        self.model = model
        self.dimensions = dimensions
        self._transport = _transport(
            provider, api_key, base_url, timeout=timeout, max_retries=max_retries, client=client
        )

    def close(self) -> None:
        self._transport.close()

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), _EMBEDDING_BATCH):
            batch = [
                text[:_EMBEDDING_CHARS] or " " for text in texts[start : start + _EMBEDDING_BATCH]
            ]
            body: dict[str, Any] = {"model": self.model, "input": batch, "encoding_format": "float"}
            if self.dimensions:
                body["dimensions"] = self.dimensions
            data = self._transport.request("POST", "embeddings", json=body)
            try:
                rows = sorted(data["data"], key=lambda row: row["index"])
                batch_vectors = [[float(x) for x in row["embedding"]] for row in rows]
            except (KeyError, TypeError, ValueError):
                raise ModelError(f"The {self.provider} API returned invalid embeddings.") from None
            if len(batch_vectors) != len(batch):
                raise ModelError(f"The {self.provider} API returned invalid embeddings.")
            vectors.extend(batch_vectors)
        return vectors
