// Public contract exercise only. No real workspace, provider or gateway.
import assert from "node:assert/strict";
import Anchor from "../packages/typescript/dist/index.js";

assert.match(process.env.ANCHOR_BASE_URL, /^http:\/\/127\.0\.0\.1:\d+\/v1\/$/);
const client = new Anchor();
assert.equal((await client.readiness()).ready, true);
const source = await client.connect({ url: "synthetic-source" });
assert.equal((await client.sources()).items[0].id, source.id);
assert.equal((await client.source(source.id)).database, "demo");
const job = await client.build({ sourceId: source.id, idempotencyKey: "fixture" });
assert.equal((await job.wait({ pollIntervalMs: 1 })).status, "ready");
assert.equal((await client.terms()).items[0].name, "Orders");
assert.equal((await client.get("t")).id, "t");
assert.equal((await client.relationships()).items[0].kind, "joins");
assert.equal((await client.ontology()).semantic_layer.terms[0].id, "t");
assert.equal((await client.search("orders")).total, 1);
assert.equal((await client.ask("orders")).answer, "Simulated answer");
const events = await Array.fromAsync(client.stream("orders"));
assert.deepEqual(events.map((e) => e.type), ["progress", "result"]);
assert.ok((await client.export()).length > 0);
for (const code of ["insufficient_credits", "usage_limit_exceeded", "workspace_unavailable"]) {
  await assert.rejects(client.get(code), (e) =>
    e.code === code && e.requestId === "req_simulated" && !e.message.includes("private"));
}
await assert.rejects(client.get("redirect"));
await client.cancel(job.id);
await client.removeSource(source.id);
const denied = new Anchor({ apiKey: "anchor_test_invalid" });
await assert.rejects(denied.readiness(), { status: 401, code: "invalid_api_key" });
