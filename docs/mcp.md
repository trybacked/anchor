# Agents

`anchor mcp` gives an ontology to any client that launches [MCP](https://modelcontextprotocol.io) servers over stdio.

```bash
anchor mcp ontology.yaml --documents policies/ --database store.db
```

| Option | What it adds |
| ------ | ------------ |
| `--documents` | The passages that matter, next to the definitions. They must be the files the ontology was built from |
| `--database`, or `DATABASE_URL` | Rows, for `ask_question` |
| `--model`, or `ANCHOR_LLM_MODEL`, and a key | `ask_question` |

## Tools

| Tool | |
| ---- | --- |
| `get_overview()` | The whole ontology when it fits in 30,000 characters. Otherwise a map: the parts there are, the official measures and the terms |
| `get_context(question, budget=8000)` | Definitions, measures with SQL, rules in force, tables and passages for one question |
| `ask_question(question)` | An answer, with its SQL and up to 50 rows. Offered only when a model is set |

An agent that writes SQL by itself needs only the first two. Give it its own read-only access to the database.

Nothing changes the ontology or the data. A tool that only reads still shows business information: give it to clients that are allowed to see it.

## Claude Desktop

Settings → Developer → Edit Config:

```json
{
  "mcpServers": {
    "anchor": {
      "command": "anchor",
      "args": ["mcp", "C:\\company\\ontology.yaml", "--documents", "C:\\company\\policies"]
    }
  }
}
```

If the client does not find `anchor`, write its whole path: `where anchor` on Windows, `which anchor` elsewhere.

## Claude Code

```bash
claude mcp add anchor -- anchor mcp /path/to/ontology.yaml
```

After a new build, restart the server: an ontology is read once, when it starts.
