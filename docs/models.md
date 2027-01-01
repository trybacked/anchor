# Models

Anchor does not ship a model and does not choose one for you. You connect a provider key and
pick the model that writes ontologies, reads documents and answers questions.

| Provider | `provider` | Key | Notes |
| --- | --- | --- | --- |
| OpenAI | `openai` | `OPENAI_API_KEY` | Chat and embeddings. |
| Anthropic (Claude) | `anthropic` | `ANTHROPIC_API_KEY` | Chat. Reads scanned PDFs. No embeddings API: pair with OpenAI embeddings or use keyword search. |
| Anything that speaks the OpenAI API | `openai-compatible` | optional | Azure OpenAI, gateways, vLLM, Ollama, LM Studio. Set `base_url`. |

Use any chat model your key can access. Model ids change often, so Anchor never hard-codes
them: list what your key offers and choose.

## Connect a key and choose a model

There are two places to configure models. Use one.

### Per workspace, through the API

The workspace stores its own key and choice. This is what a settings screen would call.
`available` checks the key and lists its models without storing anything, `set` checks the key and
the model id and then saves them, and `anchor models` shows what is in effect, never the key. For
OpenAI export `OPENAI_API_KEY` and pass `--provider openai`.

```sh
export ANTHROPIC_API_KEY=...
anchor models available --provider anthropic
anchor models set --model <model id>
anchor models
```

```python
from anchor import Anchor

with Anchor() as anchor:
    offered = anchor.available_models(provider="openai", api_key=key)  # nothing stored yet
    anchor.configure_models(
        chat={"provider": "openai", "model": offered.models[0].id, "api_key": key},
        embedding={"model": "text-embedding-3-small"},  # optional, reuses the chat key
    )
```

```ts
const offered = await anchor.availableModels({ provider: "anthropic", apiKey });
await anchor.configureModels({
  chat: { provider: "anthropic", model: offered.models[0].id, apiKey, effort: "high" },
});
```

- The key is encrypted at rest with the workspace's data key and **never returned**. Reads show
  `api_key_set: true`.
- To change the model, send the settings again without `api_key`: the stored key is kept as
  long as the provider and the endpoint are unchanged. A key is never carried to another endpoint.
- A workspace with its own settings uses exactly those. It never falls back to the server's key.
- `anchor models reset` forgets them and returns to the server defaults.

### For the whole server, through the environment

The operator sets defaults that apply to every workspace without its own settings.

```dotenv
ANCHOR_LLM_MODEL=<model id>
ANTHROPIC_API_KEY=...                 # or OPENAI_API_KEY, or ANCHOR_LLM_API_KEY for any provider
ANCHOR_EMBEDDING_MODEL=text-embedding-3-small   # optional
```

The provider is inferred from the model name (`claude…` is Anthropic; `gpt-…`, `o1`… are
OpenAI). For any other name set `ANCHOR_LLM_PROVIDER`. All variables are in
[configuration](configuration.md#models). With Compose, put them in `.env` and run
`docker compose up -d`; a restart alone does not reload the environment.

Set `ANCHOR_WORKSPACE_MODELS=false` to stop workspace keys from storing their own settings.

## OpenAI-compatible endpoints

```sh
anchor models set --model llama3 --base-url http://host.docker.internal:11434/v1
```

`base_url` is the root that serves `/chat/completions`. A key is optional. Embeddings work the
same way with `--embedding-base-url`.

A custom endpoint makes the **server** open connections to an address the caller chose. One
trusted workspace may point anywhere. In [multi-tenant mode](multi-tenancy.md) custom endpoints
are refused unless the operator lists their origins in `ANCHOR_MODEL_ENDPOINTS`.

The quality of an ontology depends on the model. Small local models often fail to return the
structured output Anchor requires; builds then fail with `model_invalid_output`.

## How models are used

| Step | Requests |
| --- | --- |
| Read documents | One per passage of about 6,000 characters; one per scanned PDF. |
| Tell the parts of the organization apart | One for up to 80 documents, then one more for every 80. |
| Merge glossaries | One when several names may mean the same thing. |
| Find replaced rules | One for each group of rules that look alike and come from different documents. |
| Describe tables | One per table. |
| Describe relationships | One per batch of 40. |
| Propose metrics | One for each group of related tables, plus one repair for each query that does not compile. |
| Embeddings (optional) | Batched; one vector per term, metric, rule and document passage. |
| `get_overview`, `get_context` | None. With an embedding model, one short embedding for each context. |
| Answer a question | Usually two: plan, then answer. More if a query is repaired. |

As a measure: 7 or 8 documents with 11 to 13 tables took 24 to 29 requests, and 338 documents
with 74 tables 455 requests, 0.57 million input and 0.19 million output tokens. Requests do not
grow with the organization: half of them had fewer than 4,000 characters in both cases, and the
longest went from 38,000 to 51,000.

Requests run four at a time by default (`ANCHOR_BUILD_CONCURRENCY`). Each build reports its
`usage`: requests and input and output tokens. Rate limits and transient provider errors are
retried twice with backoff, honoring `Retry-After`.

Anchor asks for structured output that matches a JSON schema and validates every reply. An
invalid reply is sent back with the validation error, up to twice. With `effort` you trade depth for
cost on models that support it (`low`, `medium`, `high`, `xhigh`, `max`).

### Provider details

- **Anthropic.** `POST /v1/messages` with `output_config.format` for JSON-schema output.
  Sampling parameters are never sent, because current models reject them. Scanned PDFs are
  attached as documents. `ANCHOR_ANTHROPIC_VERSION` overrides the `anthropic-version` header.
- **OpenAI.** Chat Completions with `response_format: json_schema` (strict).
- **Compatible endpoints.** If an endpoint rejects strict schemas, Anchor steps down to JSON
  mode and then to plain instructions, and remembers what worked.

## What is sent to the provider

Everything in this table leaves your infrastructure when a model is configured.

| | Sent | Control |
| --- | --- | --- |
| Table and column names, types, keys | Always | — |
| Column statistics (null rate, distinct count) | Always | — |
| Example values (up to five per column) | By default | `ANCHOR_SAMPLE_VALUES=false` sends none |
| Columns that look personal (email, phone, IBAN, card…) | **Never** sampled | Detected by name and by content |
| Text of uploaded documents | When building in `llm` mode | Upload only what the provider may read |
| Scanned PDFs, as files | When the model reads documents | — |
| Questions | When asking | — |
| Query results (up to 50 rows) | When asking, to write the answer | — |

Nothing is sent to Backed. There is no telemetry.

With no model configured nothing is sent anywhere: builds are deterministic and `ask` returns
`models_disabled`.

## Embeddings and search

Without an embedding model, search is keyword-based (BM25 over names, synonyms, descriptions
and columns). With one, Anchor also embeds every term, metric, rule and passage at build time and
combines both rankings. Vectors are stored with the build; changing the embedding model requires a rebuild.

## Verify before production

The automated suite checks Anchor's requests against mocked provider APIs. Before relying on a
model, run the [acceptance checks](acceptance.md) with your own key.
