# Self-hosted quickstart

Run Anchor with the [sample store](../examples/README.md). No Cloud account, GPU, model provider or standalone NVIDIA server is needed to register the demo.

## Prerequisites

Use a checkout of this revision, Docker Engine with Linux containers, BuildKit and current Docker Compose, Node.js 22.24+ and pnpm 9.15.4. Leave port 8000 free. Start at the repository root:

```sh
docker compose up -d --wait
cd packages/typescript
pnpm install --frozen-lockfile --ignore-scripts
pnpm build
cd ../..
```

The first build downloads the [pinned engine](engine-install.md). The TypeScript example imports the SDK from this checkout. For an external app, [install the local tarball](typescript.md) or [install the Python SDK and CLI](python.md).

## Get API key

Bootstrap generates a persistent local key. Load it and the demo reader URL in a private shell without printing either. Keep tracing off. This key administers the workspace; never expose it to a browser.

**PowerShell**

```powershell
$env:ANCHOR_BASE_URL = "http://127.0.0.1:8000"
$env:ANCHOR_API_KEY = docker compose exec -T api cat /run/anchor/api_key
$env:DATABASE_URL = docker compose exec -T api cat /run/anchor/demo_url
```

**Bash or Zsh**

```sh
set +x
export ANCHOR_BASE_URL=http://127.0.0.1:8000
export ANCHOR_API_KEY="$(docker compose exec -T api cat /run/anchor/api_key)"
export DATABASE_URL="$(docker compose exec -T api cat /run/anchor/demo_url)"
```

## Connect the demo database

Run the [TypeScript example](../packages/typescript/examples/quickstart.ts) from the repository root:

```sh
node --experimental-strip-types packages/typescript/examples/quickstart.ts
```

Expect `Connected: anchor_demo` and no published ontology on a fresh workspace. Reruns reuse the existing source. Remove `DATABASE_URL` from your shell after registration. To use your own database instead, start with an empty workspace, configure the [allowlist and reader permissions](sources.md) and supply your own `DATABASE_URL`.

## Build and ask

Model requests can cost money and send schema, sample data and questions to providers. Review [provider settings](self-host.md#enable-inference-deliberately) and [environment variables](configuration.md) first. Set `ANCHOR_MODELS_ENABLED=true` with approved chat, embedding and reranking credentials in a protected file and recreate the API as described in the guide.

In a server-side TypeScript application with the local SDK installed, reuse the registered source rather than connecting twice:

```ts
import Anchor from "@trybacked/anchor";

const anchor = new Anchor();
const [source] = (await anchor.sources()).items;
if (!source) throw new Error("Connect a source first.");
const job = await anchor.build({ sourceId: source.id });
console.log("Build started:", job.id);
const build = await job.wait({ timeoutMs: 1_800_000 });
if (build.status !== "ready") throw new Error(build.error ?? build.status);

const { answer, sql, rows } = await anchor.ask(
  "What is net revenue for completed orders after refunds?"
);
console.log(answer);
```

If waiting times out, check `await anchor.status(job.id)` before submitting another job. A failed rebuild leaves the previous publication active. Inspect `sql` and `rows` privately. [Reference SQL](../examples/reference.sql) returns €140 (€170 paid minus €30 refunded), not a verified model result. [Live inference verification](acceptance.md) is pending.

## Stop or troubleshoot

`docker compose stop` preserves the workspace. Keep the same project name and environment file on restart. See [troubleshooting](troubleshooting.md), [rotation](self-host.md#rotate-the-workspace-key) and [backups](self-host.md#persistence-and-recovery).
