"""Documents and model settings through the SDK and the CLI, against a mock transport."""

import json

import httpx
import pytest

from anchor import (
    Anchor,
    ConfigurationError,
    ModelsDisabledError,
    PayloadTooLargeError,
    StreamError,
    cli,
)

DOCUMENT = {
    "id": "d",
    "name": "policy.pdf",
    "media_type": "application/pdf",
    "bytes": 4,
    "sha256": "0" * 64,
}
JOB = {"id": "b", "source_id": None, "status": "queued", "document_ids": ["d"]}
MODELS = {
    "chat": {"provider": "openai", "model": "gpt-6.2-sol", "api_key_set": True},
    "embedding": None,
    "source": "workspace",
}
EMPTY = {"items": [], "total": 0, "skip": 0, "limit": 2}


@pytest.fixture
def mock(monkeypatch):
    monkeypatch.setenv("ANCHOR_API_KEY", "test-key")
    monkeypatch.setenv("ANCHOR_BASE_URL", "https://api.example")
    requests, replies = [], []

    def handle(request):
        requests.append(request)
        reply = replies.pop(0)
        return reply if isinstance(reply, httpx.Response) else httpx.Response(200, json=reply)

    def client():
        return Anchor(transport=httpx.MockTransport(handle))

    monkeypatch.setattr(cli, "Anchor", client)
    with client() as sdk:
        yield sdk, requests, replies


def error(status, code):
    return httpx.Response(
        status, json={"error": {"code": code, "message": "private", "request_id": "req_1"}}
    )


def test_upload_sends_raw_bytes_with_name_and_type(mock, tmp_path):
    sdk, calls, replies = mock
    path = tmp_path / "Revenue policy.pdf"
    path.write_bytes(b"%PDF")
    replies.extend(
        [
            DOCUMENT,
            DOCUMENT,
            DOCUMENT,
            {"items": [DOCUMENT], "total": 1, "skip": 0, "limit": 50},
            DOCUMENT,
            httpx.Response(204),
        ]
    )
    assert sdk.upload(path).id == "d"
    assert calls[0].url.params["name"] == "Revenue policy.pdf"
    assert (calls[0].content, calls[0].headers["content-type"]) == (
        b"%PDF",
        "application/octet-stream",
    )
    sdk.upload(b"notes", name="notes.unknown")
    assert calls[1].headers["content-type"] == "application/octet-stream"
    sdk.upload(str(path), name="renamed.md", media_type="text/markdown")
    assert (calls[2].url.params["name"], calls[2].headers["content-type"]) == (
        "renamed.md",
        "text/markdown",
    )
    assert sdk.documents().items[0].bytes == 4 and sdk.document("d").pages is None
    assert sdk.remove_document("d") is None
    assert [(r.method, r.url.path) for r in calls[3:]] == [
        ("GET", "/v1/documents"),
        ("GET", "/v1/documents/d"),
        ("DELETE", "/v1/documents/d"),
    ]
    with pytest.raises(ConfigurationError, match="name="):
        sdk.upload(b"anonymous")
    with pytest.raises(ConfigurationError, match="Cannot read"):
        sdk.upload(tmp_path / "absent.pdf")
    replies.append(error(413, "document_too_large"))
    with pytest.raises(PayloadTooLargeError) as raised:
        sdk.upload(b"big", name="big.txt")
    assert raised.value.code == "document_too_large" and "private" not in str(raised.value)


def test_builds_accept_documents_modes_and_context(mock):
    sdk, calls, replies = mock
    replies.extend(
        [
            JOB,
            JOB,
            {"items": [JOB], "total": 1, "skip": 0, "limit": 50},
            error(503, "models_disabled"),
        ]
    )
    job = sdk.build(
        document_ids=["d"], mode="llm", instructions="Amounts in EUR.", language="Italian"
    )
    assert json.loads(calls[0].content) == {
        "document_ids": ["d"],
        "mode": "llm",
        "instructions": "Amounts in EUR.",
        "language": "Italian",
    }
    assert job.source_id is None and job.document_ids == ["d"] and job.mode is None
    sdk.build("s", document_ids=[])
    assert json.loads(calls[1].content) == {"source_id": "s", "document_ids": []}
    assert sdk.builds().items[0].id == "b"
    with pytest.raises(ModelsDisabledError) as raised:
        sdk.build("s", mode="llm")
    assert raised.value.status == 503 and "anchor models set" in str(raised.value)


