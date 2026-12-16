# Introduction

Anchor gives agents a shared business vocabulary. Instead of teaching every agent which payments count as revenue, publish the definition alongside the tables, relationships and metrics it uses.

- **[Cloud quickstart](cloud.md)** · Preview the managed workflow. Signup and key issuance are coming soon.
- **[Self-hosted quickstart](local-quickstart.md)** · Run the open-source engine now, register the sample store and inspect readiness.

## Get API Key

Today, [load your generated workspace key](local-quickstart.md#get-api-key). All clients read `ANCHOR_API_KEY`. Keep the database URL in the setup process, not in your agent.

## Your first question

After a [build](concepts.md#builds) publishes, ask “What is net revenue for completed orders after refunds?” Check the answer against the [sample store](../examples/README.md) and inspect the SQL before relying on it. See the [SDK examples](../README.md#sdk-examples) for a new workspace.
