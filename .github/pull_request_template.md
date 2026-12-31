## What changes

<!-- What this does and why. Link the issue if there is one. -->

## How it was checked

<!-- Tests added or updated, and anything verified by hand. -->

## Checklist

- [ ] A test covers the behavior change
- [ ] `uv run ruff check . && uv run mypy && uv run pytest -q` pass
- [ ] `docs/openapi.json` regenerated if routes or wire models changed (`make openapi`), and both SDKs updated
- [ ] Docs, `CHANGELOG.md` and `MIGRATION.md` updated where users are affected
- [ ] No credentials, customer data or provider output in code, tests, logs or error messages
