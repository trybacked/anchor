# @trybacked/anchor

Build a shared business vocabulary from your database and documents with the model you choose,
ask questions about your business and review how the vocabulary changes, from server-side
TypeScript.

**Anchor Cloud (Coming Soon).** Once available, supply only a live `ANCHOR_API_KEY`.
`new Anchor()` selects the hosted API. No endpoint configuration is needed.

## Install the release candidate

`1.0.0-rc.2` for Node.js 22+ (ESM), pnpm 9.15.4. It is not published; the npm release `0.6.0`
uses the incompatible `createBackedClient` API.

Run `pnpm install --frozen-lockfile` and `pnpm pack` here, then
`pnpm add /path/to/trybacked-anchor-1.0.0-rc.2.tgz` in an ESM application. Use TypeScript with
`module: "NodeNext"` and `@types/node@22`.

## Query a published ontology

Today, set `ANCHOR_API_KEY` to your self-hosted key and `ANCHOR_BASE_URL` to your trusted
instance, for example `http://localhost:8000`. Never expose keys to the browser. The same code
will work with Cloud.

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

## Build one

```ts
import Anchor from "@trybacked/anchor";

const anchor = new Anchor();
const apiKey = process.env.ANTHROPIC_API_KEY;
const url = process.env.DATABASE_URL;
if (!apiKey || !url) throw new Error("Set ANTHROPIC_API_KEY and DATABASE_URL");

// Your key, your model. The key is stored encrypted on your server and never returned.
const offered = await anchor.availableModels({ provider: "anthropic", apiKey });
const model = offered.models[0]?.id;
if (!model) throw new Error("This key has no models");
await anchor.configureModels({ chat: { provider: "anthropic", model, apiKey } });

const source = await anchor.connect({ url });
await anchor.upload("policies/revenue.pdf");
const build = await anchor.build({ sourceId: source.id }).wait();
console.log(build.status, build.mode, build.warnings);
```

`examples/quickstart.ts` is a complete script. `examples/net.yaml` and
`examples/regression.yaml` are two versions of one ontology to try `anchor-diff` on:

```sh
pnpm exec anchor-diff examples/net.yaml examples/regression.yaml --check
```

## Configuration

`apiKey` and `baseURL` override `ANCHOR_API_KEY` and `ANCHOR_BASE_URL`. The `baseUrl` alias is
supported; conflicting settings throw. Use only trusted origins, optionally ending in `/v1`.
Redirects are disabled.

- `anchor_live_` requires HTTPS and defaults to `https://api.backed.app`.
- `anchor_test_` requires an explicit non-production endpoint.
- `anchor_local_` and other keys default to `http://localhost:8000` and cannot target
  `backed.app` or its subdomains.

HTTP is restricted to `localhost`, `127.0.0.1` and `[::1]`. The client never retries.
`timeoutMs` defaults to 915 seconds per request including the body. Use `signal` on the client
or on a request to cancel. Branch on `AnchorError.code`, never on the message.

Run `pnpm test` and `pnpm smoke` for mocked requests, local snapshots and the offline tarball
installation check. The full guide is in the repository's `docs/typescript.md`. Licensed under
Apache-2.0.
