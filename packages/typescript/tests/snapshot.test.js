import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import {
  chmod,
  mkdtemp,
  readFile,
  readdir,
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
  edit(
    doc,
    doc.semantic_layer,
    doc.data_layer.databases[0].schemas[0].tables[0],
  );
  return model(Buffer.from(stringify(doc)));
}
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
      const { sql } = doc.semantic_layer.sql_attributes.manual[0];
      assert.equal(db.prepare(sql).get().eur, expected);
    }
  } finally {
    db.close();
  }
});
test("stable SQL diff without SQL disclosure", async () => {
  const changes = await diff(a, b);
  assert.deepEqual(await diff(a, b), changes);
  assert.ok(
    changes.changes.some(
      (c) => c.change === "sql-changed" && c.id === "net_eur",
    ),
  );
  assert.doesNotMatch(JSON.stringify(changes), /SELECT/);
  assert.equal((await diff(a, a)).risky, false);
});
test("stable IDs, ordered references and unknown fields", () => {
  assert.equal(
    compare(
      original,
      modify((_, __, t) => t.columns.reverse()),
    ).risky,
    false,
  );
  const after = modify((doc, s, t) => {
    doc.future = true;
    t.columns.pop();
    s.terms[0].generation_status = "fallback";
    s.terms[0].represents.push("missing");
    s.sql_attributes.manual[0].sql_column_is.reverse();
    s.semantic_fks.push({
      column_attribute_id: "missing",
      column_id: "status",
    });
    s.sql_attributes.table.push({ id: "two", term_id: "revenue", sql: "test" });
  });
  const changes = compare(original, after).changes;
  for (const change of [
    "added",
    "removed",
    "fallback",
    "unclassified",
    "relationship-changed",
    "missing-reference",
  ])
    assert.ok(
      changes.some((item) => item.change === change),
      change,
    );
  assert.ok(
    changes.some(
      (c) => c.kind === "semantic_fk" && c.change === "missing-reference",
    ),
  );
  assert.ok(
    changes.some(
      (c) => c.field === "sql_column_is" && c.change === "relationship-changed",
    ),
  );
});
test("reject ambiguous IDs, aliases, excessive size, incomplete models and incompatible scopes", () => {
  for (const text of [
    "{}",
    "a: 1\na: 2",
    `${raw}\na: &a [1]\nb: *a`,
    `${raw}\na: !unknown hello`,
    "x".repeat(8388609),
  ])
    assert.throws(() => model(Buffer.from(text)));
  assert.throws(
    () => modify((_, s) => s.terms.push(structuredClone(s.terms[0]))),
    /Duplicate/,
  );
  assert.throws(
    () => modify((doc) => doc.data_layer.databases.push({ id: "other" })),
    /exactly/,
  );
  assert.throws(
    () =>
      compare(
        original,
        modify((doc) => {
          doc.data_layer.databases[0].id = "other";
        }),
      ),
    /scopes/,
  );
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
    await readFile(join(second.path, "model.yaml")),
    await readFile(b),
  );
  assert.deepEqual(await diff(first.path, second.path), await diff(a, b));
  const file = join(first.path, "model.yaml");
  if (process.platform !== "win32")
    assert.equal((await stat(file)).mode & 0o777, 0o400);
  await chmod(file, 0o600);
  await writeFile(file, "bad");
  await assert.rejects(diff(first.path, second.path), /integrity/);
  await assert.rejects(save(a), /integrity/);
  assert.equal(await readFile(file, "utf8"), "bad");
  assert.deepEqual(await readFile(a), raw);
});
