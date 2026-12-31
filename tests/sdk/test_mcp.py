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
            assert (await session.initialize()).serverInfo.name == "Anchor"
            tools = (await session.list_tools()).tools
            assert {tool.name for tool in tools} == {
                "check_readiness",
                "search_terms",
                "get_term",
                "relationships",
                "list_metrics",
                "ask_question",
            }
            assert all(tool.annotations.readOnlyHint for tool in tools)
            assert (await session.call_tool("check_readiness", {})).isError

    asyncio.run(smoke())


def test_tools_use_authenticated_sdk(monkeypatch, caplog):
    monkeypatch.setenv("ANCHOR_API_KEY", "offline-test-key")
    monkeypatch.setenv("ANCHOR_BASE_URL", "https://anchor.invalid")
    term = {"id": "t", "name": "Revenue", "synonyms": ["sales"]}
    calls = []

    def respond(request):
        assert request.headers["authorization"] == "Bearer offline-test-key"
        calls.append((request.method, str(request.url), json.loads(request.content or b"{}")))
        return httpx.Response(200, json=responses[len(calls) - 1])

    responses = [
        {"ready": True, "build_id": "b"},
        {"items": [term], "total": 1, "skip": 0, "limit": 3},
        term,
        {
            "items": [
                {
                    "id": "r",
                    "name": "has",
                    "from_term": "t",
                    "to_term": "u",
                    "cardinality": "many_to_one",
                }
            ],
            "total": 2,
            "skip": 1,
            "limit": 1,
        },
        {"answer": "42", "sql": "private", "rows": [[1]], "metadata": {"other": 1}},
    ]
    server = build_server(lambda: Anchor(transport=httpx.MockTransport(respond)))

    async def exercise():
        _, readiness = await server.call_tool("check_readiness", {})
        assert readiness == responses[0]
        _, search = await server.call_tool("search_terms", {"query": "sales", "limit": 3})
        assert search["items"][0]["id"] == "t"
        _, detail = await server.call_tool("get_term", {"term_id": "t"})
        assert detail["synonyms"] == ["sales"]
        _, page = await server.call_tool("relationships", {"skip": 1, "limit": 1})
        assert page["total"] == 2 and page["items"][0]["cardinality"] == "many_to_one"
        answer = await server.call_tool("ask_question", {"question": "How much?"})
        assert [item.text for item in answer] == ["42"]
        with pytest.raises(ToolError):
            await server.call_tool("relationships", {"limit": 101})

    asyncio.run(exercise())
    origin = "https://anchor.invalid/v1"
    assert calls == [
        ("GET", f"{origin}/readiness", {}),
        ("POST", f"{origin}/search", {"query": "sales", "limit": 3}),
        ("GET", f"{origin}/ontology/terms/t", {}),
        ("GET", f"{origin}/ontology/relationships?skip=1&limit=1", {}),
        ("POST", f"{origin}/ask", {"question": "How much?", "stream": False}),
    ]
    assert "offline-test-key" not in caplog.text


def test_mcp_uses_sdk_routing(monkeypatch):
    monkeypatch.delenv("ANCHOR_BASE_URL", raising=False)
    monkeypatch.setenv("ANCHOR_API_KEY", "anchor_live_fixture")
    calls = []

    def respond(request):
        calls.append(str(request.url))
        return httpx.Response(200, json={"ready": False, "build_id": None})

    server = build_server(lambda: Anchor(transport=httpx.MockTransport(respond)))

    async def exercise():
        await server.call_tool("check_readiness", {})
        monkeypatch.setenv("ANCHOR_API_KEY", "anchor_test_fixture")
        with pytest.raises(ToolError, match="ANCHOR_BASE_URL") as exc:
            await server.call_tool("check_readiness", {})
        assert "anchor_test_fixture" not in str(exc.value)
        monkeypatch.setenv("ANCHOR_BASE_URL", "https://sandbox.example/v1")
        await server.call_tool("check_readiness", {})

    asyncio.run(exercise())
    assert calls == [
        "https://api.backed.app/v1/readiness",
        "https://sandbox.example/v1/readiness",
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
        return httpx.Response(200, json={"ready": False, "build_id": None})

    def client():
        return Anchor(transport=httpx.MockTransport(respond))

    monkeypatch.setattr(cli, "Anchor", client)
    assert cli.main(["doctor"]) == (0 if expected else 1)
    request = build_server(client).call_tool("check_readiness", {})
    if expected:
        asyncio.run(request)
        assert calls == [expected + "/v1/readiness"] * 2
    else:
        with pytest.raises(ToolError):
            asyncio.run(request)
        assert calls == []
