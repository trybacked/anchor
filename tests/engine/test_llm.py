"""Provider adapters against a mock HTTP transport: exact wire shapes, no network."""

import base64
import json
from typing import Literal

import httpx
import pytest
from pydantic import BaseModel, Field

from anchor_engine.errors import (
    ConfigurationError,
    ModelAuthenticationError,
    ModelError,
    ModelRateLimited,
    ModelRefused,
    StructuredOutputError,
)
from anchor_engine.llm import (
    AnthropicChat,
    Attachment,
    ChatRequest,
    ModelSettings,
    OpenAIChat,
    OpenAIEmbedder,
    UsageLedger,
    generate,
    infer_provider,
    parse_json,
    strict_schema,
)
from anchor_engine.llm.transport import Transport
from anchor_engine.testing import HashingEmbedder, ScriptedChat

SECRET = "sk-test-secret-value"


class Item(BaseModel):
    name: str = Field(min_length=1, description="Display name")
    kind: Literal["entity", "event"]


class Reply(BaseModel):
    items: list[Item]
    note: str = ""


def recorder(*responses):
    """A mock transport that replays ``responses`` and records every request."""
    queue = list(responses)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        response = queue.pop(0) if len(queue) > 1 else queue[0]
        return response(request) if callable(response) else response

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def openai_reply(content, *, finish="stop", **message):
    return httpx.Response(
        200,
        json={
            "choices": [
                {
                    "message": {"role": "assistant", "content": content, **message},
                    "finish_reason": finish,
                }
            ],
            "usage": {"prompt_tokens": 11, "completion_tokens": 7},
        },
    )


def anthropic_reply(*blocks, stop="end_turn"):
    return httpx.Response(
        200,
        json={
            "content": list(blocks),
            "stop_reason": stop,
            "usage": {"input_tokens": 9, "cache_read_input_tokens": 3, "output_tokens": 5},
        },
    )


def body(request: httpx.Request) -> dict:
    return json.loads(request.content)


REQUEST = ChatRequest(
    system="Be exact.", prompt="Hello", schema=strict_schema(Reply), schema_name="Reply"
)


def test_strict_schema_is_closed_and_fully_required():
    schema = strict_schema(Reply)
    assert schema["required"] == ["items", "note"] and schema["additionalProperties"] is False
    item = schema["properties"]["items"]["items"]
    assert item == {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Display name"},
            "kind": {"type": "string", "enum": ["entity", "event"]},
        },
        "required": ["name", "kind"],
        "additionalProperties": False,
    }
    assert "$defs" not in schema and "$ref" not in json.dumps(schema)


def test_parse_json_tolerates_fences_and_prose():
    assert parse_json('{"a": 1}') == {"a": 1}
    assert parse_json('```json\n{"a": 2}\n```') == {"a": 2}
    assert parse_json('Here you go: {"a": {"b": 3}} Done.') == {"a": {"b": 3}}
    for text in ("", "no json", "} {"):
        with pytest.raises(ValueError):
            parse_json(text)


def test_openai_sends_strict_schema_and_reads_usage():
    client, seen = recorder(openai_reply('{"items": [], "note": "ok"}'))
    chat = OpenAIChat(model="gpt-6.2-sol", api_key=SECRET, effort="low", client=client)
    response = chat.complete(REQUEST)
    assert (response.text, response.finish) == ('{"items": [], "note": "ok"}', "stop")
    assert (response.usage.input_tokens, response.usage.output_tokens) == (11, 7)
    (request,) = seen
    assert str(request.url) == "https://api.openai.com/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {SECRET}"
    sent = body(request)
    assert sent["messages"] == [
        {"role": "system", "content": "Be exact."},
        {"role": "user", "content": "Hello"},
    ]
    assert sent["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "Reply", "strict": True, "schema": strict_schema(Reply)},
    }
    assert sent["reasoning_effort"] == "low"
    # Sampling and token parameters are sent only when asked for.
    assert not {"temperature", "max_tokens", "max_completion_tokens"} & sent.keys()
    limited = ChatRequest(system="s", prompt="p", max_output_tokens=500)
    chat.complete(limited)
    assert body(seen[-1])["max_completion_tokens"] == 500 and "response_format" not in body(
        seen[-1]
    )


