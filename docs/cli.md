# Anchor CLI

**[Anchor Cloud](cloud.md) (Coming Soon).** A live `ANCHOR_API_KEY` will select the managed API automatically. The CLI ships with the Python SDK. See the [CLI quickstart](../packages/python/cli/README.md).

## Self-hosted setup

Install the [Python SDK](python.md) and activate its virtual environment. Inject
`ANCHOR_API_KEY` through a secret manager, plus `ANCHOR_BASE_URL` for a test or
custom endpoint. The CLI uses the SDK's routing and `ANCHOR_TIMEOUT` in seconds.
Never put keys, database URLs or other secrets in command arguments.

```sh
anchor doctor
anchor status
```

`doctor` calls the authenticated readiness endpoint. A successful check with
`ready: false` means access works but no ontology is published. `status` without
an ID is equivalent to `readiness`. Neither command starts a build or asks a question.

To register a database, inject `DATABASE_URL` into the process environment.
Only run the following commands when you intend to create a source and start a build:

```sh
anchor connect
anchor sources
anchor build --wait --timeout 600
anchor status BUILD_ID
```

`build` chooses a source only when there is exactly one. Otherwise use
`anchor build SOURCE_ID`. Set `ANCHOR_IDEMPOTENCY_KEY` for a specific build if needed.
`--timeout` limits the wait in seconds, not the job itself. Use `anchor cancel BUILD_ID`
to request cancellation, `anchor source SOURCE_ID` to inspect a registration and
`anchor remove-source SOURCE_ID` to delete it.

```sh
anchor search orders --limit 5
anchor get TERM_ID
anchor terms --skip 0 --limit 10
anchor relationships
anchor ontology
anchor ask "How many orders are there?"
anchor stream "How many orders are there?"
anchor export
```

`ask` and `stream` omit SQL and rows unless `--show-sql` or `--show-rows` is passed.
Streaming emits one JSON object per line. Answers can contain sensitive data.
`anchor export [PATH] [--digest DIGEST]` verifies SHA-256 before exclusively creating
`ontology.yaml` in the current directory or the specified file. Use a private directory:
POSIX creation mode is `0600`, and Windows inherits the directory ACL.
