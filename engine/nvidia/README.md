# NVIDIA library adapter

`adapter.py` targets [Auto Ontology 48dd493](https://github.com/NVIDIA/auto-ontology/tree/48dd4938aacaa8d8a80b87399cb5247abed94058).
Anchor authenticates callers and starts a private, single-operation process. No
upstream HTTP server, scheduler, UI, or identity headers are involved. Imports
are deferred because some upstream modules create model clients on import.

## Runtime contract

Follow the [image and database setup](../../docs/engine-install.md). The image
uses Python 3.12, the upstream checkout including `vendor/`, and
`uv sync --frozen --no-dev --no-install-project --extra kumo`. Keep the upstream
package directory, including its JSON registries and prompts, on `PYTHONPATH`
alongside Anchor. Use `ENGINE_PYTHON` for the child, not the API interpreter.

- Set `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_USER`, `POSTGRES_PASSWORD`,
  and **`POSTGRES_DATABASE`** to the private engine store. `POSTGRES_DB` alone
  is insufficient outside the migration script. Start each build with a fresh
  database. Run `/opt/migrate.sh` first: Alembic manages `public` and `pg_trgm`;
  pgvector must support `halfvec`, and the engine creates collections under
  `vdb`. The script also creates the headless subset of Prisma's `frontend`
  schema. In particular, `frontend.configurations` overrides environment flags;
  missing settings fall back to environment and registry defaults. No Prisma
  client or frontend account is needed.
- Supply `CONNECTION_STRINGS` as **one** read-only `postgresql://` source URI
  for build and ask. Percent-encode literal commas in components: upstream
  treats commas and line breaks as separators. Keep UI connections and Vault
  unset; the registry prefers saved connections over the environment.
- For NVIDIA Integrate, set `DEFAULT_MODELS_API_KEY` to an `nvapi-` key before
  import. For custom endpoints configure `REASONING`, `NON_REASONING`, `EMBED`,
  and `RERANK` with `_API_KEY`, `_ENDPOINT`, and `_MODEL` individually. A blank
  effective embedding key disables semantic indexing even for a keyless
  endpoint. Use 2048-dimensional embeddings and the same model for build,
  ask, and search. Leave the native submit tool enabled. Calling the compiler
  directly does not require enabling the semantic scheduler.

## Operations

- `build(on_stage)` starts in the parent's `ingesting` state, reports
  `compiling` and `validating`, and returns the scoped native YAML as UTF-8
  bytes without reserialization. Publication requires a nonempty source,
  matching schema-qualified table names and visit count, generated terms
  representing **every** table, valid model references, and matching catalog
  and semantic vector IDs. A visit can succeed without creating a term (for
  example, an all-FK link table); that build is rejected. Discard failed
  databases. Treat YAML as private: the native export can include samples.
- `ask(question)` and `search(query, limit)` use the **retained database of
  the selected build**. YAML alone does not contain the vectors. Ask sends a
  single connector and explicit target to the native agent. It exposes only
  fixed progress stages, final prose, SQL and decoded records; it does not
  forward thoughts, intermediate SQL, partial answers or native error events.
  Search returns ranked, deduplicated term IDs scoped to the catalog database.
  The parent must suppress upstream logs and translate exceptions to safe errors.

## Offline checks

From the Anchor root, set `AO_SOURCE` to a local Git checkout of the pinned
revision to include the source contract check. No model or database is contacted.

```sh
uv run --offline --no-project --python 3.13 python -B -m unittest discover -s tests -p test_adapter.py -v
```
