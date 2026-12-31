"""Anthropic's Messages API for Claude models.

Three properties of the current API shape this adapter:

* Structured output goes through ``output_config.format``. Forced tool calls are
  rejected by current models, so they are never used.
* Current models always think, and thinking counts toward ``max_tokens``. The
  default budget is therefore generous, and ``effort`` (not a token budget) steers
  how much the model thinks.
* Sampling parameters are rejected by current API versions, so none are sent.
"""

from __future__ import annotations

import base64
from typing import Any

import httpx

from ..errors import ModelError
from .base import ChatRequest, ChatResponse, Finish, ModelInfo, Usage
from .schema import schema_instructions
from .transport import Transport

DEFAULT_BASE_URL = "https://api.anthropic.com"
DEFAULT_VERSION = "2026-10-21"
DEFAULT_MAX_OUTPUT_TOKENS = 16_000
_FINISH: dict[str, Finish] = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "max_tokens": "length",
    "refusal": "refusal",
}


class AnthropicChat:
    provider = "anthropic"
    supports_documents = True

    def __init__(
        self,
        *,
        model: str,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        version: str = DEFAULT_VERSION,
        effort: str | None = None,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
        timeout: float = 600.0,
        max_retries: int = 2,
        client: httpx.Client | None = None,
    ):
        self.model = model
        self.effort = effort
        self.max_output_tokens = max_output_tokens
        self._native_schema = True
        self._transport = Transport(
            base_url,
            {
                "x-api-key": api_key,
                "anthropic-version": version,
                "content-type": "application/json",
            },
            provider=self.provider,
            timeout=timeout,
            max_retries=max_retries,
            client=client,
        )

    def close(self) -> None:
        self._transport.close()

    def _content(self, request: ChatRequest) -> str | list[dict[str, Any]]:
        if not request.attachments:
            return request.prompt
        blocks: list[dict[str, Any]] = [
            {
                "type": "document",
                "title": attachment.name,
                "source": {
                    "type": "base64",
                    "media_type": attachment.media_type,
                    "data": base64.b64encode(attachment.data).decode("ascii"),
                },
            }
            for attachment in request.attachments
        ]
        blocks.append({"type": "text", "text": request.prompt})
        return blocks

    def _body(self, request: ChatRequest) -> dict[str, Any]:
        system = request.system
        output_config: dict[str, Any] = {}
        if request.schema is not None:
            if self._native_schema:
                output_config["format"] = {"type": "json_schema", "schema": request.schema}
            else:
                system += schema_instructions(request.schema)
        if self.effort:
            output_config["effort"] = self.effort
        body: dict[str, Any] = {
            "model": self.model,
            "max_tokens": request.max_output_tokens or self.max_output_tokens,
            "system": system,
            "messages": [{"role": "user", "content": self._content(request)}],
        }
        if output_config:
            body["output_config"] = output_config
        return body

    def _step_down(self, body: dict[str, Any], error: ModelError) -> bool:
        """Older models and some gateways reject parts of ``output_config``."""
        detail = (error.detail or "").lower()
        config = body.get("output_config", {})
        if "effort" in config and "effort" in detail:
            self.effort = None
            return True
        if "format" in config and any(
            word in detail for word in ("output_config", "json_schema", "schema", "format")
        ):
            self._native_schema = False
            return True
        return False

    def complete(self, request: ChatRequest) -> ChatResponse:
        while True:
            body = self._body(request)
            try:
                data = self._transport.request(
                    "POST", "v1/messages", json=body, checkpoint=request.checkpoint
                )
            except ModelError as error:
                if error.status == 400 and self._step_down(body, error):
                    continue
                raise
            return self._response(data)

    def _response(self, data: Any) -> ChatResponse:
        try:
            blocks = data["content"]
            # Thinking blocks may precede the answer: select by type, never by position.
            texts = [b["text"] for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
            usage = data.get("usage") or {}
        except (KeyError, TypeError, AttributeError):
            raise ModelError("The anthropic API returned an invalid response.") from None
        input_tokens = sum(
            int(usage.get(key) or 0)
            for key in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
        )
        return ChatResponse(
            text=texts[-1] if texts else "",
            usage=Usage(
                requests=1,
                input_tokens=input_tokens,
                output_tokens=int(usage.get("output_tokens") or 0),
            ),
            finish=_FINISH.get(str(data.get("stop_reason")), "invalid"),
        )

    def list_models(self) -> list[ModelInfo]:
        models: list[ModelInfo] = []
        after: str | None = None
        for _ in range(20):
            params: dict[str, Any] = {"limit": 100}
            if after:
                params["after_id"] = after
            page = self._transport.request("GET", "v1/models", params=params)
            items = page.get("data", []) if isinstance(page, dict) else []
            for item in items:
                if isinstance(item, dict) and item.get("id"):
                    models.append(ModelInfo(id=str(item["id"]), name=item.get("display_name")))
            after = page.get("last_id") if isinstance(page, dict) else None
            if not (isinstance(page, dict) and page.get("has_more") and after):
                break
        return models
