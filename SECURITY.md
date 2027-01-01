# Security policy

## Reporting a vulnerability

Please report suspected vulnerabilities **privately**. Use GitHub's
[private vulnerability reporting](https://github.com/trybacked/anchor/security/advisories/new)
for this repository. Do not open a public issue.

Include the version (`anchor --version`) or the revision, sanitized steps to reproduce and the
impact you expect. Never include customer records, credentials, provider keys or database contents.

We aim to acknowledge a report within a few working days and to keep you informed until it is
resolved.

## Supported versions

Fixes land on `main`. The Python version (up to `0259a64`) is no longer maintained.

## Scope

In scope: the engine and the `anchor` command, including its MCP server. Particularly relevant:
bypasses of the read-only SQL gate, secrets in output or error messages, data values sent to a
provider with `--no-samples`, and files that make the document readers crash or use up memory.

Out of scope: vulnerabilities in a model provider or in PostgreSQL, and an MCP client that is
given access to data its user should not see.

How Anchor protects data is described in [docs/security.md](docs/security.md).
