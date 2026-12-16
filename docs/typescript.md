# TypeScript SDK

`@trybacked/anchor` is a private ESM package for Node.js 22+. The default
import and the named `{ Anchor }` export refer to the same class. Build and pack
it locally with pnpm 9.15.4. Use a current Node 22 LTS patch for the SQLite tests.

```sh
cd packages/typescript
pnpm install --frozen-lockfile
pnpm build
pnpm pack
```

From your ESM application, run `pnpm add /path/to/trybacked-anchor-0.0.0.tgz`.
For TypeScript, install `@types/node@22` and use `module: "NodeNext"`.

## Connect, build and ask

Set `ANCHOR_API_KEY` and supply a supported database URL as `DATABASE_URL`.
`ANCHOR_BASE_URL` defaults to `http://localhost:8000`. Use an origin without
`/v1` or a path. `new Anchor({ apiKey, baseUrl })` overrides the environment.
The client rejects redirects and HTTP outside loopback. It never retries requests.

```ts
import Anchor from "@trybacked/anchor";

const anchor = new Anchor();
const url = process.env.DATABASE_URL;
if (!url) throw new Error("Set DATABASE_URL");
const source = await anchor.connect({ url });
const build = await anchor.build({ sourceId: source.id }).wait();
if (build.status !== "ready" || !build.digest) {
  throw new Error(build.error ?? build.status);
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
`code` and `requestId` when available. See the [HTTP contract](protocol.md).

## Streaming

```ts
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
import { diff, saveSnapshot, snapshotFile } from "@trybacked/anchor";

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
