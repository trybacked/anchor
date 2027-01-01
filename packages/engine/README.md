# anchor-engine

The engine behind [Anchor](../../README.md): it builds a business ontology from a database and
from documents with the model you choose, and answers questions from it. A Python library and a
command line. No server, no storage, four dependencies.

```sh
uv pip install "./packages/engine[all]"
```

`all` adds the `pdf`, `postgres` and `vectors` extras. For OpenAI export `OPENAI_API_KEY` and pass
`--provider openai`.

```sh
export ANTHROPIC_API_KEY=...
anchor-engine models --provider anthropic
anchor-engine build --database store.db --documents policies/ --model <model id> --out ontology.yaml
anchor-engine context ontology.yaml "What is net revenue?"
anchor-engine ask ontology.yaml "What is net revenue?" --database store.db --model <model id>
```

`context` prints what an agent needs to know for a question: definitions, SQL, rules, tables.

```python
import anchor_engine as anchor

models = anchor.ModelSettings.from_env().build()
result = anchor.build(
    database=anchor.SqliteSource("store.db"),
    documents=[anchor.Document.from_path("policies/revenue.pdf")],
    chat=models.chat,
)
print(result.mode, len(result.ontology.terms), result.warnings)
```

Without a model the build is deterministic: schema, data-confirmed joins and explicit glossary
lines. With one, the engine writes definitions, reads documents in full and proposes metrics,
and publishes only what it can check: quotes found in the document, SQL that passes a read-only
gate and compiles.

- Guide: [docs/engine.md](../../docs/engine.md)
- Document format: [docs/ontology-format.md](../../docs/ontology-format.md)
- Providers and what is sent to them: [docs/models.md](../../docs/models.md)
- Runnable example: [examples/local_engine.py](../../examples/local_engine.py)

Python 3.12+. Apache-2.0.
