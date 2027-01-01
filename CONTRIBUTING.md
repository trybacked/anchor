# Contributing

```bash
cargo fmt --all
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace
```

These are the checks of CI, on Linux, Windows and macOS. [Architecture](docs/architecture.md) says where things are.

- Add a test for a change of behavior. No test uses the network or a real key.
- Use the made-up store in `examples/`. Never put data, names or keys of a real organization in code, tests or issues.
- A change to the prompts can change every ontology. Say in the pull request how you tried it, and with which model.

To run the test that needs PostgreSQL, on a server kept for tests:

```bash
psql -v reader_password=reader -f examples/store/init.sql
ANCHOR_TEST_POSTGRES=postgresql://anchor_reader:reader@127.0.0.1/anchor_demo cargo test -p anchor-engine postgres
```

Report vulnerabilities [privately](SECURITY.md).
