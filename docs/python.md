# Python SDK

`trybacked-anchor` is a typed, synchronous client for the [REST API](api.md). It also provides
the [`anchor` command](cli.md). Python 3.11 or newer.

**[Anchor Cloud](cloud.md) (Coming Soon).** A live `ANCHOR_API_KEY` will be enough for
`Anchor()`. Use the [quickstart](quickstart.md) to run the same SDK against your own server today.

## Install from this repository

The package is not on PyPI yet. From the repository root:

```sh
uv venv
uv pip install ./packages/python
```

The distribution is `trybacked-anchor` `1.0.0rc2`; the import is `anchor`. Do not install the
former `anchor-sdk` in the same environment.

## Connect, upload, build and ask

```python
import os

from anchor import Anchor

with Anchor() as anchor:
    # Register what to learn from. The database URL is a secret: read it from the environment.
    source = anchor.connect(os.environ["DATABASE_URL"])
    # A path works too: anchor.upload("finance/revenue-policy.pdf")
    document = anchor.upload(b"Net revenue means paid amounts minus refunds.", name="policy.md")

    # Build once, then reuse the published ontology for every question.
    build = anchor.build(source.id, document_ids=[document.id]).wait(timeout=600)
    if build.status != "ready":
        raise RuntimeError(f"Build {build.id}: {build.status}")

    for term in anchor.search("orders").items:
        print(term.id, term.name)
    for metric in anchor.metrics().items:
        print(metric.name, "verified SQL" if metric.verified else "formula only")

    # For an agent of yours that writes its own SQL: definitions, rules and tables, as text.
    print(anchor.context("How many orders are there?").text)

    print(anchor.ask("How many orders are there?").answer)
    for event in anchor.stream("How many orders are there?"):
        print(event.stage if event.type == "progress" else event.answer)

    yaml_bytes = anchor.export(digest=build.digest)
```

## Choose the model

```py
offered = anchor.available_models(
    provider="anthropic", api_key=key
)  # checks the key, stores nothing
anchor.configure_models(
    chat={"provider": "anthropic", "model": offered.models[0].id, "api_key": key, "effort": "high"},
    embedding={"model": "text-embedding-3-small", "api_key": openai_key},  # optional
)
anchor.models()  # what is in effect; keys are never returned
anchor.reset_models()  # back to the server defaults
```

`chat` takes `provider` (`openai`, `anthropic`, `openai-compatible`), `model`, `api_key`, and
optionally `base_url` and `effort`. Omit `api_key` to keep the stored one. See [models](models.md).

## Reference

| Method | |
| --- | --- |
| `connect(url)` · `sources()` · `source(id)` · `remove_source(id)` | [Sources](sources.md). |
| `upload(file, name=, media_type=)` · `documents()` · `document(id)` · `remove_document(id)` | [Documents](documents.md). `file` is a path or bytes. |
| `models()` · `configure_models(chat=, embedding=)` · `reset_models()` · `available_models(provider=, api_key=, base_url=)` | [Models](models.md). |
| `build(source_id=None, document_ids=, mode=, instructions=, language=, idempotency_key=)` | Starts a build and returns it. |
| `builds()` · `status(id)` · `cancel(id)` · `readiness()` | |
| `ontology()` · `terms()` · `get(term_id)` · `relationships()` · `metrics()` · `rules()` | The published ontology. |
| `search(query, limit=50)` | Ranked terms. |
| `overview(budget=None)` | The ontology as text: whole (`.complete`) when it fits, otherwise a map. What an agent reads first. |
| `context(question, budget=None)` | What an agent needs to know for a question: `.text`, with the ids of the `.terms`, `.metrics`, `.rules` and `.tables` in it, the `.unknown` words and whether it was `.truncated`. No model is called. |
| `ask(question)` · `stream(question)` | An answer, or progress events followed by the answer. |
| `export(digest=None)` | The YAML bytes, verified against the server's SHA-256. |

List methods take `skip=0, limit=50` and return a page with `.items`, `.total`, `.skip` and
`.limit`. Results are Pydantic models; fields added by a newer server are kept.

`build().wait(timeout=300)` polls until the build is `ready`, `failed` or `cancelled` and returns
the final build. A timeout stops waiting, not the build: use `status(id)` to resume or
`cancel(id)` to stop it. `build.mode` says whether a model was used, `build.usage` what it cost,
`build.warnings` what was skipped.

## Configuration

`Anchor(api_key=..., base_url=..., timeout=...)` take precedence individually over
`ANCHOR_API_KEY`, `ANCHOR_BASE_URL` and `ANCHOR_TIMEOUT`. The request timeout defaults to 915
seconds.

- `anchor_live_` keys default to `https://api.backed.app` and always require HTTPS.
- `anchor_test_` keys require a trusted, explicit non-production endpoint.
- `anchor_local_` and other keys default to `http://localhost:8000` and cannot target
  `backed.app` or its subdomains.

Give an origin, optionally followed by `/v1`. Userinfo, query strings, fragments and redirects
are rejected. Plain HTTP is limited to `localhost`, `127.0.0.1` and `[::1]`. Requests are never
retried automatically.

## Errors

```py
from anchor import AnchorError, APIError, ModelsDisabledError

try:
    answer = anchor.ask("What is our churn?")
except ModelsDisabledError:
    ...  # no model configured: anchor.configure_models(...)
except APIError as error:
    print(error.status, error.code, error.request_id)
```

Every failure is an `AnchorError`. `APIError` carries `status`, `code` and `request_id`; its
subclasses include `AuthenticationError`, `NotFoundError`, `ConflictError`, `ValidationError`,
`PayloadTooLargeError`, `RateLimitError`, `ServerError` and `ModelsDisabledError`. `AnchorTimeout`
covers timeouts, `IntegrityError` a missing or wrong export checksum, `StreamError` a failure
reported after a stream started.

Exception messages are safe to show: they never include the request, the key or text sent by the
server. Branch on `error.code` ([list](api.md#errors)). Avoid logging answers, SQL and rows.

## Tests

```sh
uv run pytest tests/sdk -q
```

The suite uses a mock transport and a loopback server; it needs no Anchor server and no model.
