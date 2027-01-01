import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { basename } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { type Options, resolveOptions } from "./config.js";
import { AnchorError, failure, httpError } from "./errors.js";
import { RequestScope } from "./request.js";
import { readEvents } from "./stream.js";
import type {
  Answer,
  AvailableModels,
  Build,
  BuildHandle,
  BuildOptions,
  ChatProvider,
  ChatSettings,
  Context,
  Document,
  EmbeddingSettings,
  Metric,
  ModelSettings,
  Ontology,
  Overview,
  Page,
  PageOptions,
  Relationship,
  RequestOptions,
  Rule,
  Source,
  Term,
  UploadOptions,
  WaitOptions,
} from "./types.js";

/** Drop undefined values so that both SDKs put the same JSON on the wire. */
function compact(fields: Record<string, unknown>) {
  return Object.fromEntries(
    Object.entries(fields).filter(([, value]) => value !== undefined),
  );
}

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
      if (init.body && !headers.has("Content-Type"))
        headers.set("Content-Type", "application/json");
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

  #put<T>(path: string, body: unknown, signal?: AbortSignal) {
    return this.#json<T>(path, {
      method: "PUT",
      body: JSON.stringify(body),
      signal,
    });
  }

  async #remove(path: string, signal?: AbortSignal) {
    await this.#consume(path, { method: "DELETE", signal }, async () => {});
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
    await this.#remove(`/sources/${segment(id)}`, signal);
  }

  /**
   * Upload a document to learn from: PDF, Word, PowerPoint, Excel, HTML,
   * Markdown or text. Pass a file path, or bytes together with `name`.
   *
   * The server picks the parser from the file name and content; `mediaType`
   * only matters for a name without a recognized extension. Uploading the
   * same bytes again returns the existing document.
   */
  async upload(
    file: string | Uint8Array | ArrayBuffer | Blob,
    { name, mediaType, signal }: UploadOptions = {},
  ): Promise<Document> {
    let body: Uint8Array | ArrayBuffer | Blob;
    if (typeof file === "string") {
      body = await readFile(file).catch(() => {
        throw new AnchorError("Cannot read the file to upload");
      });
      name ??= basename(file);
    } else {
      body = file;
    }
    if (!name?.trim())
      throw new AnchorError("Pass a name when uploading bytes");
    return this.#json<Document>(`/documents?name=${encodeURIComponent(name)}`, {
      method: "POST",
      body: body as BodyInit,
      signal,
      headers: { "Content-Type": mediaType ?? "application/octet-stream" },
    });
  }

  documents(options?: PageOptions) {
    return this.#page<Document>("/documents", options);
  }

  document(id: string, { signal }: RequestOptions = {}) {
    return this.#json<Document>(`/documents/${segment(id)}`, { signal });
  }

  async removeDocument(id: string, { signal }: RequestOptions = {}) {
    await this.#remove(`/documents/${segment(id)}`, signal);
  }

  /**
   * Start a build from a source, documents or both.
   *
   * The returned promise resolves to the queued build. Call `wait()` on it,
   * or on the resolved build, to poll until it is ready, failed or cancelled.
   */
  build({
    sourceId,
    documentIds,
    mode,
    instructions,
    language,
    idempotencyKey,
    signal,
  }: BuildOptions = {}) {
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
      compact({
        source_id: sourceId,
        document_ids: documentIds,
        mode,
        instructions,
        language,
      }),
      signal,
      idempotencyKey ? { "Idempotency-Key": idempotencyKey } : undefined,
    ).then((build) => ({ ...build, wait }));
    return Object.assign(submitted, { wait });
  }

  /** Builds of this workspace, newest first. */
  builds(options?: PageOptions) {
    return this.#page<Build>("/builds", options);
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

  /**
   * The ontology at a glance: read it once when an agent starts. A small one comes whole
   * and `complete` is true. A large one comes as a map, to use with `context`.
   */
  overview({ budget, signal }: RequestOptions & { budget?: number } = {}) {
    const query = budget === undefined ? "" : `?budget=${budget}`;
    return this.#json<Overview>(`/overview${query}`, { signal });
  }

  /**
   * Everything an agent needs to know for a question, as a short text: definitions,
   * measures with their SQL, rules in force, tables and joins. No chat model is called.
   * `budget` is the longest text to return, in characters.
   */
  context(
    question: string,
    { budget, signal }: RequestOptions & { budget?: number } = {},
  ) {
    return this.#post<Context>("/context", { question, budget }, signal);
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
      yield* readEvents(response, scope, this.#key);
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

  metrics(options?: PageOptions) {
    return this.#page<Metric>("/ontology/metrics", options);
  }

  rules(options?: PageOptions) {
    return this.#page<Rule>("/ontology/rules", options);
  }

  /** The models in effect for this workspace. Keys are never returned. */
  models({ signal }: RequestOptions = {}) {
    return this.#json<ModelSettings>("/settings/models", { signal });
  }

  /**
   * Connect a provider key and choose models for this workspace. Keys are
   * stored encrypted on the server. Omit `apiKey` to keep the stored one.
   */
  configureModels(
    { chat, embedding }: { chat?: ChatSettings; embedding?: EmbeddingSettings },
    { signal }: RequestOptions = {},
  ) {
    const section = (settings?: ChatSettings | EmbeddingSettings) =>
      settings &&
      compact({
        provider: settings.provider,
        model: settings.model,
        api_key: settings.apiKey,
        base_url: settings.baseURL,
        effort: "effort" in settings ? settings.effort : undefined,
        dimensions: "dimensions" in settings ? settings.dimensions : undefined,
      });
    return this.#put<ModelSettings>(
      "/settings/models",
      compact({ chat: section(chat), embedding: section(embedding) }),
      signal,
    );
  }

  /** Forget this workspace's model settings and use the server defaults. */
  async resetModels({ signal }: RequestOptions = {}) {
    await this.#remove("/settings/models", signal);
  }

  /**
   * Model ids a provider offers to a key.
   *
   * Without `provider`, lists the models of the provider this workspace
   * already uses. With `provider` (and usually `apiKey`), checks that key and
   * lists its models without storing anything: call this first, then save the
   * choice with `configureModels`.
   */
  availableModels({
    provider,
    apiKey,
    baseURL,
    signal,
  }: {
    provider?: ChatProvider;
    apiKey?: string;
    baseURL?: string;
  } & RequestOptions = {}) {
    if (provider === undefined) {
      if (apiKey !== undefined || baseURL !== undefined)
        throw new AnchorError("Pass provider together with apiKey or baseURL");
      return this.#json<AvailableModels>("/settings/models/available", {
        signal,
      });
    }
    return this.#post<AvailableModels>(
      "/settings/models/available",
      compact({ provider, api_key: apiKey, base_url: baseURL }),
      signal,
    );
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
