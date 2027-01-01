import asyncio
import json
import sys

import httpx
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp.exceptions import ToolError

from anchor import Anchor, cli
from anchor_mcp import build_server


def test_stdio_discovery_without_credentials():
    async def smoke():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-B", "-m", "anchor_mcp"],
            env={"ANCHOR_API_KEY": ""},
        )
        async with (
            asyncio.timeout(20),
            stdio_client(params) as streams,
            ClientSession(*streams) as session,
        ):
            hello = await session.initialize()
            assert hello.serverInfo.name == "Anchor"
            # How to use the tools travels with them: agents need no prompt of their own.
            assert "Call get_overview once" in hello.instructions
            tools = (await session.list_tools()).tools
            assert [tool.name for tool in tools] == ["get_overview", "get_context", "ask_question"]
            assert all(tool.annotations.readOnlyHint for tool in tools)
            assert (await session.call_tool("get_overview", {})).isError

    asyncio.run(smoke())


def test_tools_use_authenticated_sdk(monkeypatch, caplog):
    monkeypatch.setenv("ANCHOR_API_KEY", "offline-test-key")
    monkeypatch.setenv("ANCHOR_BASE_URL", "https://anchor.invalid")
    calls = []

    def respond(request):
        assert request.headers["authorization"] == "Bearer offline-test-key"
        calls.append((request.method, str(request.url), json.loads(request.content or b"{}")))
        return httpx.Response(200, json=responses[len(calls) - 1])

    responses = [
        {"text": "This is the whole ontology", "complete": True, "build_id": "b"},
        {"text": "Defined here: Revenue.", "truncated": False, "build_id": "b"},
        {"text": "Defined here: Revenue.", "truncated": True, "build_id": "b"},
        {
            "answer": "42",
            "terms": ["revenue"],
            "sql": "SELECT 42",
            "columns": ["value"],
            "rows": [{"value": n} for n in range(60)],
            "metadata": {"truncated": False},
        },
    ]
    server = build_server(lambda: Anchor(transport=httpx.MockTransport(respond)))

    async def call(tool, arguments):
        content = await server.call_tool(tool, arguments)
        # Text tools return only text: no second copy of it as JSON.
        assert isinstance(content, list) and len(content) == 1
        return content[0].text

    async def exercise():
        assert await call("get_overview", {}) == "This is the whole ontology"
        assert await call("get_context", {"question": "Revenue?"}) == "Defined here: Revenue."
        more = await call("get_context", {"question": "Revenue?", "budget": 1000})
        assert "Something was left out" in more
        _, reply = await server.call_tool("ask_question", {"question": "How much?"})
        assert (reply["answer"], reply["terms"], reply["sql"]) == ("42", ["revenue"], "SELECT 42")
        assert len(reply["rows"]) == 50 and reply["truncated"]
        with pytest.raises(ToolError):
            await server.call_tool("get_context", {"question": " "})
        with pytest.raises(ToolError):
            await server.call_tool("get_context", {"question": "Revenue?", "budget": 10})

    asyncio.run(exercise())
    origin = "https://anchor.invalid/v1"
    assert calls == [
        ("GET", f"{origin}/overview", {}),
        ("POST", f"{origin}/context", {"question": "Revenue?", "budget": 8000}),
        ("POST", f"{origin}/context", {"question": "Revenue?", "budget": 1000}),
        ("POST", f"{origin}/ask", {"question": "How much?", "stream": False}),
    ]
    assert "offline-test-key" not in caplog.text


def test_mcp_uses_sdk_routing(monkeypatch):
    monkeypatch.delenv("ANCHOR_BASE_URL", raising=False)
    monkeypatch.setenv("ANCHOR_API_KEY", "anchor_live_fixture")
    calls = []

    def respond(request):
        calls.append(str(request.url))
        return httpx.Response(200, json={"text": "-", "complete": True, "build_id": "b"})

    server = build_server(lambda: Anchor(transport=httpx.MockTransport(respond)))

    async def exercise():
        await server.call_tool("get_overview", {})
        monkeypatch.setenv("ANCHOR_API_KEY", "anchor_test_fixture")
        with pytest.raises(ToolError, match="ANCHOR_BASE_URL") as exc:
            await server.call_tool("get_overview", {})
        assert "anchor_test_fixture" not in str(exc.value)
        monkeypatch.setenv("ANCHOR_BASE_URL", "https://sandbox.example/v1")
        await server.call_tool("get_overview", {})

    asyncio.run(exercise())
    assert calls == [
        "https://api.backed.app/v1/overview",
        "https://sandbox.example/v1/overview",
    ]


@pytest.mark.parametrize(
    ("key", "base", "expected"),
    [
        ("anchor_live_fixture", None, "https://api.backed.app"),
        ("legacy", None, "http://localhost:8000"),
        ("anchor_local_fixture", "https://self.example/v1/", "https://self.example"),
        ("anchor_test_fixture", "http://127.0.0.1:8001", "http://127.0.0.1:8001"),
        ("anchor_test_fixture", "https://api.backed.app", None),
        ("anchor_local_fixture", "https://api.backed.app", None),
        ("anchor_live_fixture", "http://localhost", None),
    ],
)
def test_cli_and_mcp_share_routing(monkeypatch, key, base, expected):
    monkeypatch.setenv("ANCHOR_API_KEY", key)
    if base is None:
        monkeypatch.delenv("ANCHOR_BASE_URL", raising=False)
    else:
        monkeypatch.setenv("ANCHOR_BASE_URL", base)
    calls = []

    def respond(request):
        calls.append(str(request.url))
        body = {"ready": False, "text": "-", "complete": True, "build_id": "b"}
        return httpx.Response(200, json=body)

    def client():
        return Anchor(transport=httpx.MockTransport(respond))

    monkeypatch.setattr(cli, "Anchor", client)
    assert cli.main(["doctor"]) == (0 if expected else 1)
    request = build_server(client).call_tool("get_overview", {})
    if expected:
        asyncio.run(request)
        assert calls == [expected + "/v1/readiness", expected + "/v1/overview"]
    else:
        with pytest.raises(ToolError):
            asyncio.run(request)
        assert calls == []
