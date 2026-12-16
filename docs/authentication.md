# Authentication

Except for `GET /v1/health`, every v1 operation requires exactly one `Authorization: Bearer <key>` header. SDKs supply it. Prefixes select [routing defaults](configuration.md), never permissions. The engine compares the complete credential against its configured workspace secret. It ignores client identity and workspace headers.

## Self-hosted

[Capture your generated key](quickstart.md#get-api-key) without displaying it. Bootstrap stores a random 32-byte URL-safe token with the `anchor_local_` prefix and retains existing valid installations. A local key grants full workspace administration, even when an MCP process exposes only read tools. Keep it on a trusted server.

For a suspected leak, isolate the API immediately. Follow [key rotation](self-host.md#rotate-the-workspace-key), refresh all clients and verify that the old key fails. Rotation replaces the workspace credential, not the database passwords or encryption key. No Backed account or network request is involved.

## Cloud preview

The future gateway must validate live and test credentials in separate environments, resolve a workspace and enforce permissions before substituting a dedicated engine secret. External credentials must never reach the engine. No credential issuance, login or revocation service ships here. See [gateway requirements](cloud-integration.md).
