<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-white.png" />
    <img src="docs/assets/logo-black.png" alt="Anchor" width="480" />
  </picture>
  <p>
    <strong>The open-source ontology layer for AI agents</strong><br />
    Anchor reads a database and the documents that explain it, and gives every agent the same definitions
  </p>
  <p>
    <img src="https://img.shields.io/badge/Rust-2024-B7410E?style=for-the-badge&logo=rust&logoColor=white" alt="Rust" />
    <img src="https://img.shields.io/badge/AI-OpenAI_%7C_Claude-000000?style=for-the-badge" alt="OpenAI or Claude" />
    <img src="https://img.shields.io/badge/Agents-MCP-1B4D3E?style=for-the-badge&logo=modelcontextprotocol&logoColor=white" alt="MCP" />
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-blue?style=for-the-badge" alt="License: Apache 2.0" /></a>
  </p>
</div>

Does *net revenue* leave out pending orders and subtract refunds? The schema does not say, but the finance policy does. Anchor reads both. It ties each business word to its tables, keeps the sentence and the page that prove it, writes the SQL of each measure and tries it on your database.

The result is one YAML file you can read, review in a pull request and give to your agents.

## Start

You need [Rust](https://rustup.rs) 1.90 or later. On Windows, also Visual Studio Build Tools with "Desktop development with C++".

```bash
git clone https://github.com/trybacked/anchor.git
cd anchor
cargo install --path crates/anchor-cli

anchor example                               # a made-up store: a database and its policy
anchor build --database store/store.db --documents store/policy.md
anchor inspect ontology.yaml
```

This needs no key: without a model Anchor uses the structure, the data and the glossaries it finds. With a model it reads the documents in full and writes the SQL:

```bash
export ANTHROPIC_API_KEY=...                 # or OPENAI_API_KEY
anchor models                                # the models your key can use
export ANCHOR_LLM_MODEL=<one of them>
anchor build --database store/store.db --documents store/policy.md --force
anchor ask ontology.yaml "What is net revenue?" --database store/store.db
```

The answer for the store is 140.

For PostgreSQL leave out `--database` and set `DATABASE_URL`, with a role that can only read.

## What it gives

```yaml
metrics:
- id: net_revenue
  name: Net revenue
  formula: amount paid on completed orders minus amount refunded
  sql: SELECT sum(p.amount) - ...
  verified: true          # the database accepted it
  evidence:
  - source: doc.policy
    quote: Net revenue is defined as the amount paid on completed orders minus the amount refunded.
    section: Glossary
```

| | |
| --- | --- |
| **Terms** | What each word means, its synonyms and the tables that hold it |
| **Relationships** | How tables join. Keys nobody declared are found, and confirmed on the data |
| **Measures** | The formula of the business and the SQL. SQL that the database refuses is never kept |
| **Rules** | What always applies, what applies to one subject, and which rule replaced an older one |
| **Evidence** | The words of the document. A definition whose quote is not in the document is dropped |

It reads SQLite and PostgreSQL, and PDF, Word, PowerPoint, Excel, CSV, HTML, Markdown and text. From a database, documents or both. Every field is described in the [ontology format](docs/ontology-format.md).

## For agents

`anchor mcp` serves an ontology through the [Model Context Protocol](https://modelcontextprotocol.io). In Claude Desktop, Cursor and similar:

```json
{
  "mcpServers": {
    "anchor": {
      "command": "anchor",
      "args": ["mcp", "/path/to/ontology.yaml", "--documents", "/path/to/documents"]
    }
  }
}
```

An agent gets `get_overview`, the whole ontology or a map of it when it is large, and `get_context`, what matters for one question. With a model and a database there is also `ask_question`, which writes and runs the query. Nothing it offers changes anything. [More on agents](docs/mcp.md).

## The command

| To | Run |
| -- | --- |
| Build | `anchor build --database store.db --documents policies/` |
| Use no model, even with a key at hand | `anchor build --structure-only` |
| Keep data values out of prompts and of the file | `anchor build --no-samples` |
| Say something the files do not | `anchor build --instructions "Amounts are in euros"` |
| Find a word, or all that matters for a question | `anchor search`, `anchor context` |
| Answer from the data | `anchor ask` |
| See what changed between two builds | `anchor diff old.yaml new.yaml` |
| See a document as Anchor reads it | `anchor parse policy.pdf` |

`anchor --help` lists the rest. With `--json` the result goes to stdout as one JSON value. Exit codes: 0 ok, 1 failure, 2 usage, 3 setup, 4 not found.

| Variable | |
| -- | --- |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `ANCHOR_LLM_API_KEY` | The key. The last one wins |
| `ANCHOR_LLM_MODEL` | The model. Without it, or `--model`, no model is used |
| `ANCHOR_LLM_PROVIDER` | `openai`, `anthropic` or `openai-compatible`, when the model does not make it clear |
| `ANCHOR_LLM_BASE_URL` | A gateway or a server of yours that speaks the OpenAI API |
| `DATABASE_URL` | PostgreSQL. Never accepted as an argument, where others could read it |

## When it helps

Anchor does not make an agent more accurate than a complete, well-kept prompt. It gives the same definitions without anybody writing and updating that prompt for each agent. It is worth it with many documents, with several agents or teams, and where departments use one word for different things.

For one small company with a few pages of documentation, put them in the prompt.

## Where the data goes

| Data | Leaves the computer |
| ---- | ------------------- |
| Database and files | No. The database is only read, and only through read-only connections |
| Names of tables and columns, parts of documents, up to five values for each column | Yes, to the provider you chose, only when a model is named. `--no-samples` leaves the values out |
| Values of columns that look personal | No, when building: they are recognized and left out |
| The rows that answer a question | Yes, to the provider, when you use `ask` |
| The ontology file | It is yours. It holds definitions, structure and, unless you say otherwise, a few values |

There is no telemetry. SQL written by a model is parsed first: one `SELECT`, over known tables, without functions that write, wait or open files.

## Limits

- Scanned PDFs have no text to read: run OCR first.
- Search works on words, not on vectors. Ask in the language of the ontology.
- A model can be wrong. Review the file before others rely on it: that is why it is a file.

## Code

```
crates/
  anchor-engine   databases, documents, build, search and answers. A library
  anchor-cli      the `anchor` command and its MCP server
docs/             architecture, ontology format, agents
examples/         the made-up store, for SQLite and PostgreSQL
```

[Architecture](docs/architecture.md) says how the parts fit and what must always be true. [Contributing](CONTRIBUTING.md) says how to change them.

Anchor was first written in Python, with a server and SDKs. Its last state is [here](https://github.com/trybacked/anchor/tree/0259a64), and [Migration](MIGRATION.md) says what changed.

## License

© 2026 [Backed](https://backed.app). Licensed under [Apache-2.0](LICENSE). See [NOTICE](NOTICE).
