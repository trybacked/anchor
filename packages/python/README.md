# Anchor for Python

Ask questions about your business through the Python SDK and `anchor` CLI.

**Anchor Cloud (Coming Soon).** Once available, supply only a live `ANCHOR_API_KEY`.
`Anchor()` and the CLI will select the hosted API automatically.

## Install the local release candidate

`trybacked-anchor` is not published. With Python 3.11+ and uv, run
`uv venv` then `uv pip install ./packages/python` from the repository root.
Use a clean environment; the former `anchor-sdk` distribution uses the same import name.

## Query a published ontology

For self-hosting today, inject the workspace key as `ANCHOR_API_KEY` and set
`ANCHOR_BASE_URL` to your server, for example `http://localhost:8000`.
Activate the virtual environment and run `anchor doctor`.
Do not put keys or database URLs in arguments or source code.

```python
from anchor import Anchor

with Anchor() as client:
    if client.readiness().ready:
        print(client.ask("How many orders are there?").answer)
```

## Configuration

Live keys default to `https://api.backed.app` and always require HTTPS.
Test keys need an explicit non-production `ANCHOR_BASE_URL`. Local and legacy
keys (including historical 50-character `anchor_` tokens) default to
`http://localhost:8000` and cannot target Backed domains. Override the
endpoint only with a trusted origin, optionally ending in `/v1`.
`api_key`, `base_url` and `timeout` override environment settings.
Requests do not follow redirects or retry automatically.

Use `anchor --help` to explore commands. Treat exported files, answers and
ontology data as confidential. Licensed under Apache-2.0.
