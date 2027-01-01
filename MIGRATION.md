# Upgrading

## From 1.0.0-rc.1 to 1.0.0-rc.2

rc.2 replaces the embedded NVIDIA Auto Ontology engine with Anchor's own engine, adds documents
and lets you connect your own OpenAI or Anthropic key and choose the model. The REST API keeps
its `/v1` routes and grows new ones. Existing data is kept; **published ontologies must be
rebuilt**.

The last revision with the previous engine is `abec054` on `main`.

### What you must do

1. **Back up** the complete volume set ([how](docs/self-hosting.md#persistence-and-recovery)).
2. **Update model configuration.** The old variables are ignored.

   | rc.1 | rc.2 |
   | --- | --- |
   | `ANCHOR_MODELS_ENABLED=true` | Set `ANCHOR_LLM_MODEL`. A model is enabled when one is named. |
   | `DEFAULT_MODELS_API_KEY`, `_ENDPOINT`, `_MODEL` | `ANCHOR_LLM_API_KEY` (or `OPENAI_API_KEY` / `ANTHROPIC_API_KEY`), `ANCHOR_LLM_BASE_URL`, `ANCHOR_LLM_MODEL` |
   | `REASONING_*`, `NON_REASONING_*` | One chat model: `ANCHOR_LLM_*`. |
   | `EMBED_*` | `ANCHOR_EMBEDDING_MODEL`, `ANCHOR_EMBEDDING_API_KEY`, `ANCHOR_EMBEDDING_BASE_URL`. Optional. |
   | `RERANK_*` | Removed. Search fuses keyword and vector rankings; there is no reranker. |
   | NVIDIA Integrate (`nvapi-` keys) | Use `ANCHOR_LLM_PROVIDER=openai-compatible` with the endpoint's base URL. |

   Or leave the server without a model and let the workspace store its own:
   `anchor models set --model <model id>`. See [models](docs/models.md).
3. **Start the new stack**: `docker compose up -d --build --wait`. The Compose file is now
   `compose.yaml`; `docker-compose.yml`, `Dockerfile.gateway` and the custom pgvector image are
   gone. Railway builds from `Dockerfile` (update *Dockerfile path* if you set it by hand).
   Schema migrations apply on startup and adopt an rc.1 database in place.
4. **Rebuild**: `anchor build --wait`. Until then `export` still returns the old document, and
   every other ontology route answers `409 rebuild_required`.
5. **Update clients** to `trybacked-anchor` `1.0.0rc2`, `@trybacked/anchor` `1.0.0-rc.2` and
   `anchor-mcp` `0.4.0`.

### What changed

**Stays the same**

- The workspace key, the encryption key, registered sources and the secret volumes.
- `/v1` routes for sources, builds, readiness, terms, relationships, search, ask and export,
  including pagination, idempotency keys, the error envelope and SSE framing.
- SDK constructors, credential routing rules, timeouts and error classes.
- Multi-tenant mode, the admin API and row-level security.

**Different**

- **The ontology document.** `GET /v1/ontology` and exports are now
  [`anchor.ontology/v1`](docs/ontology-format.md): `catalog`, `terms`, `relationships`,
  `metrics`, `rules`. The NVIDIA `data_layer` / `semantic_layer` shape is gone. Code that walked
  the old JSON must be updated.
- **Terms** have `kind`, `tables`, `attributes`, `synonyms`, `evidence` and `origin` instead of
  `represents`, `columns_attributes` and `generation_status`.
- **Relationships** have `from_term`, `to_term` and `cardinality` instead of `kind: joins` with
  column pairs.
- **Answers** add `columns`, the order of the columns. `rows` are objects, one key per column.
- **Builds** add `mode`, `document_ids`, `progress`, `usage` and `warnings`. `source_id` is
  optional: a build can use documents alone.
- **`anchor-diff`** compares `anchor.ontology/v1` documents and no longer reads NVIDIA exports.
  Snapshots are labelled by a scope you choose instead of a database id, and store
  `ontology.yaml` instead of `model.yaml`. Old snapshots are not readable.
- **Model errors** have their own codes (`model_authentication`, `model_rate_limited`,
  `model_invalid_output`…) instead of a generic engine failure.
- **Default limits**: `ANCHOR_MAX_QUERIES` is 4 (was 2).
- **MCP**: three tools instead of the previous ones: `get_overview`, `get_context` and
  `ask_question`, which now returns the terms, the SQL and the rows with the answer. Clients
  discover them by themselves; only prompts that name the old tools need a change.

**New**

- Documents: `POST /v1/documents`, `anchor upload`, PDF, Word, PowerPoint, Excel, HTML, Markdown.
- Model settings per workspace: `/v1/settings/models`, `anchor models`.
- Metrics and rules: `/v1/ontology/metrics`, `/v1/ontology/rules`.
- Knowledge for agents that write their own SQL: `/v1/context`, `/v1/overview`.
- Parts of an organization with a vocabulary of their own: `domains` in the ontology.
- `GET /v1/builds` and `anchor builds`.
- Deterministic builds without any model: `mode: deterministic`.
- The engine as a standalone library and CLI: `anchor-engine`.
- Separate worker processes: `anchor-server worker`, `ANCHOR_WORKERS`.

**Removed**

- The NVIDIA engine, its Docker image, `ENGINE_PYTHON`, `/opt/migrate.sh` and `AO_SOURCE`.
- The pgvector requirement. Stock PostgreSQL is enough.
- Per-build databases.

### Clean up after upgrading

rc.1 created a PostgreSQL database per build, named `anchor_build_<id>`, on the metadata
server. rc.2 never reads them. Once you are satisfied with the upgrade, drop them:

```sql
SELECT format('DROP DATABASE %I;', datname) FROM pg_database WHERE datname LIKE 'anchor_build_%';
```

Review the generated statements before running them. Workspace model settings stored by rc.1
through the admin API cannot be read by rc.2 (`409 models_outdated`): set them again.

### Rolling back

Stop the stack, check out `abec054` and restore the backup taken in step 1. Do not point rc.1
code at a database that rc.2 has migrated.

## Earlier versions

Moving from the legacy Backed platform or the `rewrite/native` preview to rc.1 is described in
the rc.1 revision of this file (`git show abec054:MIGRATION.md`).