def test_openai_compatible_steps_down_one_parameter_at_a_time():
    def rejected(parameter):
        return httpx.Response(
            400,
            json={
                "error": {"message": f"Unsupported parameter: '{parameter}'", "param": parameter}
            },
        )

    client, seen = recorder(
        rejected("max_tokens"),
        rejected("reasoning_effort"),
        rejected("response_format"),
        rejected("response_format"),
        openai_reply('{"items": [], "note": ""}'),
    )
    chat = OpenAIChat(
        model="local-model",
        base_url="http://localhost:11434/v1/",
        provider="openai-compatible",
        effort="high",
        client=client,
    )
    assert not chat.supports_documents
    request = ChatRequest(
        system="s",
        prompt="p",
        schema=strict_schema(Reply),
        schema_name="Reply",
        max_output_tokens=64,
    )
    assert chat.complete(request).text == '{"items": [], "note": ""}'
    bodies = [body(r) for r in seen]
    assert str(seen[0].url) == "http://localhost:11434/v1/chat/completions"
    assert "authorization" not in seen[0].headers, "keyless local servers get no header"
    assert "max_tokens" in bodies[0] and "max_completion_tokens" in bodies[1]
    assert "reasoning_effort" in bodies[1] and "reasoning_effort" not in bodies[2]
    assert [b.get("response_format", {}).get("type") for b in bodies[2:]] == [
        "json_schema",
        "json_object",
        None,
    ]
    # Without native enforcement the schema travels in the prompt.
    assert "JSON Schema" in bodies[-1]["messages"][0]["content"]
    # The adapter remembers what the server accepts.
    chat.complete(request)
    assert len(seen) == 6 and "response_format" not in body(seen[-1])


def test_openai_refusal_truncation_and_documents():
    client, seen = recorder(
        openai_reply(None, refusal="I can't help with that."),
        openai_reply('{"items": [', finish="length"),
        openai_reply([{"type": "text", "text": "par"}, {"type": "text", "text": "ts"}]),
    )
    chat = OpenAIChat(model="gpt-6.2-sol", api_key=SECRET, client=client)
    assert chat.complete(REQUEST).finish == "refusal"
    assert chat.complete(REQUEST).finish == "length"
    pdf = Attachment(name="scan.pdf", media_type="application/pdf", data=b"%PDF-1.4")
    assert chat.complete(ChatRequest(system="s", prompt="read", attachments=(pdf,))).text == "parts"
    content = body(seen[-1])["messages"][1]["content"]
    assert content[0]["file"]["filename"] == "scan.pdf"
    assert (
        content[0]["file"]["file_data"]
        == "data:application/pdf;base64," + base64.b64encode(b"%PDF-1.4").decode()
    )
    assert content[1] == {"type": "text", "text": "read"}


def test_anthropic_uses_output_config_and_never_forces_tools_or_sampling():
    client, seen = recorder(
        anthropic_reply(
            {"type": "thinking", "thinking": ""},
            {"type": "text", "text": '{"items": [], "note": "x"}'},
        )
    )
    chat = AnthropicChat(model="claude-sonnet-5-6", api_key=SECRET, effort="low", client=client)
    response = chat.complete(REQUEST)
    assert response.text == '{"items": [], "note": "x"}', "thinking blocks are skipped"
    assert (response.usage.input_tokens, response.usage.output_tokens) == (12, 5)
    (request,) = seen
    assert str(request.url) == "https://api.anthropic.com/v1/messages"
    assert request.headers["x-api-key"] == SECRET
    assert request.headers["anthropic-version"] == "2026-10-21"
    assert "authorization" not in request.headers
    sent = body(request)
    assert sent == {
        "model": "claude-sonnet-5-6",
        "max_tokens": 16000,
        "system": "Be exact.",
        "messages": [{"role": "user", "content": "Hello"}],
        "output_config": {
            "format": {"type": "json_schema", "schema": strict_schema(Reply)},
            "effort": "low",
        },
    }


