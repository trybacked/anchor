# Python SDK and CLI

From the repository root, install the local package with Python 3.11+:

```sh
uv venv
uv pip install ./packages/python
```

Activate the environment (`source .venv/bin/activate` or `.venv\Scripts\Activate.ps1` in PowerShell).
Provide `ANCHOR_API_KEY` and, for registration, `DATABASE_URL` via your environment or secret manager.
`ANCHOR_BASE_URL` defaults to `http://localhost:8000`; use an HTTPS origin outside loopback.
Do not include `/v1`. The client rejects redirects and does not retry requests.

```python
import os

from anchor import Anchor

with Anchor() as client:
    source = client.connect(url=os.environ["DATABASE_URL"])
    job = client.build(source_id=source.id).wait(timeout=600)
    if job.status != "ready":
        raise RuntimeError(f"Build {job.id}: {job.status}")
    for term in client.search("orders").items:
        print(term.id, term.name)
    print(client.ask("How many orders are there?").answer)
    for event in client.stream("How many orders are there?"):
        print(event.stage if event.type == "progress" else event.answer)
    yaml_bytes = client.export(digest=job.digest)
```

`Anchor(api_key=..., base_url=...)` overrides environment defaults. `sources()`, `terms()` and
`relationships()` take `skip=0, limit=50`; `search(query, limit=50)` returns ranked hits.
Pages expose `.items`, `.total`, `.skip` and `.limit` (1–100). Use `source(id)`, `remove_source(id)`,
`get(term_id)`, `ontology()` and `readiness()` for individual operations.

`build()` accepts `idempotency_key=`. `wait()` returns a new build on `ready`, `failed` or
`cancelled`. A timeout does not cancel the job: use `status(id)` to resume polling or `cancel(id)`
to request cancellation. Catch `AnchorError` for SDK failures, `APIError` for HTTP errors
(`status`, `code`, `request_id`), `AnchorTimeout` for timeouts and `IntegrityError` for a missing
or mismatched export SHA-256. Avoid logging payloads, which can contain sensitive data.

## CLI

```sh
anchor connect
anchor sources
anchor source SOURCE_ID
anchor build SOURCE_ID --wait --timeout 600
anchor status BUILD_ID
anchor readiness
anchor search orders --limit 5
anchor get TERM_ID
anchor ask "How many orders are there?"
anchor stream "How many orders are there?"
anchor terms --skip 0 --limit 10
anchor relationships
anchor ontology
anchor export ontology.yaml
```

Replace IDs with values from previous commands. `anchor cancel BUILD_ID` requests cancellation;
`anchor remove-source SOURCE_ID` deletes a registration. Set `ANCHOR_IDEMPOTENCY_KEY` for a
specific build if needed. `ask` and `stream` omit SQL and rows unless `--show-sql` or `--show-rows`
is passed. Streaming emits one JSON object per line. `export` accepts `--digest DIGEST`, verifies
the bytes before writing and never overwrites an existing file. Use a private directory, especially
on Windows where files inherit directory ACLs (POSIX creation mode: `0600`).

Run the mocked tests with `uv run --no-project --with ./packages/python --with pytest pytest -q tests/test_python_sdk.py`.
