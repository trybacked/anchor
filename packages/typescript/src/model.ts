import { isDeepStrictEqual } from "node:util";
import { isAlias, parseDocument, visit } from "yaml";
import { AnchorError } from "./errors.js";

/** The document format this module reads. */
export const FORMAT = "anchor.ontology/v1";
export const maxSize = 8 * 1024 * 1024;

type Fields = Record<string, unknown>;
type Entry = { kind: string; id: string; fields: Fields };

export type Change =
  /** An entry exists only in the newer document. */
  | "added"
  /** An entry exists only in the older document. */
  | "removed"
  /** The query behind a metric is different. The SQL itself is never reported. */
  | "sql-changed"
  /** A description, formula or rule statement reads differently. */
  | "definition-changed"
  /** An entry points at different tables, columns, terms or keys. */
  | "relationship-changed"
  /** A metric carries SQL that did not compile against its source. */
  | "unverified"
  /** An entry refers to something the document does not contain. */
  | "missing-reference"
  /** Any other field, including fields this version does not know. */
  | "unclassified";

export interface Finding {
  change: Change;
  kind: string;
  id: string;
  field?: string;
  reference?: string;
}

export interface Model {
  entries: Map<string, Entry>;
  findings: Finding[];
}

/**
 * Fields that describe a build or the data at build time, not what the data
 * means. They differ between two builds of an unchanged business and are
 * left out of comparisons.
 */
const provenance = ["generated_at", "generator"];
const statistics: Record<string, string[]> = {
  table: ["rows"],
  column: ["profile"],
  foreign_key: ["confidence"],
};

const definitions = new Set(["description", "formula", "statement"]);
const references = new Set([
  "cardinality",
  "column",
  "columns",
  "foreign_keys",
  "from_term",
  "primary_key",
  "referenced_columns",
  "references",
  "schema",
  "source",
  "table",
  "tables",
  "term",
  "terms",
  "through",
  "to_term",
]);

function invalid(): never {
  throw new AnchorError("Invalid or incomplete ontology document");
}
function object(value: unknown): Fields {
  if (!value || typeof value !== "object" || Array.isArray(value)) invalid();
  return value as Fields;
}
function list(value: unknown): unknown[] {
  return Array.isArray(value) ? value : invalid();
}
function id(value: unknown): string {
  return typeof value === "string" && value.trim() ? value : invalid();
}

function parse(bytes: Buffer) {
  if (bytes.length > maxSize) throw new AnchorError("Export too large");
  try {
    const doc = parseDocument(
      new TextDecoder("utf8", { fatal: true }).decode(bytes),
      { schema: "core", stringKeys: true },
    );
    if (doc.errors.length || doc.warnings.length) invalid();
    visit(doc, (_key, node, path) => {
      if (isAlias(node) || path.length > 64) invalid();
    });
    return object(doc.toJS({ maxAliasCount: 0 }));
  } catch {
    throw new AnchorError(
      "Invalid YAML, duplicate keys, excessive nesting or aliases",
    );
  }
}

/**
 * Index an exported ontology by entry, and list what is wrong with it on its
 * own: references that point nowhere and metrics whose SQL never compiled.
 */
