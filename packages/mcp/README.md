# Anchor MCP

Your organization's ontology as three read-only tools for Cursor, Claude Desktop and other stdio
clients: `get_overview` (the whole ontology when it is small, a map when it is large),
`get_context` (what matters for one question, always about the same size) and `ask_question` (an
answer with its terms, SQL and rows). Every agent reads the same definitions, whatever model it
runs on. No database credentials and no tools that change a workspace are exposed.

**Anchor Cloud (Coming Soon).** A live `ANCHOR_API_KEY` will select the managed API
automatically. No Cloud URL will be required.

## Run locally today

From the repository root with Python 3.11+ and uv:

```sh
uv venv
uv pip install ./packages/python ./packages/mcp
```

Configure your MCP client to launch `.venv/bin/anchor-mcp` or `.venv/Scripts/anchor-mcp.exe` by
absolute path. Securely forward `ANCHOR_API_KEY` and `ANCHOR_BASE_URL` (for example
`http://localhost:8000`). Do not put secrets in arguments or prompts.

Once a build is published, ask your agent a question about your data: it calls `get_overview`
first and `get_context` when it needs more. See [client configuration](../../docs/mcp.md) for
complete examples. The credential is privileged even though the exposed tools are read-only.

Apache-2.0.
