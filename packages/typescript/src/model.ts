import { isDeepStrictEqual } from "node:util";
import { isAlias, parseDocument, visit } from "yaml";
import { AnchorError } from "./stream.js";

export const maxSize = 8 * 1024 * 1024;
type Fields = Record<string, unknown>;
type Entry = { kind: string; id: string; fields: Fields };
type Finding = {
  change: string;
  kind: string;
  id: string;
  field?: string;
  reference?: string;
};

function invalid(): never {
  throw new AnchorError("Invalid or incomplete native model");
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

export function checkScope(database: string) {
  if (!database?.trim() || database !== database.trim())
    throw new AnchorError("Explicit database ID required");
}

export function model(bytes: Buffer, expected?: string) {
  const { data_layer, semantic_layer, ...root } = parse(bytes);
  const {
    databases,
    foreign_keys = [],
    joins = [],
    ...physical
  } = object(data_layer);
  const {
    terms,
    semantic_fks = [],
    sql_attributes,
    custom_analyses = [],
    ...semantic
  } = object(semantic_layer);
  if (list(databases).length !== 1)
    throw new AnchorError("Expected exactly one database");
  const { schemas, ...db } = object(list(databases)[0]);
  const database = id(db.id);
  checkScope(database);
  if (expected !== undefined && database !== expected)
    throw new AnchorError("Database scope mismatch");
  const entries = new Map<string, Entry>();
  const findings: Finding[] = [];
  const key = (kind: string, name: string) => JSON.stringify([kind, name]);
  function add(kind: string, fields: Fields, name = id(fields.id)) {
    const k = key(kind, name);
    if (entries.has(k))
      throw new AnchorError(`Duplicate or ambiguous ${kind} ID`);
    entries.set(k, { kind, id: name, fields });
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
  add("model", root, database);
  add("data_layer", physical, database);
  add("semantic_layer", semantic, database);
  add("database", db);
  function nested(fields: Fields, parent: string, value: string) {
    if (Object.hasOwn(fields, parent))
      throw new AnchorError("Ambiguous parent field");
    return { ...fields, [parent]: value };
  }
  const names = new Map<string, Set<string>>();
  for (const schema of list(schemas)) {
    const { tables, ...s } = object(schema);
    const schemaId = add("schema", s);
    for (const table of list(tables)) {
      const { columns, ...t } = object(table);
      const tableId = add("table", nested(t, "schemaId", schemaId));
      const cols = new Set<string>();
      names.set(tableId, cols);
      for (const column of list(columns)) {
        const c = object(column);
        add("column", nested(c, "tableId", tableId));
        if (c.name && cols.has(id(c.name)))
          throw new AnchorError("Ambiguous column name");
        if (c.name) cols.add(id(c.name));
      }
      for (const pk of list(t.pk ?? [])) {
        if (
          !cols.has(id(pk)) &&
          entries.get(key("column", id(pk)))?.fields.tableId !== tableId
        )
          findings.push({
            change: "missing-reference",
            kind: "table",
            id: tableId,
            field: "pk",
            reference: id(pk),
          });
      }
    }
  }
  for (const term of list(terms)) {
    const { columns_attributes = [], ...t } = object(term);
    const termId = add("term", t);
    if (t.generation_status === "fallback")
      findings.push({ change: "fallback", kind: "term", id: termId });
    else if (
      t.generation_status !== undefined &&
      t.generation_status !== "generated"
    )
      invalid();
    for (const table of list(t.represents ?? []))
      ref("term", termId, "represents", "table", table);
    for (const attr of list(columns_attributes)) {
      const c = object(attr);
      const name = add("attribute", nested(c, "termId", termId));
      ref("attribute", name, "column_id", "column", c.column_id);
    }
  }
  function edges(
    kind: string,
    values: unknown,
    from: string,
    to: string,
    left: string,
    right: string,
  ) {
    for (const value of list(values)) {
      const edge = object(value);
      const name = add(
        kind,
        edge,
        JSON.stringify([id(edge[from]), id(edge[to])]),
      );
      ref(kind, name, from, left, edge[from]);
      ref(kind, name, to, right, edge[to]);
      if (kind === "join")
        for (const pair of list(edge.join_columns ?? [])) {
          for (const side of ["source", "target"]) {
            const column = id(object(pair)[side]);
            if (!names.get(id(edge[`${side}_table_id`]))?.has(column))
              findings.push({
                change: "missing-reference",
                kind,
                id: name,
                field: side,
                reference: column,
              });
          }
        }
    }
  }
  edges("join", joins, "source_table_id", "target_table_id", "table", "table");
  edges(
    "foreign_key",
    foreign_keys,
    "source_column_id",
    "target_column_id",
    "column",
    "column",
  );
  edges(
    "semantic_fk",
    semantic_fks,
    "column_attribute_id",
    "column_id",
    "attribute",
    "column",
  );
  function sqlItems(kind: string, values: unknown, source?: string) {
    for (const value of list(values)) {
      const fields = object(value);
      const name = add(
        kind,
        source ? nested(fields, "sourceGroup", source) : fields,
      );
      id(fields.sql);
      if (source) ref(kind, name, "term_id", "term", fields.term_id);
      for (const col of list(fields.sql_column_is ?? []))
        ref(kind, name, "sql_column_is", "column", col);
    }
  }
  for (const [source, values] of Object.entries(object(sql_attributes))) {
    if (["manual", "table", "sql", "bridge_table"].includes(source))
      sqlItems("sql_attribute", values, source);
    else add("unknown_sql_group", { values }, id(source));
  }
  sqlItems("custom_analysis", custom_analyses);
  return { database, entries, findings };
}

export function compare(
  a: ReturnType<typeof model>,
  b: ReturnType<typeof model>,
) {
  if (a.database !== b.database)
    throw new AnchorError("Cannot compare different database scopes");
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
      if (isDeepStrictEqual(before.fields[field], after.fields[field]))
        continue;
      const change =
        field === "sql"
          ? "sql-changed"
          : ["semantic_fk", "foreign_key", "join"].includes(kind) ||
              [
                "represents",
                "column_id",
                "term_id",
                "sql_column_is",
                "schemaId",
                "tableId",
                "termId",
                "pk",
              ].includes(field)
            ? "relationship-changed"
            : "unclassified";
      changes.push({ kind, id, field, change });
    }
  }
  changes.sort((x, y) =>
    Buffer.compare(
      Buffer.from(JSON.stringify(x)),
      Buffer.from(JSON.stringify(y)),
    ),
  );
  return { database: b.database, risky: changes.length > 0, changes };
}
