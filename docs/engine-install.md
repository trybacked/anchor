# Anchor's headless NVIDIA engine

Build from the Anchor repository root with Docker BuildKit:

```sh
docker build -f engine/nvidia/Dockerfile -t anchor:48dd493 .
```

The builder fetches [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology/tree/48dd4938aacaa8d8a80b87399cb5247abed94058), checks the full commit ID and uses upstream's CPython 3.12.16, uv 0.13.7, frozen `uv.lock` and vendored Kumo wheels. It needs access to the image registries, Debian packages, GitHub and Python package downloads. No local engine checkout, model key, database or GPU is needed to build. Never pass secrets as build arguments.

The nonroot runtime starts only `python -m apps.api.main` in `/app`. `python` uses `/app/.venv` (Anchor API requirements); `ENGINE_PYTHON=/opt/venv/bin/python` selects the isolated engine interpreter for private jobs. Keep `PYTHONPATH=/app:/opt/auto-ontology`. Notices are in `/licenses`. No Auto Ontology HTTP server, UI, ingestion daemon or gateway is required.

## Initialize every engine database

Create a **blank, dedicated database** on a ready PostgreSQL server with pgvector available (for local Compose, build `engine/postgres` or use any pgvector-enabled PostgreSQL 17 image). Do not point migrations at a customer data source. Supply these runtime variables in a private env file outside the build context:

- `POSTGRES_HOST` and `POSTGRES_PORT`: reachable from the container, e.g. `postgres` and `5432` on a shared Docker network.
- `POSTGRES_USER` and `POSTGRES_PASSWORD`: a dedicated role with permission to create schemas and tables. Have an administrator enable `vector` and `pg_trgm` in `public` first if the role cannot create extensions. Upstream Alembic also attempts to set the role's default search path to `public`.
- `POSTGRES_DB`: the target database name. Use a simple identifier such as `anchor_engine_01`. `/opt/migrate.sh` exports `POSTGRES_DATABASE` from it, overriding stale values. **Each subsequent engine process must also receive `POSTGRES_DATABASE` set to the same target**; the migration process cannot export into its parent or siblings.

Run once per newly provisioned database, including those created after initial startup. For example, with an existing network named `anchor`:

```sh
docker run --rm --network anchor --env-file /secure/engine-db.env anchor:48dd493 /opt/migrate.sh
```

Wait for exit code zero before dispatching jobs. Run migrations serially per database. Alembic upgrades `public`; the script enables `vector`, prepares `vdb` for lazy collection creation and creates just the Prisma-compatible `frontend` relations used for settings (`configurations`, `prompts`, `acronyms`) and audit joins (`user`). No accounts are seeded. Rerunning the same revision preserves rows. This is not a migration path for existing upstream UI installations. When changing the pin, compare the headless DDL with `frontend/prisma/schema.prisma`.

## Configure inference at runtime

Migrations need no model credentials. For NVIDIA Build / Integrate, inject `DEFAULT_MODELS_API_KEY` with an `nvapi-` key before starting engine processes. Leave shared model and URL unset to use the revision's distinct defaults for chat, embeddings and reranking. An `sk-` key selects NVIDIA Inference API defaults, **not** the public OpenAI endpoint.

The engine reads these role prefixes, each with `_API_KEY`, `_ENDPOINT` and `_MODEL` suffixes:

- `REASONING` and `NON_REASONING`: chat API base URLs and model IDs. The pinned chat client uses `ChatOpenAI` for `openai/`, `azure/` and `aws/` model prefixes, `ChatNVIDIA` otherwise.
- `EMBED`: embedding API base URL and embedding model.
- `RERANK`: full reranking request URL and reranker model.

Each field falls back independently to `DEFAULT_MODELS_API_KEY`, `DEFAULT_MODELS_ENDPOINT` or `DEFAULT_MODELS_MODEL`, then legacy `NVIDIA_API_KEY`, `BASE_URL` or `MODEL_NAME`, then provider defaults where available. There is no built-in API key. For other providers set explicit role endpoints and compatible model IDs, including `EMBED` and `RERANK`; a shared chat model or URL generally cannot serve all roles. Only optional Kumo relational inference needs `KUMO_RFM_API_URL` and, if required by that endpoint, `KUMO_RFM_API_KEY`.
