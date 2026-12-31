import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import {
  chmod,
  mkdtemp,
  readdir,
  readFile,
  stat,
  writeFile,
} from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import test from "node:test";
import { parse, stringify } from "yaml";
import { diff, snapshotFile } from "../dist/index.js";
import { compare, model } from "../dist/model.js";

const a = "examples/net.yaml",
  b = "examples/regression.yaml";
const raw = await readFile(a);
const original = model(raw);

function modify(edit) {
  const doc = parse(raw.toString());
  edit(doc, doc.catalog.tables[0]);
  return model(Buffer.from(stringify(doc)));
}
const changed = (edit) => compare(original, modify(edit)).changes;
const has = (changes, expected) =>
  changes.some((change) =>
    Object.entries(expected).every(([field, value]) => change[field] === value),
  );

test("independent numeric SQL oracle on synthetic rows only", async () => {
  const db = new DatabaseSync(":memory:");
  try {
    db.exec("ATTACH DATABASE ':memory:' AS public");
    db.exec(await readFile("examples/demo.sql", "utf8"));
    const reference = db
      .prepare(await readFile("examples/reference.sql", "utf8"))
      .get().net_eur;
    assert.equal(reference, 140);
    for (const [file, expected] of [
      [a, 140],
      [b, 160],
    ]) {
      const doc = parse(await readFile(file, "utf8"));
      assert.equal(db.prepare(doc.metrics[0].sql).get().value, expected);
    }
  } finally {
    db.close();
  }
});

test("the example cites a document that really says so", async () => {
  const policy = await readFile("examples/revenue-policy.md");
  const doc = parse(raw.toString());
  const source = doc.sources.find((item) => item.kind === "document");
  assert.equal(
    source.sha256,
    createHash("sha256").update(policy).digest("hex"),
  );
  for (const { evidence } of [...doc.metrics, ...doc.rules])
    for (const { quote } of evidence) assert.ok(policy.includes(quote), quote);
});

test("stable SQL diff without SQL disclosure", async () => {
  const changes = await diff(a, b);
  assert.deepEqual(await diff(a, b), changes);
  assert.deepEqual(changes, {
    risky: true,
    changes: [
      {
        kind: "metric",
        id: "net_revenue",
        field: "sql",
        change: "sql-changed",
      },
    ],
  });
  assert.doesNotMatch(JSON.stringify(changes), /SELECT/);
  assert.equal((await diff(a, a)).risky, false);
});

test("a rebuild that changes nothing about the business is not risky", () => {
  const rebuilt = modify((doc, table) => {
    doc.generated_at = "2027-01-01T00:00:00Z";
    doc.generator = { engine: "9.9.9", mode: "deterministic" };
    table.rows = 4_000_000;
    table.columns[1].profile = { distinct: 3, examples: ["completed"] };
    table.columns.reverse();
    doc.terms[0].attributes.reverse();
  });
  assert.deepEqual(compare(original, rebuilt), { risky: false, changes: [] });
});

test("every kind of change is classified and unknown fields are kept", () => {
  const changes = changed((doc, table) => {
    doc.future = true;
    table.columns.pop();
    doc.terms[0].description = "Something else entirely.";
    doc.terms[0].synonyms = ["Purchase"];
    doc.terms[0].tables.push("public.missing");
    doc.metrics[0].verified = false;
    doc.metrics[0].evidence[0].source = "doc.missing";
    doc.rules[0].statement = "All orders count toward revenue.";
    doc.rules.push({
      id: "new_rule",
      statement: "Refunds are never negative.",
    });
    doc.relationships.push({
      id: "order__order",
      name: "follows",
      from_term: "order",
      to_term: "customer",
      cardinality: "many_to_one",
      foreign_keys: ["public.orders.customer_id"],
      through: "public.links",
    });
  });
  for (const expected of [
    { kind: "ontology", field: "future", change: "unclassified" },
    { kind: "column", id: "public.orders.refund", change: "removed" },
    { kind: "attribute", id: "order.refund", change: "missing-reference" },
    { kind: "term", field: "description", change: "definition-changed" },
    { kind: "term", field: "synonyms", change: "unclassified" },
    { kind: "term", field: "tables", change: "relationship-changed" },
    { kind: "term", reference: "public.missing", change: "missing-reference" },
    { kind: "metric", id: "net_revenue", change: "unverified" },
    { kind: "metric", field: "verified", change: "unclassified" },
    { kind: "metric", reference: "doc.missing", change: "missing-reference" },
    { kind: "rule", field: "statement", change: "definition-changed" },
    { kind: "rule", id: "new_rule", change: "added" },
    { kind: "relationship", id: "order__order", change: "added" },
    {
      kind: "relationship",
      reference: "customer",
      change: "missing-reference",
    },
    {
      kind: "relationship",
      field: "foreign_keys",
      change: "missing-reference",
    },
    { kind: "relationship", field: "through", change: "missing-reference" },
  ])
    assert.ok(has(changes, expected), JSON.stringify(expected));
  assert.doesNotMatch(JSON.stringify(changes), /Something else|All orders/);

  const keys = changed((doc) => {
    // The canonical form omits empty lists inside the catalog.
    doc.catalog.foreign_keys = [
      {
        id: "public.orders.status",
        table: "public.orders",
        columns: ["status"],
        references: "public.statuses",
        referenced_columns: ["code"],
      },
    ];
  });
  assert.ok(has(keys, { kind: "foreign_key", change: "added" }));
  assert.ok(has(keys, { field: "references", reference: "public.statuses" }));
  assert.ok(
    has(keys, {
      field: "referenced_columns",
      reference: "public.statuses.code",
    }),
  );
});

