# Anchor Cloud launch checklist

Keep preview labels until the release owner records evidence for each gate. Use approved staging credentials and synthetic data first. Never store credentials or customer payloads in release evidence.

## Service and identity

- [ ] Verify TLS, health and authenticated readiness at `https://api.backed.app/v1`. Compare responses to the [v1 contract](openapi.json).
- [ ] Complete signup from a signed-out session at `https://app.backed.app`. Confirm workspace creation and the actual key-management URL.
- [ ] Generate, use, rotate and revoke a live key. Verify revoked, test and cross-workspace requests are denied. Reserve historical key shapes as described in the [gateway contract](cloud-integration.md).

## Distribution

- [ ] Verify npm ownership, publication approval and a compatible stable `latest` release. Test `npm install @trybacked/anchor` in a clean project, not against historical 0.6.0.
- [ ] Verify PyPI ownership and a compatible stable release. Test `pip install trybacked-anchor` in a clean environment. Check `from anchor import Anchor` and `anchor doctor`.
- [ ] Run both installed SDKs with only `ANCHOR_API_KEY`. Verify authentication, CLI and MCP, then repeat against a self-hosted workspace with its own key and URL. Ensure no fallback or redirects.

## End-to-end verification

- [ ] Connect a dedicated read-only source and verify credential redaction.
- [ ] Upload a document, generate an ontology with a configured model, poll to `ready`, inspect terms, relationships, metrics and evidence, and verify the export digest.
- [ ] Verify semantic search against expected concepts using real models.
- [ ] Check natural language answers, generated SQL and streaming completion against [known results](acceptance.md). Exercise cancellation, quotas and provider errors.

## Documentation cutover

- [ ] Verify `https://docs.backed.app`, every navigation target and SDK example in clean projects. Check GitHub light and dark themes.
- [ ] Replace the preview install paragraph with the two verified commands. Activate **Get API Key** on the verified dashboard route.
- [ ] Remove Coming Soon and preview labels from the root, documentation index, Cloud page and package guides only for released features. Retain the self-hosted quickstart and migration notes.
