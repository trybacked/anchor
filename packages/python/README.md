# Anchor for Python

Build a shared business vocabulary from your database and documents, and ask questions about
your business, through the Python SDK and the `anchor` command.

**Anchor Cloud (Coming Soon).** Once available, supply only a live `ANCHOR_API_KEY`.
`Anchor()` and the CLI will select the hosted API automatically.

## Install the release candidate

`trybacked-anchor` is not published. With Python 3.11+ and uv, run `uv venv` then
`uv pip install ./packages/python` from the repository root. Use a clean environment: the former
`anchor-sdk` distribution uses the same import name.

## Query a published ontology

For self-hosting today, inject the workspace key as `ANCHOR_API_KEY` and set `ANCHOR_BASE_URL`
to your server, for example `http://localhost:8000`. Run `anchor doctor` to check access. Do not
put keys or database URLs in arguments or source code.

```python
from anchor import Anchor

with Anchor() as client:
    if client.readiness().ready:
        print(client.ask("How many orders are there?").answer)
        # For an agent that writes its own SQL: what the question depends on, as text.
        print(client.context("How many orders are there?").text)
```

## Build one

Register the read-only database in `DATABASE_URL`, add the documents that explain it, choose a
model your key can use (read from `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`) and build:

```sh
anchor connect
anchor upload policies/revenue.pdf
anchor models available --provider anthropic
anchor models set --model <model id>
anchor build --wait
anchor metrics
```

The same operations exist on the client: `connect`, `upload`, `configure_models`, `build`,
`terms`, `metrics`, `rules`, `search`, `overview`, `context`, `ask`, `stream`, `export`. See the
[SDK guide](../../docs/python.md) and the [CLI reference](../../docs/cli.md).

## Configuration

Live keys default to `https://api.backed.app` and always require HTTPS. Test keys need an
explicit non-production `ANCHOR_BASE_URL`. Local keys default to `http://localhost:8000` and
cannot target Backed domains. Override the endpoint only with a trusted origin, optionally ending
in `/v1`. `api_key`, `base_url` and `timeout` override environment settings. Requests do not
follow redirects and are never retried automatically.

Treat exported files, answers and ontology data as confidential. Licensed under Apache-2.0.
