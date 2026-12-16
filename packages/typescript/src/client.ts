import { createHash } from "node:crypto";
import { setTimeout as delay } from "node:timers/promises";
import { type Options, resolveOptions } from "./config.js";
import { AnchorError, failure, httpError } from "./errors.js";
import { RequestScope } from "./request.js";
import { readEvents } from "./stream.js";
import type {
  Answer,
  Build,
  BuildHandle,
  Ontology,
  Page,
  PageOptions,
  Relationship,
  RequestOptions,
  Source,
  Term,
  WaitOptions,
} from "./types.js";

function segment(id: string) {
  if (!id.trim() || id === "." || id === "..")
    throw new AnchorError("Invalid ID");
  return encodeURIComponent(id);
}

async function waitForBuild(
  initial: Promise<BuildHandle>,
  poll: (id: string, signal: AbortSignal) => Promise<Build>,
  {
    timeoutMs = 900_000,
    pollIntervalMs = 1000,
    signal: caller,
  }: WaitOptions = {},
) {
  // Submission is already running even if wait validation or cancellation wins.
  void initial.catch(() => {});
  for (const ms of [timeoutMs, pollIntervalMs]) {
    if (!Number.isInteger(ms) || ms < 1 || ms > 2_147_483_647)
      throw new AnchorError("Invalid wait duration");
  }
  const scope = new RequestScope(timeoutMs, caller);
  const { signal } = scope;
  try {
    return await scope.run(async () => {
      let current: Build = await initial;
      while (!["ready", "failed", "cancelled"].includes(current.status)) {
        await delay(pollIntervalMs, undefined, { signal });
        current = await poll(current.id, signal);
      }
      return current;
    });
  } finally {
    scope.close();
  }
}

export class Anchor {
  readonly #origin: string;
  readonly #key: string;
  readonly #send: typeof fetch;
  readonly #timeoutMs: number;
  readonly #signal?: AbortSignal;

  constructor(options: Options = {}) {
    const { key, origin, timeoutMs } = resolveOptions(options);
    this.#origin = origin;
    this.#key = key;
    this.#timeoutMs = timeoutMs;
    this.#signal = options.signal;
    this.#send = options.fetch ?? fetch;
  }

  async #request(scope: RequestScope, path: string, init: RequestInit) {
    const response = await scope.run(() => {
      const headers = new Headers(init.headers);
      headers.set("Authorization", `Bearer ${this.#key}`);
      if (init.body) headers.set("Content-Type", "application/json");
      return this.#send(`${this.#origin}/v1${path}`, {
        ...init,
        signal: scope.signal,
        headers,
        redirect: "error",
      });
    }, true);
    if (
      response.redirected ||
      (response.status >= 300 && response.status < 400)
    )
      throw failure("http_error", response.status);
    if (!response.ok)
      throw await scope.run(() => httpError(response, this.#key));
    return response;
  }

  async #consume<T>(
    path: string,
    init: RequestInit,
    read: (response: Response) => Promise<T>,
  ) {
    const scope = new RequestScope(this.#timeoutMs, this.#signal, init.signal);
    try {
      const response = await this.#request(scope, path, init);
      return await scope.run(() => read(response));
    } finally {
      scope.close();
    }
  }

  #json<T>(path: string, init: RequestInit = {}): Promise<T> {
    return this.#consume(path, init, (response) => response.json());
  }

  #post<T>(
    path: string,
    body: unknown,
    signal?: AbortSignal,
    headers?: HeadersInit,
  ) {
    return this.#json<T>(path, {
      method: "POST",
      body: JSON.stringify(body),
      signal,
      headers,
    });
  }

  #page<T>(path: string, { skip = 0, limit = 50, signal }: PageOptions = {}) {
    return this.#json<Page<T>>(`${path}?skip=${skip}&limit=${limit}`, {
      signal,
    });
  }

  connect({ url, signal }: { url: string } & RequestOptions) {
    return this.#post<Source>("/sources", { url }, signal);
  }

  sources(options?: PageOptions) {
    return this.#page<Source>("/sources", options);
  }

  source(id: string, { signal }: RequestOptions = {}) {
    return this.#json<Source>(`/sources/${segment(id)}`, { signal });
  }

  async removeSource(id: string, { signal }: RequestOptions = {}) {
    await this.#consume(
      `/sources/${segment(id)}`,
      { method: "DELETE", signal },
      async () => {},
    );
  }

  build({
    sourceId,
    idempotencyKey,
    signal,
  }: RequestOptions & {
    sourceId: string;
    idempotencyKey?: string;
  }) {
    const wait = (options?: WaitOptions): Promise<Build> =>
      waitForBuild(submitted, (id, pollSignal) => this.status(id, pollSignal), {
        ...options,
        signal: AbortSignal.any(
          [this.#signal, signal, options?.signal].filter(
            (s) => s !== undefined,
          ),
        ),
      });
    const submitted: Promise<BuildHandle> = this.#post<Build>(
      "/builds",
      { source_id: sourceId },
      signal,
      idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
    ).then((build) => ({ ...build, wait }));
    return Object.assign(submitted, { wait });
  }

  status(id: string, signal?: AbortSignal) {
    return this.#json<Build>(`/builds/${segment(id)}`, { signal });
  }

  cancel(id: string, { signal }: RequestOptions = {}) {
    return this.#json<Build>(`/builds/${segment(id)}`, {
      method: "DELETE",
      signal,
    });
  }

  search(query: string, limit = 50, { signal }: RequestOptions = {}) {
    return this.#post<Page<Term>>("/search", { query, limit }, signal);
  }

  get(termId: string, { signal }: RequestOptions = {}) {
    return this.#json<Term>(`/ontology/terms/${segment(termId)}`, { signal });
  }

  ask(question: string, { signal }: RequestOptions = {}) {
    return this.#post<Answer>("/ask", { question, stream: false }, signal);
  }

  async *stream(question: string, { signal }: RequestOptions = {}) {
    const scope = new RequestScope(this.#timeoutMs, this.#signal, signal);
    try {
      const response = await this.#request(scope, "/ask", {
        method: "POST",
        headers: { Accept: "text/event-stream" },
        body: JSON.stringify({ question, stream: true }),
      });
      yield* readEvents(response, scope);
    } finally {
      scope.close();
    }
  }

  ontology({ signal }: RequestOptions = {}) {
    return this.#json<Ontology>("/ontology", { signal });
  }

  terms(options?: PageOptions) {
    return this.#page<Term>("/ontology/terms", options);
  }

  relationships(options?: PageOptions) {
    return this.#page<Relationship>("/ontology/relationships", options);
  }

  readiness({ signal }: RequestOptions = {}) {
    return this.#json<{ ready: boolean; build_id: string | null }>(
      "/readiness",
      { signal },
    );
  }

  async export(
    digest?: string,
    { signal }: RequestOptions = {},
  ): Promise<Buffer> {
    const { bytes, headers } = await this.#consume(
      "/export",
      {
        method: "POST",
        signal,
        body: JSON.stringify({ digest }),
      },
      async (response) => ({
        bytes: Buffer.from(await response.arrayBuffer()),
        headers: response.headers,
      }),
    );
    const hash = createHash("sha256").update(bytes).digest("hex");
    if (
      headers.get("x-content-sha256") !== hash ||
      (digest !== undefined && digest !== hash)
    ) {
      throw new AnchorError("Export SHA-256 verification failed");
    }
    return bytes;
  }
}
