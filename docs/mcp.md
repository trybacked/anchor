# MCP

`anchor-mcp` gives agents read-only access to a published ontology over stdio, through the
[Model Context Protocol](https://modelcontextprotocol.io). It works with Cursor, Claude Desktop
and any client that launches stdio servers.

**[Anchor Cloud](cloud.md) (Coming Soon).** Forward only a live `ANCHOR_API_KEY` for the planned
managed service. Today use your [self-hosted workspace](quickstart.md#2-load-the-workspace-key)
and forward its `ANCHOR_BASE_URL`.

## Install

```sh
uv venv
uv pip install ./packages/python ./packages/mcp
```

## Tools

| Tool | |
| --- | --- |
| `check_readiness()` | Whether an ontology is published, and its build. |
| `search_terms(query, limit=50)` | Ranked business terms for a phrase. |
| `get_term(term_id)` | A term's definition, attributes, column mappings, metrics and evidence. |
| `relationships(skip=0, limit=50)` | How terms relate. |
| `list_metrics(skip=0, limit=50)` | Metrics with their formulas and verified SQL. |
| `ask_question(question)` | An answer from Anchor. Returns only the answer text: no SQL, rows or metadata. |

There are no tools that change anything. Building, uploading and configuring models stay with
the [CLI](cli.md) and the SDKs. Grant access only to clients allowed to read this workspace's
ontology and answers: a read-only tool surface is not a permission boundary.

An agent that writes its own SQL should call `search_terms`, `get_term` and `list_metrics`
first, and reuse a metric's verified SQL instead of reinventing the calculation.

## Cursor

In `.cursor/mcp.json` or your user MCP settings, use the installed executable's absolute path
and start Cursor with the key in its environment:

```json
{
  "mcpServers": {
    "anchor": {
      "command": "/absolute/path/to/anchor/.venv/bin/anchor-mcp",
      "env": {
        "ANCHOR_API_KEY": "${env:ANCHOR_API_KEY}",
        "ANCHOR_BASE_URL": "${env:ANCHOR_BASE_URL}"
      }
    }
  }
}
```

## Claude Desktop

In Settings → Developer → Edit Config (`claude_desktop_config.json`), point Claude at a local
launcher that reads `ANCHOR_API_KEY` from your secret manager, sets it in the child environment
and executes `anchor-mcp` without writing to stdout. Do not assume Claude expands Cursor's
variable syntax. Restart Claude afterwards.

```json
{
  "mcpServers": {
    "anchor": { "command": "/absolute/path/to/your-secure-anchor-launcher" }
  }
}
```

## Other clients

```json
{ "command": "/absolute/path/to/anchor/.venv/bin/anchor-mcp", "args": [] }
```

On Windows use `C:/path/to/anchor/.venv/Scripts/anchor-mcp.exe`.

Forward `ANCHOR_API_KEY` securely, plus `ANCHOR_BASE_URL` for a self-hosted or test endpoint and
optionally `ANCHOR_TIMEOUT`. Never put the key in arguments, JSON, prompts or logs. The
[SDK routing rules](python.md#configuration) apply to every call. The MCP process needs no
database URL and no provider key.

Tool discovery needs no credentials; each tool call uses the authenticated Python SDK.

## Test

```sh
uv run pytest tests/sdk/test_mcp.py -q
```

It performs a real stdio initialization and discovery, with a mock API behind the tool calls.
