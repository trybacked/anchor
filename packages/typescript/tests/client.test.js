import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test from "node:test";
import { Anchor, AnchorError } from "../dist/index.js";

function mock(...responses) {
  const calls = [];
  const client = new Anchor({
    apiKey: "fixture",
    baseUrl: "https://anchor.example/",
    fetch: async (url, init) => {
      assert.equal(init.headers.get("Authorization"), "Bearer fixture");
      assert.equal(init.redirect, "error");
      if (init.body)
        assert.equal(init.headers.get("Content-Type"), "application/json");
      calls.push({
        route: `${init.method ?? "GET"} ${url.split("/v1")[1]}`,
        body: init.body && JSON.parse(init.body),
        headers: init.headers,
      });
      assert.ok(responses.length, "Unexpected request");
      const next = responses.shift();
      return next instanceof Response ? next : Response.json(next);
    },
  });
  return { client, calls };
}

test("environment configuration and trusted origins", async (t) => {
  const env = { ...process.env };
  t.after(() => {
    process.env = env;
  });
  process.env.ANCHOR_API_KEY = "env-key";
  process.env.ANCHOR_BASE_URL = "http://[::1]:8100";
  const client = new Anchor({
    fetch: async (url, { headers }) => {
      assert.equal(url, "http://[::1]:8100/v1/readiness");
      assert.equal(headers.get("Authorization"), "Bearer env-key");
      return Response.json({ ready: false, build_id: null });
    },
  });
  assert.equal((await client.readiness()).ready, false);
  for (const baseUrl of [
    "http://remote.example",
    "https://user@host",
    "https://host/path",
  ])
    assert.throws(() => new Anchor({ baseUrl }), AnchorError);
  assert.throws(() => new Anchor({ apiKey: "" }), /ANCHOR_API_KEY/);
});

test("sources and paged ontology use the v1 routes", async () => {
  const source = { id: "s" };
  const page = { items: [source], total: 1, skip: 0, limit: 50 };
  const { client, calls } = mock(
    source,
    page,
    source,
    new Response(null, { status: 204 }),
    {},
    page,
    page,
    page,
    { id: "t" },
  );
  const url = "postgresql://example/db";
  assert.equal((await client.connect({ url })).id, "s");
  assert.deepEqual(await client.sources(), page);
  await client.source("s");
  await client.removeSource("s");
  await client.ontology();
  await client.terms({ skip: 1, limit: 5 });
  await client.relationships();
  await client.search("revenue", 7);
  await client.get("a?#");
  assert.deepEqual(calls[0].body, { url });
  assert.deepEqual(calls[7].body, { query: "revenue", limit: 7 });
  assert.deepEqual(
    calls.map((c) => c.route),
    [
      "POST /sources",
      "GET /sources?skip=0&limit=50",
      "GET /sources/s",
      "DELETE /sources/s",
      "GET /ontology",
      "GET /ontology/terms?skip=1&limit=5",
      "GET /ontology/relationships?skip=0&limit=50",
      "POST /search",
      "GET /ontology/terms/a%3F%23",
    ],
  );
});

test("direct wait and awaited handles submit once and stop on terminal states", async () => {
  for (const status of ["ready", "failed", "cancelled"]) {
    const queued = { id: "b", status: "queued" };
    const { client, calls } = mock(
      queued,
      { ...queued, status },
      { ...queued, status: "cancelled" },
    );
    const submission = client.build({ sourceId: "s", idempotencyKey: "once" });
    const handle = status === "ready" ? submission : await submission;
    assert.equal((await handle.wait({ pollIntervalMs: 1 })).status, status);
    assert.equal((await client.cancel("b")).status, "cancelled");
    assert.deepEqual(calls[0].body, { source_id: "s" });
    assert.equal(calls[0].headers.get("Idempotency-Key"), "once");
    assert.deepEqual(
      calls.map((c) => c.route),
      ["POST /builds", "GET /builds/b", "DELETE /builds/b"],
    );
  }
});

test("deadline stops polling without cancelling the remote job", async () => {
  const { client, calls } = mock({ id: "b", status: "ingesting" });
  await assert.rejects(
    client.build({ sourceId: "s" }).wait({ timeoutMs: 5 }),
    /timed out/,
  );
  assert.equal(calls.length, 1);
});

test("HTTP error details without retry", async () => {
  const { client, calls } = mock(
    Response.json(
      {
        error: { code: "busy", message: "Try later", request_id: "rid" },
      },
      { status: 503 },
    ),
  );
  await assert.rejects(client.status("b"), {
    name: "AnchorError",
    status: 503,
    code: "busy",
    message: "Try later",
    requestId: "rid",
  });
  assert.equal(calls.length, 1);
});

function sse(text) {
  const body = new ReadableStream({
    start(controller) {
      for (const byte of Buffer.from(text))
        controller.enqueue(Uint8Array.of(byte));
      controller.close();
    },
  });
  return new Response(body, {
    headers: { "content-type": "text/event-stream; charset=utf-8" },
  });
}

test("ask and fragmented UTF-8 SSE", async () => {
  const answer = {
    answer: "€140",
    sql: null,
    rows: [],
    terms: [],
    sources: [],
    metadata: {},
  };
  const progress = { type: "progress", stage: "query" };
  const result = { type: "result", ...answer };
  const body = [JSON.stringify(progress), JSON.stringify(result), "[DONE]"]
    .map((data) => `data: ${data}\r\n\r\n`)
    .join("");
  const { client, calls } = mock(answer, sse(body));
  assert.equal((await client.ask("Revenue?")).answer, answer.answer);
  assert.deepEqual(await Array.fromAsync(client.stream("Revenue?")), [
    progress,
    result,
  ]);
  assert.deepEqual(
    calls.map((c) => c.body),
    [false, true].map((stream) => ({ question: "Revenue?", stream })),
  );
  assert.ok(calls.every((c) => c.route === "POST /ask"));
});

test("SSE rejects incomplete results and surfaces errors", async () => {
  const { client } = mock(
    sse('data: {"type":"error","message":"failed"}\n\n'),
    sse("data: [DONE]\n\n"),
    sse('data: {"type":"result","answer":"x"}\n\n'),
  );
  for (const pattern of [/failed/, /no result/, /before \[DONE\]/])
    await assert.rejects(Array.fromAsync(client.stream("?")), pattern);
});

test("exports verify both the header and requested digest over exact bytes", async () => {
  const bytes = Buffer.from("name: café\r\n");
  const digest = createHash("sha256").update(bytes).digest("hex");
  const valid = () =>
    new Response(bytes, { headers: { "X-Content-SHA256": digest } });
  const { client, calls } = mock(
    valid(),
    valid(),
    valid(),
    new Response(bytes),
    new Response("tampered", { headers: { "X-Content-SHA256": digest } }),
  );
  assert.deepEqual(await client.export(), bytes);
  assert.deepEqual(await client.export(digest), bytes);
  assert.deepEqual(
    calls.map((c) => c.body),
    [{}, { digest }],
  );
  await assert.rejects(client.export("0".repeat(64)), /SHA-256/);
  await assert.rejects(client.export(), /SHA-256/);
  await assert.rejects(client.export(), /SHA-256/);
});