def test_anthropic_documents_stop_reasons_and_step_down():
    client, seen = recorder(
        anthropic_reply({"type": "text", "text": "partial"}, stop="max_tokens"),
        anthropic_reply(stop="refusal"),
        anthropic_reply({"type": "text", "text": "{}"}, stop="schema_enforcement_failed"),
        httpx.Response(
            400,
            json={
                "type": "error",
                "error": {
                    "type": "invalid_request_error",
                    "message": "output_config.effort: unsupported",
                },
            },
        ),
        httpx.Response(
            400,
            json={
                "type": "error",
                "error": {
                    "type": "invalid_request_error",
                    "message": "output_config.format is not supported on this model",
                },
            },
        ),
        anthropic_reply({"type": "text", "text": "{}"}),
    )
    chat = AnthropicChat(
        model="claude-haiku-4-5", api_key=SECRET, effort="low", version="2023-06-01", client=client
    )
    assert [chat.complete(REQUEST).finish for _ in range(3)] == ["length", "refusal", "invalid"]
    pdf = Attachment(name="scan.pdf", media_type="application/pdf", data=b"%PDF")
    chat.complete(
        ChatRequest(
            system="s",
            prompt="read",
            schema={"type": "object"},
            attachments=(pdf,),
            max_output_tokens=900,
        )
    )
    assert seen[0].headers["anthropic-version"] == "2023-06-01"
    final = body(seen[-1])
    assert "output_config" not in final and final["max_tokens"] == 900
    assert "JSON Schema" in final["system"]
    assert final["messages"][0]["content"] == [
        {
            "type": "document",
            "title": "scan.pdf",
            "source": {
                "type": "base64",
                "media_type": "application/pdf",
                "data": base64.b64encode(b"%PDF").decode(),
            },
        },
        {"type": "text", "text": "read"},
    ]


