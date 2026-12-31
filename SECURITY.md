# Security policy

## Reporting a vulnerability

Please report suspected vulnerabilities **privately**. Use GitHub's
[private vulnerability reporting](https://github.com/trybacked/anchor/security/advisories/new)
for this repository. Do not open a public issue.

Include the revision or version, sanitized steps to reproduce, the impact you expect and, for a
running server, the `X-Request-ID` and `X-Anchor-Version` of an affected response. Never include
customer records, credentials, provider keys or database contents.

We aim to acknowledge a report within a few working days and to keep you informed until it is
resolved.

## Supported versions

Anchor is in release-candidate phase. Fixes land on `main` and in the newest release candidate.

## Scope

In scope: this repository's engine, server, SDKs, CLI, MCP server and deployment files.
Particularly relevant: bypasses of the read-only SQL gate or of source admission, disclosure of
stored credentials or of another tenant's data, secrets in logs or error messages, and
server-side request forgery through model endpoints or sources.

Out of scope: vulnerabilities in a model provider, in PostgreSQL or in Docker, and deployments
that expose the API to untrusted networks against the [guidance](docs/security.md).

How Anchor protects data is described in [docs/security.md](docs/security.md).
