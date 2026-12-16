# From source to answer

## Sources

A source is a registered, read-only database connection. Today, one workspace supports one PostgreSQL source. Registration checks [reader permissions](sources.md); it does not build an ontology.

## Ontologies

An ontology connects business language to the database schema. Its data layer describes tables and keys. Its semantic layer describes what those records represent. Agents can inspect the same published version without receiving database credentials.

## Terms

A term names a concept such as *customer* and links its definition to relevant tables and columns. Use `search` to find candidates, then `get` with a term ID to inspect its mappings and metrics.

## Relationships

Relationships explain how concepts connect. In the [sample store](../examples/README.md), one payment can have several refunds. Inspect the relationship before joining records: summing payment amounts once per refund would overstate revenue.

## Metrics

Metrics describe calculations associated with a term. For example, net revenue might exclude pending orders and subtract refunds. Check generated definitions against [reference SQL](../examples/reference.sql); a generated metric is not a certified business rule.

## Builds

A build discovers the schema, generates definitions and validates the result. Only `ready` publishes a new version. A failed or cancelled rebuild leaves the previous publication available. A client timeout stops polling, not the build. Check the job ID before retrying.

After publication, reuse the ontology for questions. Rebuild when schema or model settings change. See the [build contract](architecture.md#build-contract) for job states and recovery.
