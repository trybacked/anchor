# Anchor implementation record

Base `87ee498d0e3ccbcaa960230b84883fbe7c8a4e36`, branch `platform/headless`.

- [x] 1. Inspect legacy, preview, and upstream HEAD `48dd4938aacaa8d8a80b87399cb5247abed94058`. Embed Python in private processes. HTTP triggers lack a completion contract. No gateway, identity headers or upstream HTTP listeners.
- [x] 2. Engine adapter: direct library calls, fresh database per attempt, native validation. Live provider pending.
- [x] 3. Compose and bootstrap. Started Docker Desktop, built the image and verified isolated startup and persistence on restart.
- [x] 4. FastAPI and bearer authentication, per-request IDs and safe errors.
- [x] 5. PostgreSQL grant validation, encrypted registration, durable jobs and worker. Native migrations and catalog exercised in Docker.
- [x] 6. Python SDK and polling, HTTP unit tests.
- [x] 7. TypeScript SDK, immutable snapshots, local install smoke.
- [x] 8. Read the native document, term and relationship views, semantic search, structured and streaming ask.
- [x] 9. Read-only MCP over stdio: real initialization, discovery and authenticated readiness. Other tools tested with synthetic responses.
- [x] 10. Headless CLI in Python SDK plus offline TypeScript diff (dashboard superseded).
- [x] 11. Local suites, installed SDK checks, provider-free Docker acceptance, native export and real reference SQL. See pending test below.
- [x] 12. README, architecture, operator and migration guides, attribution, CI. Test projects stopped without deleting volumes.

## Evidence and remaining gate

- 47 Python tests passed (plus 13 subtests), including temporary PostgreSQL
  integration. One Starlette/AnyIO deprecation warning. 13 TypeScript tests
  passed. Ruff, Biome, strict TypeScript, local package smoke and demo passed.
- `python tests/acceptance.py --startup` passed on a fresh Compose project.
  Native migrations, catalog ingestion, six tables, five foreign keys, scoped
  YAML and the separate SQL result 140.00 were verified without inference.
  The two SDKs and the installed CLI accessed the same local source.
- [ ] `python tests/acceptance.py --startup --non-billable-e2e` requires
  authorized non-billable chat, embedding and reranking endpoints, unavailable
  during this run. Do not count simulated generation, search or answer tests
  as proof of live semantic correctness. See [acceptance](docs/acceptance.md).
