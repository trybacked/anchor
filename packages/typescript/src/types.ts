export interface RequestOptions {
  signal?: AbortSignal;
}

export interface PageOptions extends RequestOptions {
  skip?: number;
  limit?: number;
}

export interface Page<T> {
  items: T[];
  total: number;
  skip: number;
  limit: number;
}

type Fields = Record<string, unknown>;

export interface Source {
  id: string;
  kind: string;
  host: string;
  port: number;
  database: string;
  status: string;
}

/** An uploaded file the engine learns definitions, metrics and rules from. */
export interface Document {
  id: string;
  name: string;
  media_type: string;
  bytes: number;
  sha256: string;
  pages: number | null;
  created_at: string;
}

export interface UploadOptions extends RequestOptions {
  /** File name. Required for bytes; defaults to the base name of a path. */
  name?: string;
  /** Only needed when the name has no recognized extension. */
  mediaType?: string;
}

export type BuildMode = "auto" | "llm" | "deterministic";

export interface BuildOptions extends RequestOptions {
  /** A registered source. Omit to build from documents alone. */
  sourceId?: string;
  /** Omit to use every uploaded document. An empty array uses none. */
  documentIds?: string[];
  /** auto uses the configured model, or heuristics when there is none. */
  mode?: BuildMode;
  /** Business context for the model, for example the industry or the currency. */
  instructions?: string;
  /** Language for names and definitions. */
  language?: string;
  idempotencyKey?: string;
}

export interface Build {
  id: string;
  source_id: string | null;
  status:
    | "queued"
    | "ingesting"
    | "compiling"
    | "validating"
    | "ready"
    | "failed"
    | "cancelled";
  error: string | null;
  digest: string | null;
  /** The mode that ran. Null until the worker starts. */
  mode?: "deterministic" | "llm" | null;
  document_ids?: string[];
  progress?: {
    stage: string;
    step: string;
    completed: number;
    total: number;
  } | null;
  usage?: {
    requests: number;
    input_tokens: number;
    output_tokens: number;
  } | null;
  warnings?: string[];
  created_at?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
}

export interface WaitOptions extends RequestOptions {
  timeoutMs?: number;
  pollIntervalMs?: number;
}

export type BuildHandle = Build & {
  wait(options?: WaitOptions): Promise<Build>;
};

/** A verbatim passage of a document that supports a definition. */
export interface Evidence {
  source: string;
  quote: string;
  page?: number | null;
  section?: string | null;
  verified?: boolean;
}

export interface Attribute extends Fields {
  id: string;
  name: string;
  description?: string;
  table: string;
  column: string;
  role?: string;
  unit?: string | null;
}

export interface Metric extends Fields {
  id: string;
  name: string;
  /** Acronyms and other names it goes by. */
  synonyms?: string[];
  description?: string;
  term?: string | null;
  /** How the business states the calculation. */
  formula?: string | null;
  /** A read-only query returning the metric as a single value. */
  sql?: string | null;
  tables?: string[];
  unit?: string | null;
  /** The part of the organization where it holds. Null is all of it. */
  domain?: string | null;
  /** True only when the SQL compiled against the source. */
  verified?: boolean;
  evidence?: Evidence[];
  origin?: string;
}

export interface Term extends Fields {
  id: string;
  name: string;
  kind?: string;
  description?: string;
  synonyms?: string[];
  tables?: string[];
  attributes?: Attribute[];
  domain?: string | null;
  evidence?: Evidence[];
  origin?: string;
  metrics?: Metric[];
  /** Relative rank, set on search results only. */
  score?: number | null;
}

export interface Relationship extends Fields {
  id: string;
  name: string;
  description?: string;
  from_term: string;
  to_term: string;
  cardinality: string;
  foreign_keys?: string[];
  through?: string | null;
  evidence?: Evidence[];
  origin?: string;
}

export interface Rule extends Fields {
  id: string;
  statement: string;
  terms?: string[];
  domain?: string | null;
  /** Holds for every figure about its data, even when a question does not mention it. */
  always?: boolean;
  evidence?: Evidence[];
  /** Id of the rule that replaces this one, when a newer document says so. */
  superseded_by?: string | null;
}

/** What the ontology says about a question. */
export interface Context extends Fields {
  /** Ready to show to a model. */
  text: string;
  terms: string[];
  metrics: string[];
  rules: string[];
  tables: string[];
  passages: string[];
  /** Parts of the organization the question names. Nothing from the others is shown. */
  domains: string[];
  /** Terms and metrics the question mentions, as `term:<id>` or `metric:<id>`. */
  named: string[];
  /** Words of the question found nowhere: the organization has not defined them. */
  unknown: string[];
  /** Whether something relevant was left out to respect the budget. */
  truncated: boolean;
  build_id: string;
}

/** The ontology at a glance. */
export interface Overview extends Fields {
  /** Ready to show to a model. */
  text: string;
  /** Whether the text holds the whole ontology. If not, it is a map of it. */
  complete: boolean;
  build_id: string;
}

/** The published document: `format` is `anchor.ontology/v1`. */
export interface Ontology extends Fields {
  format: string;
  terms?: Term[];
  relationships?: Relationship[];
  metrics?: Metric[];
  rules?: Rule[];
}

export interface Answer {
  answer: string;
  sql: string | null;
  columns?: string[];
  rows: unknown[];
  terms: string[];
  sources: string[];
  metadata: Fields;
}

export type StreamEvent =
  | { type: "progress"; stage: string }
  | ({ type: "result" } & Answer);

export type ChatProvider = "openai" | "anthropic" | "openai-compatible";

export interface ChatSettings {
  provider: ChatProvider;
  model: string;
  /** Omit to keep the key already stored for the same provider and endpoint. */
  apiKey?: string;
  baseURL?: string;
  effort?: string;
}

export interface EmbeddingSettings {
  provider?: "openai" | "openai-compatible";
  model: string;
  /** Omit to keep the stored key, or to reuse the chat key of the same provider. */
  apiKey?: string;
  baseURL?: string;
  dimensions?: number;
}

/** The models a workspace uses. Keys are never returned. */
export interface ModelSettings {
  chat:
    | (Fields & { provider: string; model: string; api_key_set: boolean })
    | null;
  embedding:
    | (Fields & { provider: string; model: string; api_key_set: boolean })
    | null;
  /** workspace: stored through the API. server: operator defaults. none: no model. */
  source: "workspace" | "server" | "none";
}

export interface AvailableModels {
  provider: string;
  models: { id: string; name: string | null }[];
}
