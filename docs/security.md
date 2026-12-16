# Security and data handling

Run one trusted workspace per installation. The API key authorizes all operations, including destructive ones. Keep the listener private and use authenticated TLS beyond loopback. Do not expose the engine directly to untrusted callers. Only the [private gateway](cloud-integration.md) can add per-user policy in a managed deployment.

- Inject credentials into trusted server processes. Never store them in source control, browser bundles, shell arguments, model prompts, traces or issue reports. Use [key rotation](authentication.md) after exposure. Treat Docker administrators as privileged.
- Apply the [PostgreSQL reader contract](sources.md) and restrict egress to approved destinations. Treat generated SQL, answers and database contents as untrusted. Do not use generated statements with a privileged role. Limit what the reporting database can reveal even through legitimate queries.
- Protect metadata, backups, exports and snapshots as customer data. Source URLs are encrypted at rest; this does not encrypt every ontology field. Encrypt disks and backups separately. Keep the Fernet key and matching data recoverable.
- Inference is opt-in. The configured providers can receive schema, samples and questions. Review retention, regions and costs before enabling them. There is no mandatory telemetry. If enabled, [operational events](cloud-integration.md#observability) stay on stdout. Disable request-body logging on proxies and monitoring agents.
- Use trusted MCP clients only. Read-only tools can disclose business information. Do not give an agent the workspace key as prompt text or grant direct access to the underlying database.

Report suspected issues privately to the maintainers. Include the revision, sanitized reproduction steps and correlation ID, never customer records or credentials.
