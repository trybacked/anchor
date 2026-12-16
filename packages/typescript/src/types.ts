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

export interface Source {
  id: string;
  host: string;
  port: number;
  database: string;
  status: string;
}

export interface Build {
  id: string;
  source_id: string;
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
}

export interface WaitOptions extends RequestOptions {
  timeoutMs?: number;
  pollIntervalMs?: number;
}

export type BuildHandle = Build & {
  wait(options?: WaitOptions): Promise<Build>;
};

type Fields = Record<string, unknown>;
export interface Term extends Fields {
  id: string;
  name: string;
  description: string;
  represents: string[];
  columns_attributes: Fields[];
  metrics: Fields[];
  generation_status: string;
}

export interface Ontology extends Fields {
  data_layer: Fields;
  semantic_layer: Fields;
}

export interface Relationship extends Fields {
  kind: string;
}

export interface Answer {
  answer: string;
  sql: string | null;
  rows: unknown;
  terms: unknown[];
  sources: unknown[];
  metadata: Fields;
}

export type StreamEvent =
  | { type: "progress"; stage: string }
  | ({ type: "result" } & Answer);
