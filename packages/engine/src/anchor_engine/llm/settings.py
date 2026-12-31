"""Which models to use, from the environment or from stored workspace settings."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, Self
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, model_validator

from ..errors import ConfigurationError
from .anthropic import DEFAULT_BASE_URL as ANTHROPIC_BASE_URL
from .anthropic import DEFAULT_VERSION, AnthropicChat
from .base import ChatModel, Embedder, ModelInfo
from .openai import DEFAULT_BASE_URL as OPENAI_BASE_URL
from .openai import OpenAIChat, OpenAIEmbedder

ChatProvider = Literal["openai", "anthropic", "openai-compatible"]
EmbeddingProvider = Literal["openai", "openai-compatible"]
Effort = Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"]

_OPENAI_NAMES = re.compile(r"^(gpt-|chatgpt-|o[0-9])")


def infer_provider(model: str) -> ChatProvider | None:
    """Recognize first-party model families so a model name alone is enough."""
    name = model.lower()
    if name.startswith("claude"):
        return "anthropic"
    if _OPENAI_NAMES.match(name):
        return "openai"
    return None


def _problems(error: ValidationError) -> str:
    """What is wrong with some settings, without echoing the input: it holds secrets."""
    found = []
    for item in error.errors(include_input=False, include_url=False)[:5]:
        where = ".".join(str(part) for part in item["loc"])
        message = str(item["msg"]).removeprefix("Value error, ")
        found.append(f"{where}: {message}" if where else message)
    return "; ".join(found)


def _endpoint(value: str | None) -> str | None:
    if value is None:
        return None
    url = urlsplit(value)
    if url.scheme not in ("http", "https") or not url.hostname or url.username or url.query:
        raise ValueError("base_url must be an http(s) URL without credentials or a query")
    return value.rstrip("/")


class _Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str = Field(min_length=1, max_length=200)
    api_key: SecretStr | None = None
    base_url: str | None = None

    def _check(self, provider: str) -> None:
        self.base_url = _endpoint(self.base_url)
        if provider == "openai-compatible":
            if not self.base_url:
                raise ValueError("openai-compatible requires base_url")
        elif self.api_key is None or not self.api_key.get_secret_value().strip():
            raise ValueError(f"{provider} requires an API key")

    def _key(self) -> str | None:
        return self.api_key.get_secret_value().strip() if self.api_key else None


class ChatSettings(_Settings):
    provider: ChatProvider
    effort: Effort | None = None
    max_output_tokens: int | None = Field(default=None, ge=256, le=128_000)
    # Anthropic only: overrides the ``anthropic-version`` header.
    api_version: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")

    @model_validator(mode="after")
    def _validate(self) -> Self:
        self._check(self.provider)
        return self

    def build(self, client: httpx.Client | None = None) -> AnthropicChat | OpenAIChat:
        if self.provider == "anthropic":
            options: dict[str, Any] = {}
            if self.max_output_tokens:
                options["max_output_tokens"] = self.max_output_tokens
            return AnthropicChat(
                model=self.model,
                api_key=self._key() or "",
                base_url=self.base_url or ANTHROPIC_BASE_URL,
                version=self.api_version or DEFAULT_VERSION,
                effort=self.effort,
                client=client,
                **options,
            )
        return OpenAIChat(
            model=self.model,
            api_key=self._key(),
            base_url=self.base_url or OPENAI_BASE_URL,
            provider=self.provider,
            effort=self.effort,
            client=client,
        )


class EmbeddingSettings(_Settings):
    provider: EmbeddingProvider = "openai"
    dimensions: int | None = Field(default=None, ge=8, le=8192)

    @model_validator(mode="after")
    def _validate(self) -> Self:
        self._check(self.provider)
        return self

    def build(self, client: httpx.Client | None = None) -> Embedder:
        return OpenAIEmbedder(
            model=self.model,
            api_key=self._key(),
            base_url=self.base_url or OPENAI_BASE_URL,
            provider=self.provider,
            dimensions=self.dimensions,
            client=client,
        )


def available_models(
    provider: ChatProvider,
    *,
    api_key: str | None = None,
    base_url: str | None = None,
    api_version: str | None = None,
) -> list[ModelInfo]:
    """The chat models a key can use, so a caller can pick one before saving anything.

    Raises :class:`ModelAuthenticationError` when the provider rejects the key, which
    makes this the cheapest way to check a key.
    """
    try:
        settings = ChatSettings(
            provider=provider,
            # Listing needs a client, not a model. The placeholder is never sent.
            model="unspecified",
            api_key=SecretStr(api_key) if api_key else None,
            base_url=base_url,
            api_version=api_version,
        )
    except ValidationError as exc:
        raise ConfigurationError(f"Invalid model settings: {_problems(exc)}") from None
    client = settings.build()
    try:
        return client.list_models()
    finally:
        client.close()


@dataclass(frozen=True)
class Models:
    """The live model clients for one operation. Either may be absent."""

    chat: ChatModel | None = None
    embedder: Embedder | None = None

    def close(self) -> None:
        for client in (self.chat, self.embedder):
            close = getattr(client, "close", None)
            if close is not None:
                close()


class ModelSettings(BaseModel):
    """Chat and embedding configuration. Both are optional and independent.

    Without a chat model the engine still works deterministically: it catalogs the
    schema and builds a searchable ontology, but it cannot write definitions,
    read documents with judgment or answer questions.
    """

    model_config = ConfigDict(extra="forbid")

    chat: ChatSettings | None = None
    embedding: EmbeddingSettings | None = None

    @classmethod
    def parse(cls, data: Any) -> Self:
        """Validate untrusted settings, reporting problems without echoing secrets."""
        try:
            return cls.model_validate(data)
        except ValidationError as exc:
            raise ConfigurationError(f"Invalid model settings: {_problems(exc)}") from None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Self:
        """Read ``ANCHOR_LLM_*`` and ``ANCHOR_EMBEDDING_*`` (default: the process environment).

        A model is enabled only when its ``*_MODEL`` variable is set. Provider keys
        fall back to the conventional ``OPENAI_API_KEY`` and ``ANTHROPIC_API_KEY``.
        """
        variables = os.environ if env is None else env

        def get(name: str) -> str | None:
            value = variables.get(name, "").strip()
            return value or None

        data: dict[str, Any] = {}
        model = get("ANCHOR_LLM_MODEL")
        if model:
            base_url = get("ANCHOR_LLM_BASE_URL")
            provider = get("ANCHOR_LLM_PROVIDER") or (
                "openai-compatible" if base_url else infer_provider(model)
            )
            if provider is None:
                raise ConfigurationError(
                    "Set ANCHOR_LLM_PROVIDER to openai, anthropic or openai-compatible."
                )
            native = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}
            max_tokens = get("ANCHOR_LLM_MAX_OUTPUT_TOKENS")
            data["chat"] = {
                "provider": provider,
                "model": model,
                "api_key": get("ANCHOR_LLM_API_KEY") or get(native.get(provider, "")),
                "base_url": base_url,
                "effort": get("ANCHOR_LLM_EFFORT"),
                "max_output_tokens": int(max_tokens)
                if max_tokens and max_tokens.isdecimal()
                else None,
                "api_version": get("ANCHOR_ANTHROPIC_VERSION") if provider == "anthropic" else None,
            }
        embedding = get("ANCHOR_EMBEDDING_MODEL")
        if embedding:
            base_url = get("ANCHOR_EMBEDDING_BASE_URL")
            dimensions = get("ANCHOR_EMBEDDING_DIMENSIONS")
            data["embedding"] = {
                "provider": get("ANCHOR_EMBEDDING_PROVIDER")
                or ("openai-compatible" if base_url else "openai"),
                "model": embedding,
                "api_key": get("ANCHOR_EMBEDDING_API_KEY") or get("OPENAI_API_KEY"),
                "base_url": base_url,
                "dimensions": int(dimensions) if dimensions and dimensions.isdecimal() else None,
            }
        return cls.parse(data)

    def describe(self) -> dict[str, Any]:
        """Settings that are safe to show: every key is reduced to whether it is set."""

        def public(settings: _Settings | None) -> dict[str, Any] | None:
            if settings is None:
                return None
            data = settings.model_dump(exclude={"api_key"}, exclude_none=True)
            data["api_key_set"] = bool(settings._key())
            return data

        return {"chat": public(self.chat), "embedding": public(self.embedding)}

    def dump_secret(self) -> bytes:
        """JSON including API keys. Encrypt it before it leaves the process."""
        data = self.model_dump(exclude_none=True)
        for section in ("chat", "embedding"):
            settings: _Settings | None = getattr(self, section)
            if settings is not None and settings.api_key is not None:
                data[section]["api_key"] = settings.api_key.get_secret_value()
        return json.dumps(data, separators=(",", ":")).encode("utf-8")

    @classmethod
    def load_secret(cls, data: bytes) -> Self:
        return cls.parse(json.loads(data))

    def endpoints(self) -> list[str]:
        """Custom endpoints these settings would contact, for allowlist checks."""
        return [s.base_url for s in (self.chat, self.embedding) if s is not None and s.base_url]

    def build(self, client: httpx.Client | None = None) -> Models:
        return Models(
            chat=self.chat.build(client) if self.chat else None,
            embedder=self.embedding.build(client) if self.embedding else None,
        )
