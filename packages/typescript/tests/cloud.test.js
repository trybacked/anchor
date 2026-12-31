import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import Anchor, { AnchorError } from "../dist/index.js";

const live = "anchor_live_fixture";
const sandbox = "anchor_test_fixture";
const local = "anchor_local_fixture";
const production = "https://api.backed.app";
const localhost = "http://localhost:8000";
const legacy = "opaque+/=:~";

beforeEach((t) => {
  const env = { ...process.env };
  t.after(() => {
    process.env = env;
  });
  delete process.env.ANCHOR_API_KEY;
  delete process.env.ANCHOR_BASE_URL;
});

function client(options, fetch = async () => assert.fail("unexpected fetch")) {
  return new Anchor({ ...options, fetch });
}

async function route(options, expected, key = options.apiKey) {
  const calls = [];
  await client(options, async (url, init) => {
    calls.push([url, init.headers.get("authorization"), init.redirect]);
    return Response.json({});
  }).readiness();
  assert.deepEqual(calls, [
    [`${expected}/v1/readiness`, `Bearer ${key}`, "error"],
  ]);
}

test("credentials choose safe defaults, including ambiguous old tokens", async () => {
  await route({ apiKey: live }, production);
  for (const apiKey of [
    local,
    legacy,
    "anchor_live_".padEnd(50, "x"),
    "anchor_test_".padEnd(50, "-"),
  ]) {
    await route({ apiKey }, localhost);
    for (const host of ["backed.app", "API.BACKED.APP:443", "a.b.backed.app"])
      assert.throws(
        () => client({ apiKey, baseURL: `https://${host}` }),
        AnchorError,
      );
  }
  assert.throws(
    () => client({ apiKey: live, baseURL: localhost }),
    AnchorError,
  );
  assert.throws(() => client({ apiKey: sandbox }), AnchorError);
  assert.throws(
    () => client({ apiKey: sandbox, baseURL: `${production}:8443/v1` }),
    AnchorError,
  );
  await route({ apiKey: sandbox, baseURL: localhost }, localhost);
});

test("registration never retries a failed local connection on Cloud", async () => {
  const url = "synthetic-source";
  for (const key of [local, legacy, "anchor_live_".padEnd(50, "x")]) {
    process.env.ANCHOR_API_KEY = key;
    const calls = [];
    const anchor = client({}, async (endpoint, init) => {
      calls.push([endpoint, init.body]);
      throw new Error("offline");
    });
    await assert.rejects(anchor.connect({ url }), { code: "network_error" });
    assert.deepEqual(calls, [
      [`${localhost}/v1/sources`, JSON.stringify({ url })],
    ]);
  }
});

test("stale production environment rejects non-live credentials before I/O", () => {
  process.env.ANCHOR_BASE_URL = `${production}/v1/`;
  for (const apiKey of [local, legacy, sandbox, "anchor_live_".padEnd(50, "x")])
    assert.throws(() => client({ apiKey }), AnchorError);
});

test("explicit configuration wins and equivalent aliases normalize once", async () => {
  process.env.ANCHOR_API_KEY = sandbox;
  process.env.ANCHOR_BASE_URL = "https://sandbox.example/v1/";
  await route({}, "https://sandbox.example", sandbox);
  await route({ apiKey: legacy, baseUrl: `${localhost}/v1` }, localhost);
  await route(
    { apiKey: live, baseURL: production, baseUrl: `${production}/v1/` },
    production,
  );
  assert.throws(
    () => client({ baseUrl: localhost, baseURL: "https://other.example" }),
    AnchorError,
  );
  for (const apiKey of [
    "",
    " ",
    " foo",
    "foo\n",
    "bad key",
    "é",
    "anchor_live_",
    "anchor_test_bad!",
    "anchor_local_",
    null,
  ])
    assert.throws(() => client({ apiKey }), AnchorError);
});

test("reject unsafe raw authorities and normalized-away URL components", async () => {
  for (const baseURL of [
    "",
    "https://@example.org",
    "https://user:pw@example.org",
    "https://0.0.0.0",
    "https://[::]",
    "https://example.org?",
    "https://example.org/#",
    "https://example.org/v1/..",
    "https://example.org/%2e",
    "https://example.org//",
    "https://api.backed.app.",
    "https://api%2ebacked.app",
    "https://evil\\@host",
    "https://a..b",
    "https://-host",
    "https://host:0",
    "http://127.1",
    "http://2130706433",
    "http://localhost.example",
    "http://[::2]",
    "https://host\n",
  ]) {
    assert.throws(
      () => client({ apiKey: legacy, baseURL }),
      AnchorError,
      baseURL,
    );
  }
  for (const baseURL of [localhost, "http://127.0.0.1", "http://[::1]"])
    await route({ apiKey: local, baseURL }, baseURL);
});