def test_model_settings_round_trip_without_exposing_keys(mock):
    sdk, calls, replies = mock
    listed = {"provider": "openai", "models": [{"id": "gpt-6.2-sol"}]}
    replies.extend([listed, MODELS, MODELS, listed, httpx.Response(204)])
    # Check a key and see its models first; nothing is stored by this call.
    assert (
        sdk.available_models(provider="openai", api_key="sk-private").models[0].id == "gpt-6.2-sol"
    )
    probe = calls.pop(0)
    assert (probe.method, probe.url.path) == ("POST", "/v1/settings/models/available")
    assert json.loads(probe.content) == {"provider": "openai", "api_key": "sk-private"}
    with pytest.raises(ConfigurationError):
        sdk.available_models(api_key="sk-private")
    saved = sdk.configure_models(
        chat={"provider": "openai", "model": "gpt-6.2-sol", "api_key": "sk-private"}
    )
    assert json.loads(calls[0].content) == {
        "chat": {"provider": "openai", "model": "gpt-6.2-sol", "api_key": "sk-private"}
    }
    assert (calls[0].method, calls[0].url.path) == ("PUT", "/v1/settings/models")
    assert saved.chat.api_key_set and "sk-private" not in repr(saved) + saved.model_dump_json()
    assert sdk.models().source == "workspace"
    assert sdk.available_models().models[0].id == "gpt-6.2-sol"
    assert sdk.reset_models() is None and calls[-1].method == "DELETE"


def test_stream_errors_carry_only_a_safe_code(mock):
    sdk, _, replies = mock
    frames = 'data: {"type":"progress","stage":"planning"}\n\ndata: {"type":"error","code":"engine_timeout","message":"private"}\n\ndata: [DONE]\n\n'
    replies.append(httpx.Response(200, content=frames.encode()))
    with pytest.raises(StreamError) as raised:
        list(sdk.stream("slow question"))
    assert raised.value.code == "engine_timeout" and "private" not in str(raised.value)
    replies.append(
        httpx.Response(
            200, content=b'data: {"type":"error","code":"Not A Code!"}\n\ndata: [DONE]\n\n'
        )
    )
    with pytest.raises(StreamError) as raised:
        list(sdk.stream("q"))
    assert raised.value.code is None


