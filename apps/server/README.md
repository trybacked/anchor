# anchor-server

The [Anchor](../../README.md) REST API and build worker. A thin layer over
[`anchor-engine`](../../packages/engine/README.md): HTTP, authentication, tenancy, persistence
and the job queue. PostgreSQL is its only state.

| Command | |
| --- | --- |
| `anchor-server serve` | API plus in-process workers. |
| `anchor-server worker` | Workers only. |
| `anchor-server migrate` | Apply schema migrations and exit. |
| `anchor-server openapi` | Print the OpenAPI contract. |

Run it with the repository's [Compose stack](../../docs/self-hosting.md) or on
[Railway](../../docs/railway.md). Configuration is in
[docs/configuration.md](../../docs/configuration.md), the API in [docs/api.md](../../docs/api.md)
and the design in [docs/architecture.md](../../docs/architecture.md).

For development, from the repository root. The tests start an embedded PostgreSQL:

```sh
uv sync --all-packages --all-extras
uv run pytest tests/server -q
```

Python 3.12+. Apache-2.0.
