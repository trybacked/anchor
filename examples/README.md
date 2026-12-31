# Examples

Everything here is synthetic: a small store and the policy that explains how it
reports revenue. Use it to see what Anchor builds before you connect real data.

| File | What it shows |
| --- | --- |
| [`local_engine.py`](local_engine.py) | The engine as a library: SQLite + a PDF, no server and no Docker. Works without a model. |
| [`quickstart.py`](quickstart.py) | The Python SDK against a running server: choose a model, connect, upload, build, ask. |
| [`../packages/typescript/examples/quickstart.ts`](../packages/typescript/examples/quickstart.ts) | The same flow in TypeScript. |
| [`store/policy.md`](store/policy.md), [`store/policy.pdf`](store/policy.pdf) | The revenue policy, as Markdown and as the PDF the examples upload. |
| [`store/init.sql`](store/init.sql) | The PostgreSQL demo database that `docker compose up` starts. |
| [`store/sqlite.sql`](store/sqlite.sql) | The same six tables for SQLite. |
| [`store/reference.sql`](store/reference.sql) | The hand-written query the answer must agree with. |

## Try it in a minute

```sh
uv run python examples/local_engine.py
```

Without a model the engine still reads the schema, confirms joins against the
data and lifts the glossary out of the PDF, with a page citation for each
definition. Set a model to have it write every definition, read the whole
document and propose SQL for the metrics (for OpenAI export `OPENAI_API_KEY` instead):

```sh
export ANTHROPIC_API_KEY=...
export ANCHOR_LLM_MODEL=<model id>
uv run python examples/local_engine.py "What is our net revenue?"
```

## The question with a known answer

**What is net revenue for completed orders after refunds?**

The policy says net revenue is the amount paid on completed orders minus the
amount refunded. Run [`store/reference.sql`](store/reference.sql) to compute it
by hand: completed payments total 100 + 70, less two refunds of 10 and 20, so
the answer is **140.00**. The pending payment is excluded. Grouping refunds by
payment first avoids counting the same payment twice, which is the mistake a
naive join makes and the reason a shared definition matters.

## About `store/init.sql`

It is a one-time bootstrap for a fresh, isolated PostgreSQL volume and changes
cluster-wide access to `postgres` and `template1`. Do not run it on a shared
cluster. Compose runs it for you with a random password for the read-only
`anchor_reader` role.
