# TypeScript SDK

**[Anchor Cloud](cloud.md) (Coming Soon).** A live `ANCHOR_API_KEY` will be enough for `new Anchor()`. Use the [self-hosted quickstart](local-quickstart.md) to run the same SDK today.

## Install from this repository

`@trybacked/anchor` 1.0.0-rc.1 is a private, unpublished ESM package for Node.js 22+.
The npm 0.6.0 release provides the legacy `createBackedClient` API. The default
import and the named `{ Anchor }` export refer to the same class. Build and pack
it locally with pnpm 9.15.4. Use a current Node 22 LTS patch for the SQLite tests.

```sh
cd packages/typescript
pnpm install --frozen-lockfile
pnpm build
pnpm pack
```

From your ESM application, run `pnpm add /path/to/trybacked-anchor-1.0.0-rc.1.tgz`.
For TypeScript, install `@types/node@22` and use `module: "NodeNext"`.

## Connect, build and ask

Set `ANCHOR_API_KEY` and supply a supported database URL as `DATABASE_URL`.
`new Anchor({ apiKey, baseURL })` overrides `ANCHOR_API_KEY` and `ANCHOR_BASE_URL`
independently. `baseUrl` is a compatibility alias; supplying both with different
origins throws. Missing keys and whitespace in keys are rejected.

- `anchor_live_` requires HTTPS, defaulting to `https://api.backed.app`.
- `anchor_test_` requires an explicit endpoint in options or the environment.
  The production API is rejected.
- `anchor_local_` and opaque legacy credentials default to `http://localhost:8000`
  and cannot target `backed.app` or any subdomain. An old `anchor_` token with
  exactly 43 URL-safe characters is always legacy, even with a live-looking prefix.

Choose a trusted origin, optionally ending in `/`, `/v1` or `/v1/`. Userinfo,
queries, fragments, other paths and redirects are rejected. HTTP is allowed only
on `localhost`, `127.0.0.1` and `[::1]` for non-live keys. There are no retries.
Do not ship credentials in browser code.

`timeoutMs` on the client defaults to 915,000 ms per request, including reading
the body or consuming a stream. A client `signal` cancels all requests. For
individual operations use e.g. `anchor.ask(question, { signal })`,
`anchor.stream(question, { signal })` or `anchor.status(id, signal)`.

```ts
import Anchor from "@trybacked/anchor";

const anchor = new Anchor();
const url = process.env.DATABASE_URL;
if (!url) throw new Error("Set DATABASE_URL");
const source = await anchor.connect({ url });
const build = await anchor.build({ sourceId: source.id }).wait();
if (build.status !== "ready" || !build.digest) {
  throw new Error(`Build ${build.status}`);
}
const hits = await anchor.search("revenue");
if (hits.items[0]) console.log(await anchor.get(hits.items[0].id));
console.log((await anchor.ask("What is our net revenue?")).answer);
const yaml = await anchor.export(build.digest);
```

To retain the job ID, use `const job = await anchor.build({ sourceId, idempotencyKey })`
and then `await job.wait({ timeoutMs: 900000, pollIntervalMs: 1000 })` (defaults
shown). The idempotency key is optional. A wait returns `ready`, `failed` or
`cancelled` in `status`. Timeout stops waiting, not the build. Use
`anchor.status(job.id)` or `anchor.cancel(job.id)` independently.

`sources()`, `terms()` and `relationships()` take optional `{ skip, limit }`
(defaults 0 and 50, maximum limit 100). Like `search(query, limit)`, they return
`{ items, total, skip, limit }`. Use `source(id)` and `removeSource(id)` for a
single connection. `readiness()` reports publication status and `ontology()`
returns the native document. HTTP failures throw `AnchorError` with `status`,
`code` and `requestId` when available. Handle `AnchorErrorCode` values such as
`usage_limit_exceeded`, `insufficient_credits` and `workspace_unavailable`
before falling back to `status` (400, 401, 402, 403, 404, 409, 422, 429 or 5xx).
Cancellation and deadlines use `aborted` and `timeout`. Messages are local;
raw server errors are not forwarded. See the [HTTP contract](protocol.md).

## Streaming

```ts
import Anchor from "@trybacked/anchor";

const anchor = new Anchor();
for await (const event of anchor.stream("What is our net revenue?")) {
  if (event.type === "progress") console.log(event.stage);
  else console.log(event.answer);
}
```

Consume the iterator to completion to verify the final `[DONE]` marker.
Server error events and truncated streams throw. Breaking early cancels the reader.

## Offline snapshots and regression checks

`export()` fetches the latest YAML as a `Buffer`. The SDK checks SHA-256
against the response header and, if supplied, the requested digest. Keep exports
private: they can contain SQL and schema information.

```ts
import Anchor, { diff, saveSnapshot, snapshotFile } from "@trybacked/anchor";

const yaml = await new Anchor().export();
// Use the database ID inside the native document, not the source ID.
const before = await snapshotFile("before.yaml", "demo");
const after = await saveSnapshot(yaml, "demo");
console.log(await diff(before.path, after.path));
```

Snapshots store original bytes and metadata in `.anchor/<sha256>` by default.
Pass a private directory as the third argument to change the location.
Existing snapshots are checked before reuse, not overwritten. Local comparisons
accept two YAML files or snapshot directories of the same database (8 MiB per
model). No API key is needed.

```sh
# In an application with the tarball installed:
pnpm exec anchor-diff before.yaml after.yaml --check

# In packages/typescript, after installation:
pnpm demo
node dist/cli.js examples/net.yaml examples/regression.yaml --check
```

The synthetic example shows EUR 140 becoming EUR 160 when refunds are ignored.
The second command intentionally exits 2: `--check` flags risky changes. Exit 1
means an error, 0 means success. Add `--json` for compact output.

Run `pnpm lint`, `pnpm typecheck`, `pnpm test` and `pnpm smoke` in
`packages/typescript`. Tests use mocked HTTP, fragmented SSE, synthetic SQLite
rows and local snapshots. The smoke test packs the SDK, installs it offline into
a temporary consumer, compiles strict TypeScript and runs ESM and CLI checks.
