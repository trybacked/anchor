# Anchor Cloud quickstart (preview)

**Coming Soon.** Anchor Cloud will manage infrastructure, model configuration and updates. Public
signup and keys are not available. [Run Anchor today](quickstart.md) without a Cloud account.

## 1. Choose an SDK

The [TypeScript](typescript.md) and [Python](python.md) clients are release candidates installed
from this repository. Do not install the legacy npm version for this workflow.

## 2. Get a key after launch

Create a workspace in the planned dashboard at `app.backed.app` and generate a live key. Store it
as `ANCHOR_API_KEY` in your server's secret manager. Clear any previous `ANCHOR_BASE_URL`
override. Both clients will select `https://api.backed.app/v1` automatically.

## 3. Initialize the client

These examples construct clients without sending requests. Do not call the planned service today.

```ts
import Anchor from "@trybacked/anchor";

const anchor = new Anchor();
```

```python
from anchor import Anchor

anchor = Anchor()
anchor.close()
```

## 4. Connect, build and ask

Follow the [SDK examples](../README.md#use-it-from-code) for a fresh workspace. Register an
approved read-only source, add the documents that explain it, wait for a successful build, then
reuse the published ontology across questions.

Changing credentials does **not** migrate data. Never reuse a local connection string in a hosted
workspace without approval. Test keys require a separate [configured endpoint](configuration.md).
For offline development use the [loopback simulator](cloud-integration.md#release-gates).
