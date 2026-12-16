# Anchor MCP

Give Cursor, Claude Desktop and other stdio clients five read-only tools for readiness, term search, definitions, relationships and questions. No database credentials or source-management tools are exposed to the agent.

**Anchor Cloud (Coming Soon).** A live `ANCHOR_API_KEY` will select the managed API automatically. No Cloud URL will be required.

## Run locally today

From the repository root with Python 3.11+ and uv:

```sh
uv venv
uv pip install ./packages/python ./packages/mcp
```

Configure your MCP client to launch `.venv/bin/anchor-mcp` or `.venv/Scripts/anchor-mcp.exe` by absolute path. Securely forward the local `ANCHOR_API_KEY` and `ANCHOR_BASE_URL` (for example `http://localhost:8000`). Do not put secrets in arguments or prompts.

Start with `check_readiness`. Once a build is published, try `search_terms` and `get_term`. See [client configuration](../../docs/mcp.md) for complete examples. The local credential is privileged even though the exposed tools are read-only.
