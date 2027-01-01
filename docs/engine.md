# The engine

`anchor-engine` is the part of Anchor that builds and queries ontologies. The server is a thin
layer over it. You can use the engine directly, as a Python library or a command line, with no
server, no Docker and no PostgreSQL of your own: useful for trying Anchor, for notebooks, for CI
and for embedding it in another product.

```sh
uv pip install "./packages/engine[all]"
```

`all` adds the `pdf`, `postgres` and `vectors` extras. `vectors` is numpy: search with embeddings
works without it, about forty times slower. From a clone of this repository `uv run anchor-engine`
works without installing anything.

Python 3.12 or newer. The core depends only on `httpx`, `pydantic`, `PyYAML` and `sqlglot`.
Provider SDKs are not used: OpenAI and Anthropic are called over plain HTTP.

## Command line

List what your key can use (for OpenAI export `OPENAI_API_KEY` and pass `--provider openai`),
then build from a SQLite file and some documents:

```sh
export ANTHROPIC_API_KEY=...
anchor-engine models --provider anthropic
anchor-engine build --database store.db --documents policies/ --model <model id> --out ontology.yaml
```

For PostgreSQL export the URL of a read-only role as `DATABASE_URL` and leave out `--database`.
Leave out both to build from documents alone.

Summarize and validate the result, search it, read what an agent would read (`overview`,
`context`), ask, or look at the text extracted from a document:

```sh
anchor-engine inspect ontology.yaml
anchor-engine search ontology.yaml "revenue"
anchor-engine overview ontology.yaml
anchor-engine context ontology.yaml "What is net revenue?"
anchor-engine ask ontology.yaml "What is net revenue?" --database store.db --model <model id>
anchor-engine parse policies/revenue.pdf
```

Without `--model` (and without `ANCHOR_LLM_MODEL`) a build is deterministic. `--no-samples`
keeps data values out of prompts and output. `--mode llm` fails instead of falling back when no
model is configured.

## Library

```python
import anchor_engine as anchor

models = anchor.ModelSettings.from_env().build()  # ANCHOR_LLM_*, ANCHOR_EMBEDDING_*
source = anchor.connect("postgresql://reader:...@host/db")  # or anchor.SqliteSource("store.db")

result = anchor.build(
    database=source,
    documents=[anchor.Document.from_path("policies/revenue.pdf")],
    chat=models.chat,
    embedder=models.embedder,
    options=anchor.BuildOptions(instructions="B2B SaaS. Amounts are in EUR."),
)
print(result.mode, result.usage.requests, result.warnings)
open("ontology.yaml", "wb").write(result.document)  # canonical YAML; result.digest is its SHA-256

answer = anchor.answer(
    "What was net revenue last quarter?",
    ontology=result.ontology,
    chat=models.chat,
    database=source,
    index=anchor.SearchIndex(result.ontology, result.embeddings),
    embedder=models.embedder,
)
print(answer.answer, answer.sql)

# For an agent that writes its own SQL: what a question depends on, as text. No model.
index = anchor.SearchIndex(result.ontology, result.embeddings, result.passages)
found = anchor.look_up("Net revenue by month", ontology=result.ontology, index=index)
print(found.text)
```

[`examples/local_engine.py`](../examples/local_engine.py) is a complete, runnable version.

### Main entry points

| | |
| --- | --- |
| `build(database=, documents=, chat=, embedder=, options=, progress=, checkpoint=)` | Returns a `BuildResult`: `ontology`, `document` (bytes), `digest`, `mode`, `embeddings`, `usage`, `warnings`. |
| `ask(question, ontology=, chat=, database=, index=, embedder=, options=)` | A generator of `Progress` events ending with one `Answer`. `answer(...)` returns just the answer. |
| `look_up(question, ontology=, index=, embedder=, budget=8000)` | A `Context`: what an agent needs to know for the question, as `text` of at most `budget` characters, and the ids of what it contains. |
| `overview(ontology, budget=30000)` | An `Overview`: the whole ontology as `text` when it fits (`complete`), otherwise a map. |
| `SearchIndex(ontology, embeddings=None, passages=())` · `.search(query, limit=, embedder=)` | Keyword search, plus vectors when available. Immutable: build one for each published ontology and share it. |
| `from_yaml(bytes)` · `to_yaml(ontology)` | The [document format](ontology-format.md). |
| `Document(name=, data=)` · `Document.from_path(path)` | A file to learn from. |
| `SqliteSource(path)` · `PostgresSource(url)` · `connect(url)` | Read-only sources. |
| `ModelSettings.from_env()` · `ModelSettings.parse({...})` · `.build()` | Model configuration and live clients. |
| `available_models(provider, api_key=, base_url=)` | What a key can use. |

`BuildOptions` controls the mode, name, business `instructions`, output `language`, sampling
(`profile=ProfileOptions(examples=0)` sends no values), request `concurrency`, whether to infer
undeclared joins and how many metrics to propose on top of the documented ones.

`progress(stage, step, completed, total)` reports progress. `checkpoint()` is called between
model requests and database reads: raise from it to cancel a build or enforce a deadline.

### Errors

Every failure is an `EngineError` with a stable `code`. `str(error)` is always safe to show to a
user; provider and driver details live in `error.detail`, for your logs only. Notable classes:
`ModelsNotConfigured`, `ModelAuthenticationError`, `ModelRateLimited`, `ModelRefused`,
`StructuredOutputError`, `SourceError`, `UnsafeSqlError`, `DocumentError`, `OntologyError`,
`DeadlineExceeded`, `CancelledError`.

### Bring your own model

A chat model is any object with `provider`, `model`, `supports_documents` and
`complete(request) -> response` (see `anchor_engine.llm.base`). The engine validates every reply
itself, so a custom client only has to return text. `anchor_engine.testing.ScriptedChat` is a
stand-in for tests that answers from a function instead of a network.

## How a build works

1. **Catalog.** Read tables, columns and keys. Sample rows for statistics and example values.
2. **Knowledge.** Parse documents, split them into passages, extract concepts, relationships,
   metrics and rules, and keep only what its quote proves. Find the parts of the organization that
   speak differently, merge names that mean the same inside each, and link every rule to the one
   that replaced it.
3. **Schema.** One term per table. Propose joins the schema does not declare and keep those the
   data confirms. Derive relationships, including many-to-many through link tables.
4. **Semantics.** Describe tables and columns, connect document concepts to terms, describe
   relationships, attach rules.
5. **Metrics.** Propose SQL for each group of related tables, with the rules that speak of its
   measures; pass it through the read-only gate, compile it, repair once.
6. **Embeddings.** Optional.
7. **Validation.** Check every reference, then serialize canonically.

See [concepts](concepts.md) for what each safeguard guarantees and [architecture](architecture.md)
for the module layout.
