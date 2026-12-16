# @trybacked/anchor

Build a shared business vocabulary and ask questions from server-side TypeScript.

**Anchor Cloud (Coming Soon).** Once available, supply only a live `ANCHOR_API_KEY`.
`new Anchor()` selects the hosted API. No endpoint configuration is needed.

## Install the local release candidate

Private `1.0.0-rc.1` for Node.js 22+ (ESM), pnpm 9.15.4. The npm release
`0.6.0` uses the incompatible `createBackedClient` API. This candidate is not published.

Run `pnpm install --frozen-lockfile` and `pnpm pack` here, then install
`pnpm add /path/to/trybacked-anchor-1.0.0-rc.1.tgz` in an ESM application.
Use TypeScript with `module: "NodeNext"` and `@types/node@22`.

## Query a published ontology

Today, set `ANCHOR_API_KEY` to your self-hosted key and `ANCHOR_BASE_URL` to
your trusted instance, for example `http://localhost:8000`. Never expose keys
to the browser. The same code will work with Cloud.

```ts
import Anchor, { AnchorError } from "@trybacked/anchor";

const anchor = new Anchor();
try {
  const { ready } = await anchor.readiness();
  if (ready) {
    const signal = AbortSignal.timeout(30_000);
    for await (const event of anchor.stream("What is our net revenue?", { signal })) {
      if (event.type === "result") console.log(event.answer);
    }
  }
} catch (error) {
  if (!(error instanceof AnchorError)) throw error;
  console.error(error.status, error.code, error.requestId);
}
```

## Configuration

`apiKey` and `baseURL` override `ANCHOR_API_KEY` and `ANCHOR_BASE_URL`.
The `baseUrl` alias is supported; conflicting settings throw. Use only trusted
origins, optionally ending in `/v1`. Redirects are disabled.

- `anchor_live_` requires HTTPS and defaults to `https://api.backed.app`.
- `anchor_test_` requires an explicit non-production endpoint.
- `anchor_local_` and legacy tokens default to `http://localhost:8000`
  and cannot target `backed.app` or its subdomains. Old `anchor_` tokens
  with 43 URL-safe characters remain legacy even if they match a new prefix.

HTTP is restricted to `localhost`, `127.0.0.1` and `[::1]`. The client never
retries. `timeoutMs` defaults to 915 seconds per request including the body.
Use `signal` on the client or request to cancel. `AnchorError.code` includes
`usage_limit_exceeded`, `insufficient_credits` and `workspace_unavailable`.

Run `pnpm test` and `pnpm smoke` for mocked requests, local snapshots and
the offline tarball installation check. Licensed under Apache-2.0.
