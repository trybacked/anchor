// The TypeScript half of the wire-protocol check in test_gateway.py. It repeats
// exercise_python() call for call. No real workspace, provider or server.
import assert from "node:assert/strict";
import Anchor from "../../packages/typescript/dist/index.js";

assert.match(process.env.ANCHOR_BASE_URL, /^http:\/\/127\.0\.0\.1:\d+\/v1\/$/);
const client = new Anchor();
assert.equal((await client.readiness()).ready, true);
const source = await client.connect({ url: "synthetic-source" });
assert.equal((await client.sources()).items[0].id, source.id);
assert.equal((await client.source(source.id)).database, "demo");
const document = await client.upload(Buffer.from("policy"), { name: "policy.md" });
assert.equal((await client.documents()).items[0].id, document.id);
assert.equal((await client.document(document.id)).name, "policy.md");
const chat = { provider: "anthropic", model: "claude-sonnet-5-6", apiKey: "synthetic-key" };
const offered = await client.availableModels({ provider: "anthropic", apiKey: "synthetic-key" });
assert.equal(offered.models[0].id, "claude-sonnet-5-6");
assert.equal((await client.configureModels({ chat })).source, "workspace");
assert.equal((await client.models()).chat.model, "claude-sonnet-5-6");
assert.equal((await client.availableModels()).models[0].id, "claude-sonnet-5-6");
const job = await client.build({
  sourceId: source.id,
  documentIds: [document.id],
  mode: "llm",
  idempotencyKey: "fixture",
});
assert.equal((await job.wait({ pollIntervalMs: 1 })).status, "ready");
assert.equal((await client.builds()).items[0].id, job.id);
assert.equal((await client.terms()).items[0].name, "Orders");
assert.equal((await client.get("t")).metrics[0].verified, true);
assert.equal((await client.relationships()).items[0].cardinality, "many_to_one");
assert.equal((await client.metrics()).items[0].sql, "SELECT 1 AS value");
assert.deepEqual((await client.rules()).items[0].terms, ["t"]);
assert.equal((await client.ontology()).format, "anchor.ontology/v1");
assert.equal((await client.search("orders")).total, 1);
assert.ok((await client.overview()).complete);
assert.ok((await client.overview({ budget: 2000 })).complete);
assert.deepEqual((await client.context("How many orders?")).named, ["term:t"]);
const context = await client.context("How many orders?", { budget: 2000 });
assert.equal(context.text, "Defined here: Orders.");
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
await client.resetModels();
await client.removeDocument(document.id);
await client.removeSource(source.id);
const denied = new Anchor({ apiKey: "anchor_test_invalid" });
await assert.rejects(denied.readiness(), { status: 401, code: "invalid_api_key" });
