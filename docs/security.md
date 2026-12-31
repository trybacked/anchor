# Security and data handling

Anchor connects to your database, reads your documents and talks to a model provider with your
key. This page says what it protects, how, and what remains your responsibility.

## Trust model

A workspace key authorizes **every** operation in its workspace, including destructive ones.
There are no per-user permissions inside a workspace: add them in a gateway in front of Anchor
(see the [private gateway contract](cloud-integration.md)). Keep the listener private and use
authenticated TLS beyond loopback. Docker administrators and host root can read mounted secrets.

## Credentials

| Secret | Where it lives | Returned by the API |
| --- | --- | --- |
| Workspace key | A file or variable on the server, compared in constant time. Tenant keys are stored only as SHA-256 hashes | Once, when a tenant is created or its key rotated |
| Source database URL | Encrypted at rest (Fernet) with the workspace's data key | Never |
| Provider keys (OpenAI, Anthropic…) | Encrypted at rest with the workspace's data key | Never: reads show `api_key_set` |
| Uploaded documents | Encrypted at rest with the workspace's data key | Metadata only |

- The CLI takes no secret as an argument. Secrets are read from the environment.
- Validation errors never echo the request body, because it can carry secrets.
- SDK and server error messages are fixed strings. Provider, driver and database diagnostics
  never reach a response; with `ANCHOR_DEBUG_ERRORS` they go to stderr for development.
- Encryption at rest covers credentials and documents, **not** every ontology field: published
  ontologies contain your schema, definitions and possibly example values. Encrypt disks and
  backups, and keep the Fernet key and its matching data recoverable together.

## The source database

Anchor needs a read-only role and enforces it in four independent layers: an
[admission check](sources.md#what-the-reader-role-must-look-like) of effective privileges that is
repeated before every use, an exact-match endpoint allowlist with a pinned address, read-only
sessions with a statement timeout, and a parser-based gate on any SQL a model writes. Limit what
the reporting database can reveal even through legitimate queries: a read-only role can still
read everything it was granted.

## Models

- Nothing leaves your infrastructure unless a model is configured.
  [What is sent](models.md#what-is-sent-to-the-provider) is documented, and
  `ANCHOR_SAMPLE_VALUES=false` removes data values from it. Columns that look personal are never
  sampled.
- Review your provider's retention, region and cost terms before enabling a model.
- **Model output is untrusted.** Definitions must be grounded in a verbatim quote. SQL must pass
  the read-only gate and compile. Answers are composed from results, but a model can still be
  wrong: show the SQL and the evidence to people who must rely on a number.
- **Documents and data are untrusted input to the model.** Text in a document or a database
  value can try to steer a model. Anchor's prompts mark such content as data, and the model has
  no tools: it can only return definitions and SQL, both of which are checked. A manipulated
  model could still produce a misleading definition, so upload documents you trust and review
  changes with the [diff tool](typescript.md#compare-two-exports).
- **Custom endpoints.** A workspace-supplied `base_url` makes the server connect to an address
  the caller chose. This is allowed for one trusted workspace and denied by default in
  multi-tenant mode (`ANCHOR_MODEL_ENDPOINTS`). The server does not follow redirects to
  providers and never forwards a key to a different endpoint than the one it was stored for.

## Multi-tenancy

Tenants are isolated by `tenant_id` filters in every store operation **and** by PostgreSQL
row-level security when `ANCHOR_APP_ROLE` is set, with a separate encryption key per tenant.
See [multi-tenancy](multi-tenancy.md).

## Agents

Use trusted MCP clients only. Read-only tools still disclose business information. Never give an
agent the workspace key as prompt text, and never give it direct access to the underlying
database: that is what the ontology and `ask` are for.

## Telemetry

None. With `ANCHOR_USAGE_LOGS` the server writes operational events to its own stdout; they never
contain bodies, prompts, SQL or rows. Disable request-body logging on proxies and monitoring
agents in front of Anchor.

## Reporting a vulnerability

See [SECURITY.md](../SECURITY.md). Report privately, with the revision, sanitized reproduction
steps and the `X-Request-ID`. Never include customer records or credentials.
