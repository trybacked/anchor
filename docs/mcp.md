# Anchor MCP over stdio

**[Anchor Cloud](cloud.md) (Coming Soon).** Forward only a live `ANCHOR_API_KEY` for the planned managed service. Today use your [self-hosted workspace](local-quickstart.md#get-api-key) and forward its `ANCHOR_BASE_URL` for non-default origins.

## Local package installation

Install both local packages from the repository root with Python 3.11+:

```sh
uv venv
uv pip install ./packages/python ./packages/mcp
```

## Cursor

In `.cursor/mcp.json` or your user MCP settings, use the installed executable's
absolute path. Start Cursor with the key injected into its environment:

```json
{
  "mcpServers": {
    "anchor": {
      "command": "/absolute/path/to/anchor-platform/.venv/bin/anchor-mcp",
      "env": {
        "ANCHOR_API_KEY": "${env:ANCHOR_API_KEY}"
      }
    }
  }
}
```

## Claude Desktop

In Settings → Developer → Edit Config (`claude_desktop_config.json`), point
Claude at a local launcher that reads `ANCHOR_API_KEY` from your secret manager,
sets it in the child environment and executes `anchor-mcp` without writing to
stdout. Do not assume Claude expands Cursor's variable syntax. Restart Claude.

```json
{
  "mcpServers": {
    "anchor": { "command": "/absolute/path/to/your-secure-anchor-launcher" }
  }
}
```

## Generic stdio clients

For a client with secure environment forwarding, configure the equivalent of:

```json
{
  "command": "/absolute/path/to/anchor-platform/.venv/bin/anchor-mcp",
  "args": []
}
```

On Windows use `C:/path/to/anchor-platform/.venv/Scripts/anchor-mcp.exe`.
Forward `ANCHOR_API_KEY` securely. Never put the key in arguments, JSON, prompts or logs.
The [SDK routing rules](python.md) apply to every call: live uses HTTPS and defaults
to `https://api.backed.app`; test requires an explicit non-production `ANCHOR_BASE_URL`;
local and legacy default to `http://localhost:8000` and cannot target Backed domains.
For test or custom endpoints also forward `ANCHOR_BASE_URL` (optional `/v1` suffix).
Forward `ANCHOR_TIMEOUT` to override the request timeout in seconds. No database URL,
provider credentials or OAuth setup is needed in the MCP process.

## Tools

The client starts the server and owns its stdin/stdout. Discovery needs no
credentials. Each tool call uses the authenticated [Python SDK](python.md):

- `check_readiness()` reports whether an ontology is published and its build ID,
  not whether a model provider is online.
- `search_terms(query, limit=50)` returns ranked glossary hits.
- `get_term(term_id)` retrieves a hit's definition and mappings.
- `relationships(skip=0, limit=50)` pages through ontology relationships.
- `ask_question(question)` delegates to Anchor's non-streaming `/v1/ask` and
  returns only the answer text, without SQL, rows or metadata fields.

Limits are 1–100. There are no mutation tools. Only grant access to clients
allowed to read this workspace's ontology and answers.

Offline check (real stdio initialization and discovery, mock API for tool calls):

```sh
uv run --no-project --isolated --with ./packages/python --with ./packages/mcp --with pytest python -m pytest -q tests/test_mcp.py
```
