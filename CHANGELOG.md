# Changelog

## 2.0.0

Anchor is written in Rust: one library and one program, with nothing to keep running. [Migration](MIGRATION.md) says what this means for who used the Python version.

### Added

- `anchor mcp` gives an ontology to agents from a file. It replaces six tools with three: `get_overview`, `get_context` and `ask_question`.
- Domains: parts of an organization that use the same word for different things keep their own definitions.
- Rules say whether they always apply, and which newer rule replaced them.
- SQLite files as a source of the command, `anchor diff`, `anchor context` and `anchor example`.
- Windows, macOS and Linux.

### Changed

- The ontology is a file you keep, in the same format, `anchor.ontology/v1`. Ontologies with domains or the new fields of rules are not read by older versions.
- Search uses words only. No embeddings are made or needed.

### Removed

- The server, its REST API, workspaces and tenants, the Docker and Railway deployments.
- The Python and TypeScript SDKs.

## Before

The changes of the Python version are in [its changelog](https://github.com/trybacked/anchor/blob/0259a64/CHANGELOG.md).
