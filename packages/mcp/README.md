# Anchor MCP

Give Cursor, Claude Desktop and other stdio clients six read-only tools for readiness, term
search, definitions, relationships, metrics and questions. No database credentials and no tools
that change a workspace are exposed to the agent.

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

Start with `check_readiness`. Once a build is published, try `search_terms`, `get_term` and
`list_metrics`. See [client configuration](../../docs/mcp.md) for complete examples. The
credential is privileged even though the exposed tools are read-only.

Apache-2.0.