def test_transport_retries_transient_failures_and_honors_hints():
    sleeps: list[float] = []
    client, seen = recorder(
        httpx.Response(429, headers={"retry-after": "3"}, json={"error": {"message": "slow down"}}),
        httpx.Response(
            529, json={"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}
        ),
        httpx.Response(200, json={"ok": True}),
    )
    transport = Transport(
        "https://api.example.test/v1", {}, provider="example", client=client, sleep=sleeps.append
    )
    assert transport.request("POST", "/chat", json={}) == {"ok": True}
    assert len(seen) == 3 and sleeps[0] == 3.0 and 0.5 <= sleeps[1] <= 2.5

    client, seen = recorder(httpx.Response(500, headers={"x-should-retry": "false"}, json={}))
    with pytest.raises(ModelError) as error:
        Transport(
            "https://a.test", {}, provider="example", client=client, sleep=sleeps.append
        ).request("GET", "x")
    assert len(seen) == 1 and error.value.status == 500

    def down(request):
        raise httpx.ConnectError("refused", request=request)

    client, seen = recorder(down)
    with pytest.raises(ModelError, match="Cannot reach the example API"):
        Transport(
            "https://a.test",
            {},
            provider="example",
            client=client,
            max_retries=1,
            sleep=sleeps.append,
        ).request("GET", "x")
    assert len(seen) == 2

    cancelled = []
    client, seen = recorder(httpx.Response(200, json={}))
    Transport("https://a.test", {}, provider="example", client=client).request(
        "GET", "x", checkpoint=lambda: cancelled.append(1)
    )
    assert cancelled == [1]


@pytest.mark.parametrize(
    ("status", "error_type"),
    [
        (401, ModelAuthenticationError),
        (403, ModelAuthenticationError),
        (429, ModelRateLimited),
        (404, ModelError),
        (400, ModelError),
    ],
)
def test_errors_are_typed_and_never_leak_provider_text_or_keys(status, error_type):
    leaked = f"Incorrect API key provided: {SECRET}"
    client, _ = recorder(httpx.Response(status, json={"error": {"message": leaked, "type": "bad"}}))
    chat = OpenAIChat(model="m", api_key=SECRET, client=client, max_retries=0)
    with pytest.raises(error_type) as error:
        chat.complete(ChatRequest(system="s", prompt="p"))
    assert SECRET not in str(error.value) and "Incorrect" not in str(error.value)
    assert error.value.status == status and SECRET in error.value.detail


def test_model_listing_and_embeddings():
    client, seen = recorder(
        httpx.Response(200, json={"data": [{"id": "gpt-b"}, {"id": "gpt-a"}, {}]})
    )
    assert [m.id for m in OpenAIChat(model="x", api_key=SECRET, client=client).list_models()] == [
        "gpt-a",
        "gpt-b",
    ]

    client, seen = recorder(
        httpx.Response(
            200,
            json={
                "data": [{"id": "claude-b", "display_name": "B"}],
                "has_more": True,
                "last_id": "claude-b",
            },
        ),
        httpx.Response(
            200, json={"data": [{"id": "claude-a"}], "has_more": False, "last_id": "claude-a"}
        ),
    )
    models = AnthropicChat(model="x", api_key=SECRET, client=client).list_models()
    assert [(m.id, m.name) for m in models] == [("claude-b", "B"), ("claude-a", None)]
    assert seen[1].url.params["after_id"] == "claude-b"

    def embeddings(request):
        inputs = body(request)["input"]
        rows = [{"index": i, "embedding": [float(len(text)), 1.0]} for i, text in enumerate(inputs)]
        return httpx.Response(200, json={"data": rows[::-1]})

    client, seen = recorder(embeddings)
    embedder = OpenAIEmbedder(
        model="text-embedding-3-small", api_key=SECRET, dimensions=2, client=client
    )
    vectors = embedder.embed(["a" * n for n in range(1, 131)] + [""])
    assert len(vectors) == 131 and vectors[0] == [1.0, 1.0] and vectors[129] == [130.0, 1.0]
    assert len(seen) == 2, "batched"
    assert body(seen[0])["dimensions"] == 2 and body(seen[1])["input"][-1] == " "
    client, _ = recorder(httpx.Response(200, json={"data": []}))
    with pytest.raises(ModelError, match="invalid embeddings"):
        OpenAIEmbedder(model="m", api_key=SECRET, client=client).embed(["a"])


def test_generate_validates_repairs_and_counts_usage():
    replies = iter(
        [
            '{"items": [{"name": "", "kind": "thing"}]}',
            "not json",
            {"items": [{"name": "Order", "kind": "event"}], "note": "ok"},
        ]
    )
    chat = ScriptedChat(lambda request: next(replies))
    ledger = UsageLedger()
    result = generate(chat, system="s", prompt="extract", output=Reply, ledger=ledger)
    assert result.items[0].name == "Order" and ledger.total().requests == 3
    # Each retry carries the exact validation problems back to the model.
    assert "items.0.name" in chat.calls[1].prompt and "items.0.kind" in chat.calls[1].prompt
    assert chat.calls[1].prompt.startswith("extract") and "JSON object" in chat.calls[2].prompt
    assert chat.calls[0].schema == strict_schema(Reply) and chat.calls[0].schema_name == "Reply"

    with pytest.raises(StructuredOutputError):
        generate(
            ScriptedChat(lambda request: "never json"),
            system="s",
            prompt="p",
            output=Reply,
            attempts=2,
        )


def test_generate_grows_the_budget_on_truncation_and_stops_on_refusal():
    client, seen = recorder(
        openai_reply('{"items": [', finish="length"),
        openai_reply('{"items": [', finish="length"),
        openai_reply('{"items": [], "note": ""}'),
    )
    chat = OpenAIChat(model="gpt-6.2-sol", api_key=SECRET, client=client)
    assert generate(chat, system="s", prompt="p", output=Reply).items == []
    assert [body(r).get("max_completion_tokens") for r in seen] == [None, 16000, 32000]

    client, _ = recorder(anthropic_reply(stop="refusal"))
    with pytest.raises(ModelRefused):
        generate(
            AnthropicChat(model="claude-sonnet-5-6", api_key=SECRET, client=client),
            system="s",
            prompt="p",
            output=Reply,
        )


def test_settings_from_environment():
    assert ModelSettings.from_env({}).describe() == {"chat": None, "embedding": None}
    settings = ModelSettings.from_env(
        {
            "ANCHOR_LLM_MODEL": "claude-sonnet-5-6",
            "ANTHROPIC_API_KEY": SECRET,
            "ANCHOR_LLM_EFFORT": "low",
            "ANCHOR_EMBEDDING_MODEL": "text-embedding-3-small",
            "OPENAI_API_KEY": "sk-openai",
        }
    )
    assert settings.describe() == {
        "chat": {
            "model": "claude-sonnet-5-6",
            "provider": "anthropic",
            "effort": "low",
            "api_key_set": True,
        },
        "embedding": {"model": "text-embedding-3-small", "provider": "openai", "api_key_set": True},
    }
    assert SECRET not in repr(settings) + json.dumps(settings.describe())
    models = settings.build()
    assert isinstance(models.chat, AnthropicChat) and isinstance(models.embedder, OpenAIEmbedder)
    models.close()
    assert ModelSettings.load_secret(settings.dump_secret()) == settings
    assert SECRET.encode() in settings.dump_secret()

    local = ModelSettings.from_env(
        {"ANCHOR_LLM_MODEL": "llama3", "ANCHOR_LLM_BASE_URL": "http://localhost:11434/v1/"}
    )
    assert (
        local.chat.provider == "openai-compatible"
        and local.chat.base_url == "http://localhost:11434/v1"
    )
    assert local.endpoints() == ["http://localhost:11434/v1"]
    assert isinstance(local.build().chat, OpenAIChat)
    explicit = ModelSettings.from_env(
        {"ANCHOR_LLM_MODEL": "gpt-6.2-sol", "ANCHOR_LLM_API_KEY": "k"}
    )
    assert explicit.chat.provider == "openai"
    assert [
        infer_provider(m) for m in ("claude-opus-5-6", "gpt-6.2-sol", "o3", "mistral-large")
    ] == ["anthropic", "openai", "openai", None]


@pytest.mark.parametrize(
    "env",
    [
        {"ANCHOR_LLM_MODEL": "gpt-6.2-sol"},
        {"ANCHOR_LLM_MODEL": "mistral-large"},
        {"ANCHOR_LLM_MODEL": "m", "ANCHOR_LLM_PROVIDER": "openai-compatible"},
        {"ANCHOR_LLM_MODEL": "m", "ANCHOR_LLM_PROVIDER": "bedrock", "ANCHOR_LLM_API_KEY": SECRET},
        {"ANCHOR_LLM_MODEL": "m", "ANCHOR_LLM_BASE_URL": f"https://user:{SECRET}@host/v1"},
        {"ANCHOR_LLM_MODEL": "m", "ANCHOR_LLM_BASE_URL": "file:///etc/passwd"},
        {
            "ANCHOR_LLM_MODEL": "claude-x",
            "ANTHROPIC_API_KEY": SECRET,
            "ANCHOR_LLM_EFFORT": "extreme",
        },
        {"ANCHOR_EMBEDDING_MODEL": "text-embedding-3-small"},
    ],
)
def test_invalid_settings_fail_without_echoing_secrets(env):
    with pytest.raises(ConfigurationError) as error:
        ModelSettings.from_env(env)
    assert SECRET not in str(error.value)


def test_offline_stand_ins_follow_the_protocols():
    embedder = HashingEmbedder(dimensions=32)
    orders, order, refund = embedder.embed(["customer orders", "Customer order", "refund policy"])
    similar = sum(a * b for a, b in zip(orders, order, strict=True))
    different = sum(a * b for a, b in zip(orders, refund, strict=True))
    assert similar > 0.99 > different
    chat = ScriptedChat(lambda request: {"ok": True})
    assert chat.complete(ChatRequest(system="s", prompt="p")).text == '{"ok": true}'
    assert chat.requests("response") == chat.calls
