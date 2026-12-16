# Anchor MCP over stdio

Install both local packages from the repository root with Python 3.11+:

```sh
uv venv
uv pip install ./packages/python ./packages/mcp
```

Configure a trusted MCP client to launch the installed executable. Example for
clients supporting `${env:NAME}` substitution (replace the absolute path):

```json
{
  "mcpServers": {
    "anchor": {
      "command": "/absolute/path/to/anchor-platform/.venv/bin/anchor-mcp",
      "env": {
        "ANCHOR_API_KEY": "${env:ANCHOR_API_KEY}",
        "ANCHOR_BASE_URL": "http://localhost:8000"
      }
    }
  }
}
```

On Windows use `C:/path/to/anchor-platform/.venv/Scripts/anchor-mcp.exe`.
Inject `ANCHOR_API_KEY` into the client environment from your secret manager.
If the client lacks variable substitution, use its secure environment forwarding
or secret input feature. Never put the key in arguments, JSON, prompts or logs.
The optional base URL is the trusted Anchor origin without `/v1`; use HTTPS
outside loopback. No database URL, provider credentials or OAuth setup is needed
in the MCP process.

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
