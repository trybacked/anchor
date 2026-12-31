# Troubleshooting

Start with `docker compose ps -a`, then `curl --fail http://127.0.0.1:8000/v1/health` and
`anchor doctor` in your configured shell. `bootstrap` exiting with code 0 is normal. Do not paste
`.env`, resolved Compose output, SQL or credentials into tickets.

## Connecting

- **`Anchor` is missing or the import fails.** npm `0.6.0` is the old client. Install the
  [local tarball](typescript.md#install-from-this-repository) or the
  [local Python package](python.md#install-from-this-repository) in a fresh environment.
- **Configuration error before any request.** Check which process receives `ANCHOR_API_KEY` and
  `ANCHOR_BASE_URL`. Remove stale endpoint overrides. Test keys need an explicit non-production
  endpoint. Cloud is not available yet.
- **401.** Check the Compose project and [reload the mounted key](quickstart.md#2-load-the-workspace-key).
  After rotation, recreate the API before using the new key. Restart MCP clients to pick up
  environment changes.

## Sources and documents

- **422 `invalid_source` on registration.** Check the [allowlist, URL encoding and reader
  grants](sources.md). The host must resolve inside the container: `localhost` there is not your
  machine. A role that can write, create objects or connect to other databases is refused.
- **409 `source_moved`.** The source's address changed since registration. Register it again.
- **422 `invalid_document`.** The file is damaged, password-protected, empty or in a legacy
  Office format. `anchor-engine parse FILE` shows what the engine can extract.
- **A scanned PDF was skipped.** It has no text layer. Use a model that reads documents, or run
  OCR first. The build's `warnings` say which documents were skipped.

## Models

- **503 `models_disabled`.** No model is configured. Run `anchor models set`, or set
  `ANCHOR_LLM_MODEL` and a key on the server and apply with `docker compose up -d` (a restart
  does not reload the environment). Or build with `--mode deterministic`.
- **`models set` refuses the model id.** The provider does not offer that id to your key.
  `anchor models available --provider NAME` lists the ids it does offer.
- **502 `model_authentication`.** The provider rejected the key. Check that it belongs to the
  provider you selected and has access to the model.
- **429 `model_rate_limited`.** Anchor already retried. Lower `ANCHOR_BUILD_CONCURRENCY` or
  raise your provider limits.
- **502 `model_invalid_output`.** The model did not return the structure Anchor asked for, even
  after correction. Common with small local models. Use a stronger model.
- **403 `endpoint_not_allowed`.** The custom `base_url` is not listed in
  `ANCHOR_MODEL_ENDPOINTS`.
- **403 `models_locked`.** The operator set `ANCHOR_WORKSPACE_MODELS=false`.

## Builds

- **Healthy but `ready: false`.** Authentication works; nothing is published yet. Run
  `anchor build --wait` and inspect `anchor status BUILD_ID`.
- **A build failed.** `error` gives a safe one-line reason. The previous publication stays live.
  For the full traceback during development set `ANCHOR_DEBUG_ERRORS=true`.
- **"Build interrupted".** The worker stopped mid-build (a deploy, a crash). Start a new build:
  nothing is retried automatically, so a provider is never billed twice without you asking.
- **A build finished with warnings.** Read `warnings`: dropped findings whose quotes were not in
  the document, metrics whose SQL did not compile, skipped documents.
- **Few or no metrics.** Metrics need a model and a source. Documents that state formulas help
  most. Metrics a document defines but the schema cannot compute appear without SQL.
- **409 `rebuild_required`.** The published ontology predates this engine. Start a new build.

## Questions

- **422 `ask_failed`.** The model could not produce a valid query within the allowed
  corrections. Rephrase, or add a document that defines the terms in the question.
- **Timeouts, 429 `busy` or an incomplete stream.** Check [limits](api.md#limits). Disable
  proxy buffering and check idle deadlines. Do not replay a possibly billable question
  automatically.

## State

- **Missing data after a deployment.** Verify the project name, the metadata volume and the
  secret mounts. Stop writes and [restore the complete matching backup](self-hosting.md#persistence-and-recovery).
  Do not reset volumes to fix an authentication error.

For support, record the operation, HTTP status, `X-Request-ID` and `X-Anchor-Version`. Error
codes are listed in the [API reference](api.md#errors).
