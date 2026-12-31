import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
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
      const json = typeof init.body === "string";
      if (json)
        assert.equal(init.headers.get("Content-Type"), "application/json");
      calls.push({
        route: `${init.method ?? "GET"} ${url.split("/v1")[1]}`,
        body: json ? JSON.parse(init.body) : init.body,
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

test("documents upload raw bytes and let the server detect the format", async (t) => {
  const document = { id: "d", name: "policy.pdf" };
  const page = { items: [document], total: 1, skip: 0, limit: 50 };
  const { client, calls } = mock(
    document,
    document,
    document,
    page,
    document,
    new Response(null, { status: 204 }),
  );
  const directory = await mkdtemp(join(tmpdir(), "upload-"));
  t.after(() => rm(directory, { recursive: true }));
  const path = join(directory, "Revenue policy.pdf");
  await writeFile(path, "%PDF");
  assert.equal((await client.upload(path)).id, "d");
  await client.upload(Buffer.from("notes"), { name: "notes.md" });
  await client.upload(new Blob(["<p>x</p>"]), {
    name: "page",
    mediaType: "text/html",
  });
  assert.deepEqual(await client.documents(), page);
  await client.document("d");
  await client.removeDocument("d");
  assert.deepEqual(
    calls.map((c) => c.route),
    [
      "POST /documents?name=Revenue%20policy.pdf",
      "POST /documents?name=notes.md",
      "POST /documents?name=page",
      "GET /documents?skip=0&limit=50",
      "GET /documents/d",
      "DELETE /documents/d",
    ],
  );
  assert.deepEqual(
    calls.slice(0, 3).map((c) => c.headers.get("Content-Type")),
    ["application/octet-stream", "application/octet-stream", "text/html"],
  );
  assert.equal(Buffer.from(calls[0].body).toString(), "%PDF");
  await assert.rejects(client.upload(Buffer.from("x")), /name/);
  await assert.rejects(client.upload(join(directory, "absent.pdf")), /read/);
});

test("builds accept documents, a mode and business context", async () => {
  const queued = { id: "b", status: "queued", source_id: null };
  const page = { items: [queued], total: 1, skip: 0, limit: 50 };
  const { client, calls } = mock(queued, queued, queued, page);
  await client.build({
    documentIds: ["d"],
    mode: "llm",
    instructions: "Amounts in EUR.",
    language: "Italian",
  });
  await client.build({ sourceId: "s", documentIds: [] });
  await client.build();
  assert.deepEqual(await client.builds({ limit: 5 }), { ...page });
  assert.deepEqual(
    calls.map((c) => c.body),
    [
      {
        document_ids: ["d"],
        mode: "llm",
        instructions: "Amounts in EUR.",
        language: "Italian",
      },
      { source_id: "s", document_ids: [] },
      {},
      undefined,
    ],
  );
  assert.equal(calls[3].route, "GET /builds?skip=0&limit=5");
});

test("model settings send keys once and never read them back", async () => {
  const settings = {
    chat: { provider: "openai", model: "gpt-6.2-sol", api_key_set: true },
    embedding: null,
    source: "workspace",
  };
  const listed = {
    provider: "openai",
    models: [{ id: "gpt-6.2-sol", name: null }],
  };
  const { client, calls } = mock(
    listed,
    settings,
    settings,
    settings,
    listed,
    new Response(null, { status: 204 }),
    { items: [], total: 0, skip: 0, limit: 50 },
    { items: [], total: 0, skip: 0, limit: 50 },
  );
  // Check the key and see its models first. Nothing is stored by this call.
  const offered = await client.availableModels({
    provider: "openai",
    apiKey: "sk-private",
  });
  assert.equal(offered.models[0].id, "gpt-6.2-sol");
  const probe = calls.shift();
  assert.equal(probe.route, "POST /settings/models/available");
  assert.deepEqual(probe.body, { provider: "openai", api_key: "sk-private" });
  const saved = await client.configureModels({
    chat: { provider: "openai", model: "gpt-6.2-sol", apiKey: "sk-private" },
    embedding: { model: "text-embedding-3-small", dimensions: 256 },
  });
  assert.doesNotMatch(JSON.stringify(saved), /sk-private/);
  await client.configureModels({
    chat: {
      provider: "openai-compatible",
      model: "llama3",
      baseURL: "http://localhost:11434/v1",
      effort: "low",
    },
  });
  assert.equal((await client.models()).source, "workspace");
  assert.equal((await client.availableModels()).models[0].id, "gpt-6.2-sol");
  assert.throws(
    () => client.availableModels({ apiKey: "sk-private" }),
    /provider/,
  );
  await client.resetModels();
  await client.metrics();
  await client.rules({ skip: 2, limit: 3 });
  assert.deepEqual(calls[0].body, {
    chat: { provider: "openai", model: "gpt-6.2-sol", api_key: "sk-private" },
    embedding: { model: "text-embedding-3-small", dimensions: 256 },
  });
  assert.deepEqual(calls[1].body, {
    chat: {
      provider: "openai-compatible",
      model: "llama3",
      base_url: "http://localhost:11434/v1",
      effort: "low",
    },
  });
  assert.deepEqual(
    calls.map((c) => c.route),
    [
      "PUT /settings/models",
      "PUT /settings/models",
      "GET /settings/models",
      "GET /settings/models/available",
      "DELETE /settings/models",
      "GET /ontology/metrics?skip=0&limit=50",
      "GET /ontology/rules?skip=2&limit=3",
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
    columns: [],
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
