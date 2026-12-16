# Python SDK

**[Anchor Cloud](cloud.md) (Coming Soon).** A live `ANCHOR_API_KEY` will be enough for `Anchor()`. Use the [self-hosted quickstart](local-quickstart.md) to run the same SDK today.

## Install from this repository

The distribution is `trybacked-anchor` version `1.0.0rc1`; import `anchor`.
Do not install the former `anchor-sdk` in the same environment. From the repository root,
install the local release candidate with Python 3.11+:

```sh
uv venv
uv pip install ./packages/python
```

Activate the environment (`source .venv/bin/activate` or `.venv\Scripts\Activate.ps1` in PowerShell).
Provide `ANCHOR_API_KEY` and, for registration, `DATABASE_URL` via your environment or secret manager.
Explicit `Anchor(api_key=..., base_url=..., timeout=...)` options take precedence individually
over `ANCHOR_API_KEY`, `ANCHOR_BASE_URL` and `ANCHOR_TIMEOUT`. An empty setting is invalid.
The request timeout defaults to 915 seconds; use a positive finite number of seconds.

- `anchor_live_` keys default to `https://api.backed.app` and always require HTTPS.
- `anchor_test_` keys require a trusted, explicit non-production endpoint.
- `anchor_local_` and legacy keys default to `http://localhost:8000`. They cannot target
  `backed.app` or its subdomains. A historical `anchor_` plus 43 URL-safe characters
  is always legacy, even if it looks like a live key.

Only use endpoints you trust with your credentials. Specify an origin, optionally followed by
`/v1` and/or a trailing slash. Userinfo, query strings, fragments and redirects are rejected.
HTTP is limited to `localhost`, `127.0.0.1` and `[::1]` for non-live keys. No automatic retries.
Run [anchor doctor](cli.md) to test authenticated readiness before registering a database.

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

Specific `APIError` subclasses include `BadRequestError`, `AuthenticationError`,
`PaymentRequiredError`, `PermissionDeniedError`, `NotFoundError`, `ConflictError`,
`ValidationError`, `RateLimitError` and `ServerError`. Recognized service codes take
precedence: `UsageLimitExceededError`, `InsufficientCreditsError` and
`WorkspaceUnavailableError`. Display the exception message, not arbitrary response fields.

Run the mocked tests with `uv run --no-project --with ./packages/python --with pytest pytest -q tests/test_python_sdk.py`.
