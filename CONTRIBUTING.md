# Contributing to Anchor

Use Node 22.24+, pnpm 9.15.4, uv and Python 3.12. Run these checks from the repository root. Build TypeScript before Python so the loopback test can compare both clients.

```sh
cd packages/typescript
pnpm install --frozen-lockfile --ignore-scripts
pnpm lint
pnpm typecheck
pnpm test
pnpm smoke
pnpm demo
cd ../..
```

`pnpm smoke` installs a local tarball and compiles the examples. The demo compares synthetic metric definitions offline, without generating an ontology.

```sh
uv venv --python 3.12
uv pip install -r apps/api/requirements.txt ./packages/python ./packages/mcp pytest pgserver ruff
uv run --no-project ruff check apps engine tests packages/python/src packages/mcp/src
uv run --no-project python -m pytest tests -q -rs
```

Set `AO_SOURCE` to a local checkout of the [pinned NVIDIA revision](docs/architecture.md) for binding checks. Run [Docker acceptance](docs/acceptance.md) separately. Never use customer data, production credentials or paid providers in tests.

When changing API routes, regenerate the [contract](docs/api-reference.md) using `python -m apps.api.openapi` in the activated environment and check both SDKs. Include a regression test and describe any compatibility changes in [migration notes](MIGRATION.md).
