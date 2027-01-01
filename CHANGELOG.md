# Changelog

All notable changes to Anchor. Package-specific notes live next to each package.

## 1.0.0-rc.2 (unreleased)

Anchor now has its own engine. See [MIGRATION.md](MIGRATION.md) to upgrade from rc.1.

### Added

- **Bring your own model.** Connect an OpenAI or Anthropic key, or any OpenAI-compatible
  endpoint, and choose the model per workspace (`/v1/settings/models`, `anchor models`) or for
  the whole server (`ANCHOR_LLM_*`). Keys are encrypted at rest and never returned. A key can be
  checked and its models listed before anything is saved.
- **Documents.** Build from PDF, Word, PowerPoint, Excel, HTML, Markdown and text, alone or
  together with a database. Every definition taken from a document carries a verbatim quote that
  is checked against the document.
- **Knowledge for agents.** `POST /v1/context` returns what an agent needs to know for one
  question, as a text of bounded length: definitions, measures with SQL, rules in force, tables,
  joins and passages, each with its source. `GET /v1/overview` returns the whole ontology when it
  is small and a map when it is large. No model is called. Also in both SDKs, the CLI
  (`anchor context`, `anchor overview`) and the engine (`look_up`, `overview`).
- **Domains.** Companies of a group or departments that use the same word for different things
  keep their own definitions, measures and rules.
- **Rules that always hold, and rules that changed.** A rule that applies to every figure comes
  with every look-up. A rule replaced by a newer document points to the one that replaced it.
- **Evidence.** `benchmarks/` tests agents with and without Anchor on eight companies, with every
  recorded answer and the tools to grade, rebuild and repeat it.
- **Metrics and rules.** Models propose SQL for metrics; Anchor publishes it only after it
  passes a read-only gate and compiles against the source. Business rules are extracted from
  documents.
- **Deterministic mode.** Build without any model from the schema, the data and explicit
  glossary lines.
- **`anchor-engine`**: the engine as a standalone Python library and CLI.
- **Open ontology format** `anchor.ontology/v1`, documented field by field.
- Build progress, token usage and warnings on every build. `GET /v1/builds`.
- Separate worker processes with leases and crash recovery (`anchor-server worker`).
- Versioned schema migrations (`anchor-server migrate`).

### Changed

- **The MCP server has three tools**: `get_overview`, `get_context` and `ask_question`, which now
  returns the terms, the SQL and the rows together with the answer.
- Builds send models requests of bounded size, so an organization of any size can be built: 338
  documents and 74 tables took 455 requests. `max_metrics` now counts per group of related tables.
- The repository is a workspace of five packages with one test tree: `packages/engine`,
  `apps/server`, `packages/python`, `packages/typescript`, `packages/mcp`.
- One `Dockerfile` and `compose.yaml`. Stock PostgreSQL replaces the pgvector image.
- The ontology document, terms and relationships have new shapes.
- `anchor-diff` and snapshots work on the new format.

### Removed

- The embedded NVIDIA Auto Ontology engine and everything that supported it.

### Fixed

- Tables of different schemas are no longer joined because both number their rows from 1.
- Date and amount columns are no longer mistaken for phone numbers and withheld from samples.
- A document's file type is detected from its content and name, not from the client's
  platform-dependent guess.

## 1.0.0-rc.1

Headless single-workspace API over NVIDIA Auto Ontology, Python and TypeScript SDKs, CLI, MCP,
multi-tenant mode. See `git show abec054:README.md`.
