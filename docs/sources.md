# Sources

A source is the database an ontology describes. The server connects to **PostgreSQL** through a
dedicated read-only role that you provision. (The [engine library](engine.md) also reads SQLite,
for local use.)

Anchor never needs write access, and refuses a role that has it.

## Register a source

```sh
export DATABASE_URL='postgresql://anchor_reader:<encoded-password>@db.internal:5432/reporting'
anchor connect
unset DATABASE_URL
```

The URL is a secret. It is read from the environment, sent once over the API, encrypted at rest
and never returned, logged or placed in a job payload. Agents never see it.

`postgres://` is also accepted; the default port is 5432. Use simple ASCII identifiers for the
login and the database. Percent-encode every password byte outside `A-Z a-z 0-9 - . _ ~`. Query
options, fragments, socket paths, multiple hosts and embedded connection strings are refused. For
verified TLS, set `PGSSLMODE=verify-full` and a trusted `PGSSLROOTCERT` on the server. Use
password authentication (SCRAM), never a `trust` rule.

A workspace has one source. Deleting it deletes its builds and publications; the source database
itself is never touched.

## The allowlist

`ANCHOR_ALLOWED_SOURCES` is a comma-separated list of the `host:port` pairs a source may point
at, for example `db.internal:5432`. An empty list denies every registration.

Matching is exact after lowercasing the host: no wildcards, no suffix matching, no implicit
localhost, no trust through a DNS alias. Use brackets for IPv6.

Allow only endpoints you administer, **including their DNS and every address they resolve to**.
Listing a name trusts whatever private or loopback address it resolves to. After the allowlist
check the name is resolved once and the address is pinned for the connection. If the address
later changes, operations fail with `source_moved` until you register the source again.

Never allow Anchor's own metadata database.

## What the reader role must look like

Use a dedicated reporting database, ideally a read replica, with a login that:

- can connect only to the target database, not `postgres` or the templates. PostgreSQL grants
  `CONNECT` and `TEMPORARY` to `PUBLIC` by default: review those grants on every database
  before provisioning, and do not revoke shared access blindly on a production cluster;
- has `default_transaction_read_only = on`, and no elevated attributes, role memberships,
  rights to create databases, schemas or temporary tables;
- has `USAGE` on the reporting schema and `SELECT` on the relations Anchor may see.

Registration probes the **effective** privileges, including those inherited from `PUBLIC`,
column grants, sequence writes, relation ownership and executable security-definer routines, and
refuses the source with `invalid_source` if the role can do more than read.

```sql
CREATE ROLE anchor_reader LOGIN PASSWORD '...'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
ALTER ROLE anchor_reader SET default_transaction_read_only = on;
GRANT CONNECT ON DATABASE reporting TO anchor_reader;
GRANT USAGE ON SCHEMA public TO anchor_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO anchor_reader;
```

[`examples/store/init.sql`](../examples/store/init.sql) is a complete working setup.

## What Anchor reads

- **The catalog**: tables and views the role can select from, columns, types, primary and
  foreign keys, and row estimates from PostgreSQL's statistics.
- **A bounded sample** of each table (2,000 rows by default) to estimate null rates and distinct
  counts, to keep up to five example values per column, and to confirm proposed joins.
  `ANCHOR_SAMPLE_VALUES=false` keeps every data value out of the ontology and out of prompts.
- **Query results** when answering a question: at most 200 rows are returned to the caller.

Columns that look like personal data, by name (`email`, `phone`, `iban`, `password`…) or by
content (email addresses, phone numbers, IBANs, payment cards), are marked `sensitive` and never
contribute example values.

## Defense in depth

The admission check is a point-in-time test, so it is not the only protection:

1. The check runs again **before every use** of the source, including after a redeploy.
2. Every session is opened with `default_transaction_read_only=on` and a statement timeout.
3. SQL written by a model must pass a parser-based gate first: exactly one `SELECT`, only tables
   in the catalog, no data-modifying CTEs, no locking clauses, no functions that read files,
   sleep, change settings or reach other servers.

Keep grants narrow anyway. Audit extensions and functions on the source, and revalidate after
changing roles, grants or the network.