def test_cli_uploads_builds_from_documents_and_sets_models(mock, tmp_path, monkeypatch, capsys):
    _, calls, replies = mock
    first, second = tmp_path / "a.md", tmp_path / "b.txt"
    first.write_text("A: one definition")
    second.write_text("B: another definition")
    replies.extend([DOCUMENT, DOCUMENT])
    assert cli.main(["upload", str(first), str(second)]) == 0
    assert [call.url.params["name"] for call in calls] == ["a.md", "b.txt"]
    assert len(capsys.readouterr().out.splitlines()) == 2

    # No source registered: the build runs from the uploaded documents alone.
    replies.extend([EMPTY, {"items": [DOCUMENT], "total": 1, "skip": 0, "limit": 1}, JOB])
    assert (
        cli.main(["build", "--mode", "deterministic", "--instructions", "EUR", "--language", "it"])
        == 0
    )
    assert json.loads(calls[-1].content) == {
        "mode": "deterministic",
        "instructions": "EUR",
        "language": "it",
    }
    replies.extend([EMPTY, EMPTY])
    assert cli.main(["build"]) == 1
    assert "Nothing to build" in capsys.readouterr().err
    replies.extend(
        [
            {
                "items": [
                    {"id": "s", "host": "h", "port": 1, "database": "d", "status": "connected"}
                ],
                "total": 1,
                "skip": 0,
                "limit": 2,
            },
            dict(JOB, source_id="s"),
        ]
    )
    assert cli.main(["build", "--no-documents"]) == 0
    assert json.loads(calls[-1].content) == {"source_id": "s", "document_ids": []}
    capsys.readouterr()

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-private")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-private")
    claude = {
        "provider": "anthropic",
        "models": [{"id": "claude-sonnet-5-6"}, {"id": "claude-haiku-5-5"}],
    }
    saved = dict(
        MODELS, chat={"provider": "anthropic", "model": "claude-sonnet-5-6", "api_key_set": True}
    )

    # `set` checks the key and the model id with the provider before it stores anything.
    replies.extend([claude, saved])
    assert (
        cli.main(
            [
                "models",
                "set",
                "--model",
                "claude-sonnet-5-6",
                "--effort",
                "low",
                "--embedding-model",
                "text-embedding-3-small",
            ]
        )
        == 0
    )
    verify, put = calls[-2:]
    assert (verify.method, json.loads(verify.content)) == (
        "POST",
        {"provider": "anthropic", "api_key": "sk-ant-private"},
    )
    assert json.loads(put.content) == {
        "chat": {
            "provider": "anthropic",
            "model": "claude-sonnet-5-6",
            "api_key": "sk-ant-private",
            "effort": "low",
        },
        "embedding": {
            "provider": "openai",
            "model": "text-embedding-3-small",
            "api_key": "sk-openai-private",
        },
    }
    output = capsys.readouterr()
    assert "private" not in output.out + output.err and '"api_key_set": true' in output.out

    # A mistyped id is refused with the closest real ones, and nothing is saved.
    sent = len(calls)
    replies.append(claude)
    assert cli.main(["models", "set", "--model", "claude-sonet-5-6"]) == 1
    assert len(calls) == sent + 1 and calls[-1].method == "POST"
    assert "Closest: claude-sonnet-5-6" in capsys.readouterr().err
    # So is a key the provider rejects.
    replies.append(error(502, "model_authentication"))
    assert cli.main(["models", "set", "--model", "claude-sonnet-5-6"]) == 1
    assert calls[-1].method == "POST" and "rejected the key" in capsys.readouterr().err
    # --no-verify saves as given.
    replies.append(saved)
    assert cli.main(["models", "set", "--model", "claude-next", "--no-verify"]) == 0
    assert calls[-1].method == "PUT"

    # An endpoint that cannot list models is saved unchecked, and says so.
    replies.extend([error(502, "model_error"), MODELS])
    assert (
        cli.main(["models", "set", "--model", "llama3", "--base-url", "http://localhost:11434/v1"])
        == 0
    )
    assert json.loads(calls[-1].content) == {
        "chat": {
            "provider": "openai-compatible",
            "model": "llama3",
            "base_url": "http://localhost:11434/v1",
        }
    }
    assert "without checking" in capsys.readouterr().err
    assert cli.main(["models", "set"]) == 1

    replies.extend(
        [MODELS, {"provider": "openai", "models": []}, claude, httpx.Response(204), MODELS]
    )
    assert cli.main(["models"]) == cli.main(["models", "available"]) == 0
    assert (
        cli.main(["models", "available", "--provider", "anthropic"])
        == cli.main(["models", "reset"])
        == 0
    )
    assert [call.method for call in calls[-5:]] == ["GET", "GET", "POST", "DELETE", "GET"]
    assert json.loads(calls[-3].content) == {"provider": "anthropic", "api_key": "sk-ant-private"}
    with pytest.raises(SystemExit):
        cli.main(["models", "set", "--api-key", "sk-in-argv"])

    # A server that echoes a configured secret is never printed.
    replies.append(
        dict(MODELS, chat={"provider": "anthropic", "model": "sk-ant-private", "api_key_set": True})
    )
    assert cli.main(["models"]) == 1
    assert "withheld" in capsys.readouterr().err
