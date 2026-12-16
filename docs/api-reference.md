# REST API v1

Use the [operation index](protocol.md) for all routes and [OpenAPI 3.1 JSON](openapi.json) for schemas, HTTP status codes, authentication and response headers. The running API serves the same document at `/openapi.json` and interactive documentation at `/docs`. Regenerate with `python -m apps.api.openapi` under the pinned Python 3.12 API environment. Schema generation requires no database, provider or gateway.

Send JSON under `/v1` with [Bearer authentication](authentication.md). Page offsets start at zero; limits are 1–100. Semantic search returns the top `limit` hits, not an offset cursor. `X-Anchor-Version` identifies the engine release; `X-Request-ID` identifies one attempt.

## Builds

Use a nonblank, non-secret `Idempotency-Key` of at most 1024 bytes for a submission you may need to repeat. Reuse with the same source returns the original job even after failure; reuse for a different source conflicts. Only one build can be active. Poll the returned ID until `ready`, `failed` or `cancelled`. A failed rebuild does not replace the published ontology. Client [timeouts](configuration.md) do not terminate a job.

## Streams and files

Set `stream: true` in the ask body. Parse SSE data as UTF-8 JSON according to `x-event-schema` in OpenAPI, not by HTTP chunk boundaries. Progress events precede a result or an in-band error. Require `[DONE]` after a successful result; a truncated response is not success. Do not buffer the stream at a proxy. The response header carries the request ID even on a late error.

Export returns `application/x-yaml`. Verify the SHA-256 of the unmodified bytes against `X-Content-SHA256` and the requested digest, if any. Do not reserialize through a YAML parser before hashing.

## Errors

```json
{"error":{"code":"invalid_api_key","message":"The provided API key is invalid.","request_id":"req_example"}}
```

The gateway example above uses HTTP 401; the self-hosted engine retains `unauthorized`. Handle status first and tolerate new codes. Do not display arbitrary upstream messages or log bodies.

- 400 invalid parameters or idempotency key; 422 validation failure. Correct the request.
- 401 missing or invalid credential; 403 denied by policy; 404 resource absent.
- 409 conflicts with current state, including `not_ready` and `build_active`. Check readiness or poll the job.
- 429 `busy` or rate limit. Respect `Retry-After` when provided. Cloud `usage_limit_exceeded` requires a quota reset; 402 `insufficient_credits` requires account action.
- 500 internal failure; 502 engine/upstream failure; 503 `models_disabled`, missing workspace or Cloud `workspace_unavailable`; 504 engine timeout. Check state before replaying work. Never blindly retry model calls.
