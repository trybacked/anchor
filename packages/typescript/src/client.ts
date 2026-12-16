import { createHash } from "node:crypto";
import { setTimeout as delay } from "node:timers/promises";
import { AnchorError, readEvents } from "./stream.js";
import type {
  Answer,
  Build,
  BuildHandle,
  Ontology,
  Page,
  PageOptions,
  Relationship,
  Source,
  Term,
  WaitOptions,
} from "./types.js";

export interface Options {
  apiKey?: string;
  baseUrl?: string;
  fetch?: typeof fetch;
}

function origin(value: string) {
  const url = URL.canParse(value) ? new URL(value) : null;
  const local =
    url && ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  if (
    !url ||
    url.username ||
    url.password ||
    url.pathname !== "/" ||
    url.search ||
    url.hash ||
    !(url.protocol === "https:" || (local && url.protocol === "http:"))
  ) {
    throw new AnchorError("Use an HTTPS origin (HTTP only on loopback)");
  }
  return url.origin;
}

function segment(id: string) {
  if (!id.trim() || id === "." || id === "..")
    throw new AnchorError("Invalid ID");
  return encodeURIComponent(id);
}

async function waitForBuild(
  initial: Promise<BuildHandle>,
  poll: (id: string, signal: AbortSignal) => Promise<Build>,
  { timeoutMs = 900_000, pollIntervalMs = 1000 }: WaitOptions = {},
) {
  for (const ms of [timeoutMs, pollIntervalMs]) {
    if (!Number.isInteger(ms) || ms < 1 || ms > 2_147_483_647)
      throw new AnchorError("Invalid wait duration");
  }
  const controller = new AbortController();
  const timer = setTimeout(
    () => controller.abort(new AnchorError("Build wait timed out")),
    timeoutMs,
  );
  const { signal } = controller;
  try {
    const deadline = new Promise<never>((_, reject) => {
      signal.addEventListener("abort", () => reject(signal.reason), {
        once: true,
      });
    });
    async function run(): Promise<Build> {
      let current: Build = await initial;
      while (!["ready", "failed", "cancelled"].includes(current.status)) {
        await delay(pollIntervalMs, undefined, { signal });
        current = await poll(current.id, signal);
      }
      return current;
    }
    return await Promise.race([run(), deadline]);
  } finally {
    clearTimeout(timer);
  }
}

export class Anchor {
  readonly #origin: string;
  readonly #key: string;
  readonly #send: typeof fetch;

  constructor(options: Options = {}) {
    this.#origin = origin(
      options.baseUrl ?? process.env.ANCHOR_BASE_URL ?? "http://localhost:8000",
    );
    this.#key = (options.apiKey ?? process.env.ANCHOR_API_KEY ?? "").trim();
    if (!this.#key) throw new AnchorError("Missing ANCHOR_API_KEY");
    this.#send = options.fetch ?? fetch;
  }

  async #request(path: string, init: RequestInit = {}) {
    const headers = new Headers(init.headers);
    headers.set("Authorization", `Bearer ${this.#key}`);
    if (init.body) headers.set("Content-Type", "application/json");
    const response = await this.#send(`${this.#origin}/v1${path}`, {
      ...init,
      headers,
      redirect: "error",
    });
    if (!response.ok) {
      const payload = await response.json().catch(() => null);
      const error = payload?.error;
      throw new AnchorError(
        error?.message ?? `Anchor HTTP ${response.status}`,
        response.status,
        error?.code,
        error?.request_id ?? response.headers.get("x-request-id") ?? undefined,
      );
    }
    return response;
  }

  async #json<T>(path: string, init?: RequestInit): Promise<T> {
    return (await this.#request(path, init)).json();
  }

  #post<T>(path: string, body: unknown, headers?: HeadersInit) {
    return this.#json<T>(path, {
      method: "POST",
      body: JSON.stringify(body),
      headers,
    });
  }

  #page<T>(path: string, { skip = 0, limit = 50 }: PageOptions = {}) {
    return this.#json<Page<T>>(`${path}?skip=${skip}&limit=${limit}`);
  }

  connect({ url }: { url: string }) {
    return this.#post<Source>("/sources", { url });
  }

  sources(options?: PageOptions) {
    return this.#page<Source>("/sources", options);
  }

  source(id: string) {
    return this.#json<Source>(`/sources/${segment(id)}`);
  }

  async removeSource(id: string) {
    await this.#request(`/sources/${segment(id)}`, { method: "DELETE" });
  }

  build({
    sourceId,
    idempotencyKey,
  }: {
    sourceId: string;
    idempotencyKey?: string;
  }) {
    const wait = (options?: WaitOptions): Promise<Build> =>
      waitForBuild(submitted, (id, signal) => this.status(id, signal), options);
    const submitted: Promise<BuildHandle> = this.#post<Build>(
      "/builds",
      { source_id: sourceId },
      idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
    ).then((build) => ({ ...build, wait }));
    return Object.assign(submitted, { wait });
  }

  status(id: string, signal?: AbortSignal) {
    return this.#json<Build>(`/builds/${segment(id)}`, { signal });
  }

  cancel(id: string) {
    return this.#json<Build>(`/builds/${segment(id)}`, { method: "DELETE" });
  }

  search(query: string, limit = 50) {
    return this.#post<Page<Term>>("/search", { query, limit });
  }

  get(termId: string) {
    return this.#json<Term>(`/ontology/terms/${segment(termId)}`);
  }

  ask(question: string) {
    return this.#post<Answer>("/ask", { question, stream: false });
  }

  async *stream(question: string) {
    yield* readEvents(
      await this.#request("/ask", {
        method: "POST",
        headers: { Accept: "text/event-stream" },
        body: JSON.stringify({ question, stream: true }),
      }),
    );
  }

  ontology() {
    return this.#json<Ontology>("/ontology");
  }

  terms(options?: PageOptions) {
    return this.#page<Term>("/ontology/terms", options);
  }

  relationships(options?: PageOptions) {
    return this.#page<Relationship>("/ontology/relationships", options);
  }

  readiness() {
    return this.#json<{ ready: boolean; build_id: string | null }>(
      "/readiness",
    );
  }

  async export(digest?: string): Promise<Buffer> {
    const response = await this.#request("/export", {
      method: "POST",
      body: JSON.stringify({ digest }),
    });
    const bytes = Buffer.from(await response.arrayBuffer());
    const hash = createHash("sha256").update(bytes).digest("hex");
    if (
      response.headers.get("x-content-sha256") !== hash ||
      (digest !== undefined && digest !== hash)
    ) {
      throw new AnchorError("Export SHA-256 verification failed");
    }
    return bytes;
  }
}
