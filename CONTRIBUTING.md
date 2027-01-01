# Contributing to Anchor

Thank you for helping. This guide gets you from a clone to a passing test suite, and explains
the conventions the code follows.

## Setup

You need [uv](https://docs.astral.sh/uv/) and, for the TypeScript SDK, Node 22.24+ with pnpm
9.15.4. uv installs Python 3.12 for you. The first command creates `.venv` with every package in
editable mode; the second runs the Python suites.

```sh
uv sync --all-packages --all-extras
uv run pytest -q
```

```sh
cd packages/typescript
pnpm install --frozen-lockfile
pnpm lint && pnpm typecheck && pnpm test && pnpm smoke
```

Build the TypeScript SDK (`pnpm build`) before running the Python suite if you want the
cross-language wire test to run; it is skipped otherwise. `make help` lists shortcuts.

The server tests start an embedded PostgreSQL through `pgserver`; no database setup is needed.
`pgserver` ships wheels for CPython 3.12 on macOS, Windows and x86-64 Linux, which is why
`.python-version` pins 3.12. On other platforms those tests are skipped and CI runs them.
No test contacts a model provider. Never use customer data, production credentials or paid
providers in tests.

## Before you open a pull request

```sh
uv run ruff format . && uv run ruff check .
uv run mypy
uv run pytest -q
uv run anchor-server openapi --check docs/openapi.json
```

CI runs the same commands, and `make bench`.

- **A test for every behavior change.** Tests live in `tests/<package>/` and read like
  specifications: name what must hold.
- **The API contract.** When routes or wire models change, regenerate it with
  `make openapi`, update both SDKs and `tests/sdk/test_gateway.py`, which asserts that Python and
  TypeScript put identical requests on the wire.
- **The prompts of the build.** `benchmarks/` stores the replies of a model to every request of
  five builds. A change to a prompt, to the order of the material or to the documents changes the
  requests, and `anchor-bench rebuild` then reports requests without a reply. That is expected
  after a deliberate change: say in the pull request that the published numbers describe the
  previous version until somebody repeats the runs.
- **Documentation samples run.** Blocks fenced as `python` in `README.md`, `docs/python.md`,
  `docs/cloud.md` and `packages/python/README.md` are executed against a loopback fixture: keep
  exactly one per page. Blocks fenced as `ts` in the README, `docs/typescript.md`, `docs/cloud.md`
  and the package README are compiled in strict mode by `pnpm smoke`: keep them complete programs.
  Use `py` for fragments.
- **Shell samples can be pasted.** No comments inside `sh` blocks: zsh, the default shell on
  macOS, does not treat `#` as a comment at the prompt and refuses lines such as
  `anchor connect  # register (once)`. Put the explanation in the text.
- **Compatibility.** Describe anything an operator or an SDK user must do in
  [MIGRATION.md](MIGRATION.md) and add a line to the [changelog](CHANGELOG.md).

## Where things go

Read [docs/architecture.md](docs/architecture.md) first. The short version:

- Ontology logic, prompts, parsing, providers and SQL safety belong in `packages/engine`. The
  engine must not import a web framework or know about tenants.
- HTTP, authentication, persistence and job handling belong in `apps/server`. Routes stay thin.
- The SDKs depend on the wire contract only, never on the engine.

## Conventions

- **Errors are safe by construction.** A message that can reach a user is a fixed string
  written in the code. Provider output, SQL, row values, connection strings and keys never go
  into an exception message, a log line or a test snapshot. Put diagnostics in `.detail`.
- **Secrets never appear in arguments.** Read them from the environment or a file.
- **Model output is untrusted.** Validate it against a schema, ground it or verify it before it
  is stored. Prompts live in `pipeline/prompts.py`; changing one needs a test showing why.
- **Deterministic output.** Sort before serializing. The same inputs must give the same bytes.
- **Comments say why, not what.** Docstrings describe the contract. Keep both short.
- **Dependencies are a cost.** The engine has four. Adding one needs a reason in the pull
  request.
- Python is formatted and linted by ruff and type-checked by mypy in strict mode. TypeScript is
  checked by Biome and `tsc --strict`.

## Conduct

Be respectful, assume good intent and keep discussion about the work. Maintainers may edit or
remove contributions and comments that do not.

## Security

Do not open a public issue for a vulnerability. See [SECURITY.md](SECURITY.md).