test("reject other formats, ambiguous IDs, aliases, excessive size and incomplete documents", () => {
  for (const text of [
    "{}",
    "a: 1\na: 2",
    `${raw}\na: &a [1]\nb: *a`,
    `${raw}\na: !unknown hello`,
    "data_layer: {}\nsemantic_layer: {}",
    "x".repeat(8388609),
  ])
    assert.throws(() => model(Buffer.from(text)));
  assert.throws(
    () => modify((doc) => doc.terms.push(structuredClone(doc.terms[0]))),
    /Duplicate/,
  );
  assert.throws(
    () =>
      modify((_, table) => table.columns.push({ name: "id", type: "text" })),
    /Duplicate/,
  );
  assert.throws(
    () =>
      modify((doc) => {
        doc.format = "anchor.ontology/v2";
      }),
    /anchor\.ontology\/v1/,
  );
  for (const edit of [
    (doc) => delete doc.metrics[0].id,
    (doc) => {
      delete doc.metrics[0].sql;
      delete doc.metrics[0].formula;
    },
    (doc) => delete doc.rules[0].statement,
    (_, table) => delete table.columns,
  ])
    assert.throws(() => modify(edit), /Invalid or incomplete/);
});

test("atomic concurrent A → B → A → C, immutable bytes and tamper detection", async () => {
  const directory = await mkdtemp(join(tmpdir(), "archive-"));
  const save = (file) => snapshotFile(file, "demo", directory);
  const copies = await Promise.all(Array.from({ length: 12 }, () => save(a)));
  const first = copies[0];
  assert.ok(
    copies.every(
      (c) => c.digest === createHash("sha256").update(raw).digest("hex"),
    ),
  );
  const second = await save(b);
  assert.deepEqual(await save(a), first);
  const c = join(directory, "input.yaml");
  await writeFile(c, `${raw}\nfuture: true`);
  const third = await save(c);
  assert.notEqual(third.digest, second.digest);
  assert.equal((await readdir(directory)).length, 4);
  assert.deepEqual(
    await readFile(join(second.path, "ontology.yaml")),
    await readFile(b),
  );
  assert.deepEqual(await diff(first.path, second.path), await diff(a, b));
  assert.deepEqual(await diff(a, second.path), await diff(a, b));

  // The same bytes cannot be claimed by another scope, and scopes never mix.
  await assert.rejects(snapshotFile(a, "other", directory), /conflict/);
  const elsewhere = await mkdtemp(join(tmpdir(), "archive-"));
  const foreign = await snapshotFile(b, "other", elsewhere);
  await assert.rejects(diff(first.path, foreign.path), /scopes/);
  for (const scope of ["", " demo", undefined])
    await assert.rejects(snapshotFile(a, scope, directory), /scope/);

  const file = join(first.path, "ontology.yaml");
  if (process.platform !== "win32")
    assert.equal((await stat(file)).mode & 0o777, 0o400);
  await chmod(file, 0o600);
  await writeFile(file, "bad");
  await assert.rejects(diff(first.path, second.path), /integrity/);
  await assert.rejects(save(a), /integrity/);
  assert.equal(await readFile(file, "utf8"), "bad");
  assert.deepEqual(await readFile(a), raw);
});
