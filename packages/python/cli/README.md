# Anchor CLI

Manage builds and query a published ontology from your terminal. The `anchor` executable ships with the [Python SDK](../README.md), not a separate package.

**Anchor Cloud (Coming Soon).** At launch the CLI will use your live `ANCHOR_API_KEY` without a URL override.

## Self-hosted today

Install the local Python distribution and activate its environment. Securely load the [generated key and local URL](../../../docs/local-quickstart.md#get-api-key). Never pass secrets as arguments.

```sh
anchor doctor
anchor sources
anchor status
```

Once `ready` is true, use `anchor terms`, `anchor search "customer"` or `anchor ask "Which customers generate the most revenue?"`. Search and questions require configured models and may incur costs.

See the [command reference](../../../docs/cli.md) for setup, polling, cancellation, streaming and export.
