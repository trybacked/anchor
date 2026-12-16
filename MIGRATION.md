# Moving to headless Anchor

## Existing headless installations

Keep the same Compose project, volumes and `ANCHOR_API_KEY`. Set
`ANCHOR_BASE_URL` to your existing origin explicitly. Local bootstrap keys
remain valid. No cloud enrollment, database migration or key rotation is
required for client routing. Custom legacy keys using reserved live/test
prefixes outside the historical bootstrap format should be rotated to
`anchor_local_` before upgrading. Non-loopback origins require HTTPS.

Install the [TypeScript RC](docs/typescript.md) from a local tarball.
`baseURL` is canonical; `baseUrl` and the named `Anchor` export still work.
Use `AnchorError.code` and `.status` instead of matching raw messages.
In a fresh Python environment install `./packages/python ./packages/mcp`
instead of `anchor-sdk`; `trybacked-anchor` 1.0.0rc1 keeps `from anchor import Anchor`.

## Legacy Backed and native preview installations

This is a breaking replacement for `87ee498d0e3ccbcaa960230b84883fbe7c8a4e36`
and the experimental `rewrite/native` client. It is not a database upgrade.
Keep existing installations, data and credentials separate.

- The old four apps, 23 internal packages, tenant gateway, document pipeline,
  DuckDB runtime, Backed REST endpoints, local registry and release workflows
  are not part of this distribution. There is no automatic conversion of
  legacy `model.yaml`, action contracts, publications or `.backed` workspaces.
- Use local SDK builds, not existing registry packages. The TypeScript import
  is `@trybacked/anchor`, private version 1.0.0-rc.1. Replace `createBackedClient`
  with the default `Anchor` constructor and port calls to the [v1 API](docs/api-reference.md).
  Replace `AnchorApiError` with `AnchorError` and `backed anchor` with the
  [standalone CLI](docs/cli.md). This is a major API change from npm 0.6.0.
- Replace preview `ANCHOR_URL` with `ANCHOR_BASE_URL`. Never reuse an old
  upstream token as `ANCHOR_API_KEY`. Bootstrap creates a new workspace key.
  There is no `ANCHOR_EXPORT_KEY`. All key holders administer this workspace.
- Register a dedicated read-only source and rebuild in an isolated Compose
  project. Review definitions and validate answers against reference SQL before
  changing clients. Keep authorized old exports offline; `anchor-diff` can
  compare compatible single-database native documents. No restore or import
  into the running engine is supported.

To return, stop this project and resume the prior checkout with its original
volumes. To upgrade this release, back up the complete matching volume set
as described in [self-hosting](docs/self-host.md), test the new revision in
isolation, run `docker compose up -d --build --wait` and submit a fresh build.
Do not query a prior engine database with incompatible code or embedding models.
Restore the previous revision and matching backup together if verification fails.
