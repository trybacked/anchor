# TypeScript SDK

`@trybacked/anchor` is a typed client for the [REST API](api.md), for server-side Node.js 22+
(ESM). It also saves and compares exported ontologies offline.

**[Anchor Cloud](cloud.md) (Coming Soon).** A live `ANCHOR_API_KEY` will be enough for
`new Anchor()`. Use the [quickstart](quickstart.md) to run the same SDK against your own server today.

## Install from this repository

`1.0.0-rc.2` is not published. The npm `0.6.0` release is the incompatible legacy
`createBackedClient` API. Build and pack locally with pnpm 9.15.4:

```sh
cd packages/typescript
pnpm install --frozen-lockfile
pnpm build
pnpm pack
```

In your ESM application run `pnpm add /path/to/trybacked-anchor-1.0.0-rc.2.tgz`. For TypeScript
install `@types/node@22` and use `module: "NodeNext"`.

## Connect, upload, build and ask

```ts
import Anchor from "@trybacked/anchor";

const anchor = new Anchor();
const url = process.env.DATABASE_URL;
if (!url) throw new Error("Set DATABASE_URL");

// Register what to learn from: a database and the documents that explain it.
const source = await anchor.connect({ url });
const document = await anchor.upload("finance/revenue-policy.pdf");

// Build once, then reuse the published ontology for every question.
const build = await anchor
  .build({ sourceId: source.id, documentIds: [document.id] })
  .wait({ timeoutMs: 1_800_000 });
if (build.status !== "ready" || !build.digest) {
  throw new Error(`Build ${build.status}`);
}

const hits = await anchor.search("revenue");
if (hits.items[0]) console.log(await anchor.get(hits.items[0].id));
for (const metric of (await anchor.metrics()).items)
  console.log(metric.name, metric.verified ? "verified SQL" : "formula only");

// For an agent of yours that writes its own SQL: definitions, rules and tables, as text.
console.log((await anchor.context("What is our net revenue?")).text);

console.log((await anchor.ask("What is our net revenue?")).answer);
for await (const event of anchor.stream("What is our net revenue?"))
  console.log(event.type === "progress" ? event.stage : event.answer);

const yaml = await anchor.export(build.digest);
console.log(yaml.length);
```

## Choose the model

```ts
import Anchor from "@trybacked/anchor";

const anchor = new Anchor();
const apiKey = process.env.ANTHROPIC_API_KEY;
if (!apiKey) throw new Error("Set ANTHROPIC_API_KEY");

// Checks the key and lists what it can use. Nothing is stored yet.
const offered = await anchor.availableModels({ provider: "anthropic", apiKey });
const model = offered.models[0]?.id;
if (!model) throw new Error("This key has no models");

await anchor.configureModels({
  chat: { provider: "anthropic", model, apiKey, effort: "high" },
});
console.log(await anchor.models()); // keys are never returned
```

`chat.provider` is `openai`, `anthropic` or `openai-compatible` (with `baseURL`). Omit `apiKey`
to keep the stored one. Add `embedding: { model }` for semantic search. See [models](models.md).

## Reference

| Method | |
| --- | --- |
| `connect({ url })` · `sources()` · `source(id)` · `removeSource(id)` | [Sources](sources.md). |
| `upload(file, { name?, mediaType? })` · `documents()` · `document(id)` · `removeDocument(id)` | [Documents](documents.md). `file` is a path, bytes or a `Blob`. |
| `models()` · `configureModels({ chat?, embedding? })` · `resetModels()` · `availableModels({ provider?, apiKey?, baseURL? })` | [Models](models.md). |
| `build({ sourceId?, documentIds?, mode?, instructions?, language?, idempotencyKey? })` | Starts a build. |
| `builds()` · `status(id)` · `cancel(id)` · `readiness()` | |
| `ontology()` · `terms()` · `get(id)` · `relationships()` · `metrics()` · `rules()` | The published ontology. |
| `search(query, limit?)` · `ask(question)` · `stream(question)` | |
| `overview({ budget? })` | The ontology as `text`: whole (`complete`) when it fits, otherwise a map. What an agent reads first. |
| `context(question, { budget? })` | What an agent needs to know for a question, as `text`, with the ids of what it contains, the `unknown` words and whether it was `truncated`. No model is called. |
| `export(digest?)` | The YAML bytes as a `Buffer`, verified against the server's SHA-256. |

List methods take `{ skip, limit }` and return `{ items, total, skip, limit }`.

`build()` returns a promise for the queued build with a `wait()` method on both the promise and
the resolved value. `wait({ timeoutMs, pollIntervalMs })` resolves on `ready`, `failed` or
`cancelled`. A timeout stops waiting, not the build.

## Configuration

`new Anchor({ apiKey, baseURL, timeoutMs, signal, fetch })`. `apiKey` and `baseURL` override
`ANCHOR_API_KEY` and `ANCHOR_BASE_URL`. `baseUrl` is an alias; conflicting values throw.

- `anchor_live_` requires HTTPS and defaults to `https://api.backed.app`.
- `anchor_test_` requires an explicit non-production endpoint.
- `anchor_local_` and other keys default to `http://localhost:8000` and cannot target
  `backed.app` or its subdomains.

Give a trusted origin, optionally ending in `/v1`. Redirects are disabled and plain HTTP is
limited to `localhost`, `127.0.0.1` and `[::1]`. The client never retries. `timeoutMs` defaults to
915 seconds per request including the body. Pass `signal` to the client or to a call to cancel.
Never ship a key in browser code.

## Errors

Every failure is an `AnchorError` with `status`, `code` and `requestId`. Branch on `code`
([list](api.md#errors)): codes from a newer server are passed through, while messages always come
from the SDK and never contain text sent by the server.

## Compare two exports

An ontology changes when the schema, the documents or the model change. Review what changed
before agents rely on it:

```ts
import { writeFile } from "node:fs/promises";
import Anchor, { diff, saveSnapshot } from "@trybacked/anchor";

const anchor = new Anchor();
const bytes = await anchor.export();

// Immutable, content-addressed copy under .anchor/<sha256>/
const snapshot = await saveSnapshot(bytes, "production");
await writeFile("candidate.yaml", bytes, { flag: "wx" });

const { risky, changes } = await diff("approved.yaml", snapshot.path);
if (risky) console.log(changes);
```

The same comparison in CI. `--check` exits with code 2 when anything changed:

```sh
pnpm exec anchor-diff approved.yaml candidate.yaml --check
```

| `change` | |
| --- | --- |
| `added`, `removed` | An entry exists in only one of the two. |
| `sql-changed` | The query behind a metric is different. |
| `definition-changed` | A description, formula or rule statement reads differently. |
| `relationship-changed` | An entry points at different tables, columns, terms or keys. |
| `unverified` | A metric carries SQL that did not compile. |
| `missing-reference` | An entry refers to something the document does not contain. |
| `unclassified` | Any other field. |

A diff names entries and fields and never carries values, so it can be posted to a pull request
without disclosing SQL, definitions or data. Build provenance (`generated_at`, `generator`) and
data statistics (row counts, column profiles) are ignored, so a rebuild that changes nothing about
the business reports no changes. Snapshots are scoped by the label you pass; snapshots of
different scopes cannot be compared.

## Tests

```sh
pnpm lint && pnpm typecheck && pnpm test && pnpm smoke
```

`pnpm smoke` installs the packed tarball into a clean project and compiles the TypeScript
examples of this documentation in strict mode.
