# From the Python version

Version 2 is the engine and a command. The server is gone, and with it what only a server can do. If you need it, stay on the [last Python revision](https://github.com/trybacked/anchor/tree/0259a64): it keeps working but is no longer maintained.

## What stays

- **The format.** `anchor.ontology/v1` files written by the Python engine can be read by every command.
- **The model settings.** `ANCHOR_LLM_PROVIDER`, `ANCHOR_LLM_MODEL`, `ANCHOR_LLM_API_KEY`, `ANCHOR_LLM_BASE_URL`, `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` mean the same.
- **The way it works.** Quotes that must be in the document, SQL that the database must accept, and a mode without a model.

## What to do

1. Save what your server published: `anchor export ontology.yaml`, with the old command.
2. Install the new command, and check the file: `anchor inspect ontology.yaml`.
3. Point your agents to `anchor mcp ontology.yaml`. See [Agents](docs/mcp.md).
4. Build again when documents or tables change, and compare: `anchor diff ontology.yaml new.yaml`.

The old and the new program are both called `anchor`. Uninstall the first once you have the file: `uv tool uninstall trybacked-anchor`.

## What replaces what

| Python version | Now |
| -------------- | --- |
| `anchor connect`, `anchor upload`, `anchor build --wait` | `anchor build`, with `DATABASE_URL` and `--documents` |
| `anchor build --mode deterministic` | `anchor build --structure-only` |
| `ANCHOR_SAMPLE_VALUES=false` | `anchor build --no-samples` |
| `anchor-engine` in Python | The `anchor-engine` crate, or the command with `--json` |
| `search_terms`, `get_term`, `relationships`, `list_metrics` | `get_context` |
| `check_readiness` | Not needed: the file is there or it is not |
| `anchor-diff` | `anchor diff` |
| REST API, SDKs, tenants, stored keys | Nothing. Keep the file where your programs can read it |
| Embeddings | Nothing. Search uses words |
| Scanned PDFs read by the model | Nothing. Run OCR first |