function safe(code, status) {
  return (error) => {
    assert.ok(error instanceof AnchorError);
    assert.equal(error.code, code);
    assert.equal(error.status, status);
    assert.doesNotMatch(
      error.stack + JSON.stringify(error),
      /fixture|private-data/,
    );
    return true;
  };
}

test("HTTP errors use safe status defaults and well-formed service codes", async () => {
  for (const [status, code, explicit] of [
    [302, "http_error"],
    [400, "bad_request"],
    [401, "unauthorized"],
    [402, "payment_required"],
    [403, "forbidden"],
    [404, "not_found"],
    [409, "conflict"],
    [422, "validation_error"],
    [429, "rate_limited"],
    [500, "server_error"],
    [599, "server_error"],
    [429, "usage_limit_exceeded", true],
    [402, "insufficient_credits", true],
    [503, "workspace_unavailable", true],
    [503, "models_disabled", true],
    [401, "invalid_api_key", true],
    [413, "payload_too_large"],
    [413, "document_too_large", true],
    [409, "rebuild_required", true],
    // A code from a newer server is kept; its text is still never shown.
    [418, "code_from_a_newer_server", true],
  ]) {
    const anchor = client({ apiKey: live }, async () =>
      Response.json(
        {
          error: {
            code: explicit ? code : live,
            message: "private-data",
            request_id: live,
          },
        },
        { status },
      ),
    );
    await assert.rejects(anchor.ask("private-data"), safe(code, status));
  }
  // Only strings shaped like a code are accepted as one.
  for (const code of [
    "Not A Code",
    "x".repeat(65),
    "1st",
    `leak_${live}`,
    7,
    null,
  ]) {
    const anchor = client({ apiKey: live }, async () =>
      Response.json(
        { error: { code, message: "private-data" } },
        { status: 409 },
      ),
    );
    await assert.rejects(anchor.ask("private-data"), safe("conflict", 409));
  }
});

test("transport, JSON, and SSE failures never reflect secrets", async () => {
  const options = { apiKey: live };
  const transport = client(options, async () => {
    throw new Error(live);
  });
  await assert.rejects(transport.sources(), safe("network_error"));
  await assert.rejects(
    client(options, async () => new Response(live)).sources(),
    safe("invalid_response"),
  );
  const stream = client(
    options,
    async () =>
      new Response(
        `data: {"type":"error","message":"${live}","code":"insufficient_credits"}\n\n`,
        { headers: { "content-type": "text/event-stream" } },
      ),
  );
  await assert.rejects(
    Array.fromAsync(stream.stream("?")),
    safe("insufficient_credits"),
  );
});

test("timeouts cover pending fetch, JSON and streaming bodies", async () => {
  for (const timeoutMs of [0, -1, Infinity, 1.2, 2 ** 31])
    assert.throws(() => client({ apiKey: local, timeoutMs }), AnchorError);
  const options = { apiKey: local, timeoutMs: 10 };
  const hanging = client(options, () => new Promise(() => {}));
  await assert.rejects(hanging.readiness(), safe("timeout"));
  const body = client(
    options,
    async () =>
      new Response(new ReadableStream(), {
        headers: { "content-type": "text/event-stream" },
      }),
  );
  await assert.rejects(body.ask("?"), safe("timeout"));
  await assert.rejects(Array.fromAsync(body.stream("?")), safe("timeout"));
});

test("client and caller abort are sanitized and stop work", async () => {
  const signal = AbortSignal.abort(new Error(live));
  const stopped = client({ apiKey: live, signal });
  await assert.rejects(stopped.readiness(), safe("aborted"));
  await assert.rejects(
    stopped.build({ sourceId: "s" }).wait(),
    safe("aborted"),
  );
  const controller = new AbortController();
  const pending = client({ apiKey: local }, () => new Promise(() => {}));
  const answer = pending.ask("?", { signal: controller.signal });
  controller.abort(live);
  await assert.rejects(answer, safe("aborted"));
});

test("abort after a progress event stops a buffered SSE result", async () => {
  const controller = new AbortController();
  const anchor = client(
    { apiKey: local },
    async () =>
      new Response(
        'data: {"type":"progress","stage":"query"}\n\ndata: {"type":"result","answer":"x"}\n\ndata: [DONE]\n\n',
        { headers: { "content-type": "text/event-stream" } },
      ),
  );
  const stream = anchor.stream("?", { signal: controller.signal });
  assert.equal((await stream.next()).value.stage, "query");
  controller.abort(live);
  await assert.rejects(stream.next(), safe("aborted"));
});