export function model(bytes: Buffer): Model {
  const {
    format,
    sources = [],
    catalog = {},
    terms = [],
    relationships = [],
    metrics = [],
    rules = [],
    ...root
  } = parse(bytes);
  if (format !== FORMAT)
    throw new AnchorError(`Expected an ${FORMAT} document`);
  const { tables = [], foreign_keys = [], ...physical } = object(catalog);

  const entries = new Map<string, Entry>();
  const findings: Finding[] = [];
  const key = (kind: string, name: string) => JSON.stringify([kind, name]);

  function add(kind: string, fields: Fields, name = id(fields.id)) {
    const k = key(kind, name);
    if (entries.has(k))
      throw new AnchorError(`Duplicate or ambiguous ${kind} ID`);
    const kept = { ...fields };
    for (const field of statistics[kind] ?? []) delete kept[field];
    entries.set(k, { kind, id: name, fields: kept });
    return name;
  }
  function ref(
    kind: string,
    name: string,
    field: string,
    target: string,
    value: unknown,
  ) {
    const reference = id(value);
    if (!entries.has(key(target, reference)))
      findings.push({
        change: "missing-reference",
        kind,
        id: name,
        field,
        reference,
      });
  }
  function refs(
    kind: string,
    name: string,
    field: string,
    target: string,
    values: unknown,
  ) {
    for (const value of list(values ?? []))
      ref(kind, name, field, target, value);
  }
  function evidence(kind: string, name: string, values: unknown) {
    for (const item of list(values ?? []))
      ref(kind, name, "evidence", "source", object(item).source);
  }
  function child(fields: Fields, parent: string, value: string) {
    if (Object.hasOwn(fields, parent))
      throw new AnchorError("Ambiguous parent field");
    return { ...fields, [parent]: value };
  }

  for (const field of provenance) delete root[field];
  add("ontology", root, "ontology");
  add("catalog", physical, "catalog");
  for (const source of list(sources)) add("source", object(source));

  const column = (table: unknown, name: unknown) => `${id(table)}.${id(name)}`;
  for (const value of list(tables)) {
    const { columns, ...table } = object(value);
    const tableId = add("table", table);
    ref("table", tableId, "source", "source", table.source);
    for (const item of list(columns)) {
      const fields = object(item);
      add(
        "column",
        child(fields, "table", tableId),
        column(tableId, fields.name),
      );
    }
    for (const name of list(table.primary_key ?? []))
      ref("table", tableId, "primary_key", "column", column(tableId, name));
  }

  for (const value of list(foreign_keys)) {
    const fk = object(value);
    const name = add("foreign_key", fk);
    for (const [side, columns] of [
      ["table", "columns"],
      ["references", "referenced_columns"],
    ] as const) {
      ref("foreign_key", name, side, "table", fk[side]);
      for (const item of list(fk[columns]))
        ref("foreign_key", name, columns, "column", column(fk[side], item));
    }
  }

  for (const value of list(terms)) {
    const { attributes = [], ...term } = object(value);
    const termId = add("term", term);
    refs("term", termId, "tables", "table", term.tables);
    evidence("term", termId, term.evidence);
    for (const item of list(attributes)) {
      const attribute = object(item);
      const name = add("attribute", child(attribute, "term", termId));
      ref(
        "attribute",
        name,
        "column",
        "column",
        column(attribute.table, attribute.column),
      );
    }
  }

  for (const value of list(relationships)) {
    const relationship = object(value);
    const name = add("relationship", relationship);
    ref("relationship", name, "from_term", "term", relationship.from_term);
    ref("relationship", name, "to_term", "term", relationship.to_term);
    refs(
      "relationship",
      name,
      "foreign_keys",
      "foreign_key",
      relationship.foreign_keys,
    );
    if (relationship.through != null)
      ref("relationship", name, "through", "table", relationship.through);
    evidence("relationship", name, relationship.evidence);
  }

  for (const value of list(metrics)) {
    const metric = object(value);
    const name = add("metric", metric);
    if (metric.sql == null && metric.formula == null) invalid();
    if (metric.sql != null && metric.verified !== true)
      findings.push({ change: "unverified", kind: "metric", id: name });
    if (metric.term != null) ref("metric", name, "term", "term", metric.term);
    refs("metric", name, "tables", "table", metric.tables);
    evidence("metric", name, metric.evidence);
  }

  for (const value of list(rules)) {
    const rule = object(value);
    const name = add("rule", rule);
    id(rule.statement);
    refs("rule", name, "terms", "term", rule.terms);
    evidence("rule", name, rule.evidence);
  }

  return { entries, findings };
}

function classify(field: string): Change {
  if (field === "sql") return "sql-changed";
  if (definitions.has(field)) return "definition-changed";
  return references.has(field) ? "relationship-changed" : "unclassified";
}

/**
 * What changed from `a` to `b`, plus everything wrong with `b` on its own.
 * Findings name entries and fields. They never carry values, so a diff can be
 * posted to a pull request without disclosing SQL, definitions or data.
 */
export function compare(a: Model, b: Model) {
  const changes: Finding[] = [...b.findings];
  for (const k of new Set([...a.entries.keys(), ...b.entries.keys()])) {
    const before = a.entries.get(k);
    const after = b.entries.get(k);
    const entry = before ?? after;
    if (!entry) continue;
    const { kind, id } = entry;
    if (!before || !after) {
      changes.push({ kind, id, change: before ? "removed" : "added" });
      continue;
    }
    for (const field of new Set([
      ...Object.keys(before.fields),
      ...Object.keys(after.fields),
    ])) {
      if (!isDeepStrictEqual(before.fields[field], after.fields[field]))
        changes.push({ kind, id, field, change: classify(field) });
    }
  }
  changes.sort((x, y) =>
    Buffer.compare(
      Buffer.from(JSON.stringify(x)),
      Buffer.from(JSON.stringify(y)),
    ),
  );
  return { risky: changes.length > 0, changes };
}
