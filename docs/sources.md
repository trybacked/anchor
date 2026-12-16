# PostgreSQL sources

Set `ANCHOR_ALLOWED_SOURCES` on the API to a comma-separated list of trusted
`host:port` pairs, for example `demo:5432`. An empty list denies all sources.
Matching is exact after lowercasing the host. No wildcards, suffix matching,
implicit localhost, or trust based on a DNS alias. Use brackets for IPv6.

Only allow endpoints you administer, **including their DNS and all addresses
they resolve to**. Listing an endpoint explicitly trusts private or loopback
addresses for that name and port. Do not list a name under tenant control.
Validation resolves the name after the allowlist check and pins the first
address as libpq `hostaddr` for both the probe and the NVIDIA connector.
The API and worker must be able to reach the same address. Re-register after
an address change; remove stored connections when withdrawing trust. Restrict
egress on both services and never allow the Anchor metadata database.

Supply a secret URL in this form:

    postgresql://anchor_reader:<encoded-password>@demo:5432/anchor_demo

`postgres://` is also accepted; the default port is 5432. Use simple ASCII
identifiers for the login and database. Percent-encode all password bytes
outside `A-Z a-z 0-9 - . _ ~` using UTF-8. No query options, fragments,
socket paths, multiple hosts or embedded connection strings. For verified
TLS, configure `PGSSLMODE=verify-full` and a trusted `PGSSLROOTCERT` on both
processes. Keep libpq service, host override and options settings unset.
Use password authentication (SCRAM), never a `trust` rule.

`validate` returns `database`, `host`, `port`, and **secret** `engine_url`.
Encrypt the latter for storage and decrypt only for the connector. Never
return the full dictionary or put either URL in logs, traces or job payloads.
Only `SourceError` messages are intended for clients.

## Database contract

Use a dedicated reporting cluster with a separate owner and a login that:

- Can connect only to the target database (not `postgres` or templates).
  PostgreSQL grants `CONNECT` and `TEMPORARY` to `PUBLIC` by default. Review
  these grants on every database, including `template1`, before provisioning.
  Do not revoke shared access blindly on a production cluster.
- Has `default_transaction_read_only = on`, no elevated role attributes,
  role memberships, database or schema creation rights, or temporary tables.
- Has `USAGE` on the reporting schema and `SELECT` on approved relations.
  The probe checks effective privileges, including `PUBLIC`, column grants,
  sequence writes, relation ownership and executable security-definer routines.
  The built-in `pg_settings` view changes session settings and is excluded.

The check is a point-in-time admission test. Default read-only mode can be
changed by the login; keep grants narrow, audit extensions and functions,
and enforce read-only execution separately. Prefer a read replica. Revalidate
after changing roles, grants, databases or network configuration.

See [the disposable demo](../examples/README.md) for a working setup.
