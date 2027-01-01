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

Three, so that an agent spends its attention on the question and not on choosing a tool.

| Tool | |
| --- | --- |
| `get_overview()` | Called once, at the start. A small ontology comes **whole**: definitions, measures with their SQL, rules and tables, and nothing else has to be looked up. A large one comes as a **map**: the parts of the organization, the official measures and the terms defined. |
| `get_context(question, budget=8000)` | Everything that matters for one question, in at most `budget` characters however large the ontology is: definitions, measures with their SQL, rules in force, tables with their codes and joins, document passages. Each entry says which document it comes from, and words that are defined nowhere are listed. No model is called. |
| `ask_question(question)` | Anchor answers by itself: it writes and runs the SQL with the [workspace's model](models.md). Returns `answer`, `terms`, `sql`, `rows` (up to 50) and `truncated`. |

An agent with its own access to the database needs the first two: it reasons and writes the SQL
itself, with the organization's definitions in front of it. `ask_question` is for agents that
cannot query the database.

The server also sends every agent the same short instructions: use the SQL of `[official]`
measures and change only period and grouping, apply the rules listed under *ALWAYS APPLIES* even
when nobody mentions them, and say "not defined here" instead of inventing a definition.
In the published test [a small and a large model then gave the same answer to 97% of the
questions](../benchmarks/README.md).

There are no tools that change anything. Building, uploading and configuring models stay with
the [CLI](cli.md) and the SDKs. Grant access only to clients allowed to read this workspace's
ontology and answers: a read-only tool surface is not a permission boundary.

### What an agent reads

```
Defined here: Net revenue.

MEASURES
- Net revenue (EUR): Paid amounts of completed orders minus refunds. [official, a]
  SQL: SELECT sum(p.amount - coalesce(r.amount, 0)) AS value FROM public.orders AS o JOIN ...

ALWAYS APPLIES, whether a question mentions it or not
1. Test customers are left out of every figure. [a]

RULES
2. From 1 March 2026 refunds above 80 euro need approval. [b]
3. Refunds above 50 euro need approval. [a] (OLDER: changed by rule 2)

TABLES (column -> table it joins)
- orders (1840 rows): A request to buy one or more products.
  id key, customer_id -> customers, status {completed, pending, cancelled}, created_at timestamptz

SOURCES: a = revenue-policy.pdf; b = notice-2026.docx
```

`anchor overview` and `anchor context "<question>"` print the same texts in a terminal, so you
can see exactly what your agents see.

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
