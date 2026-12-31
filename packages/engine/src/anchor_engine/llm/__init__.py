"""Model providers: OpenAI, Anthropic and any OpenAI-compatible endpoint."""

from .anthropic import AnthropicChat
from .base import (
    Attachment,
    ChatModel,
    ChatRequest,
    ChatResponse,
    Embedder,
    ModelInfo,
    Usage,
    UsageLedger,
)
from .openai import OpenAIChat, OpenAIEmbedder
from .schema import parse_json, strict_schema
from .settings import (
    ChatSettings,
    EmbeddingSettings,
    Models,
    ModelSettings,
    available_models,
    infer_provider,
)
from .structured import generate

__all__ = [
    "AnthropicChat",
    "Attachment",
    "ChatModel",
    "ChatRequest",
    "ChatResponse",
    "ChatSettings",
    "Embedder",
    "EmbeddingSettings",
    "ModelInfo",
    "ModelSettings",
    "Models",
    "OpenAIChat",
    "OpenAIEmbedder",
    "Usage",
    "UsageLedger",
    "available_models",
    "generate",
    "infer_provider",
    "parse_json",
    "strict_schema",
]
