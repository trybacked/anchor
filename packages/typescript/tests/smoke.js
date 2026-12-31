// Installs the packed tarball into a clean project and compiles every TypeScript
// example of the documentation in strict mode. Adapted from the Anchor preview.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import manifest from "../package.json" with { type: "json" };

const { devDependencies } = manifest;
const cwd = mkdtempSync(join(tmpdir(), "anchor consumer-"));
const env = { ...process.env };
for (const key of Object.keys(env))
  if (key.startsWith("ANCHOR_")) delete env[key];

function pnpm(args, status = 0, dir = cwd) {
  const cli = process.env.npm_execpath;
  const standalone = cli.endsWith(".exe");
  const run = spawnSync(
    standalone ? cli : process.execPath,
    standalone ? args : [cli, ...args],
    { cwd: dir, env, encoding: "utf8" },
  );
  assert.equal(run.status, status, run.stderr || run.stdout);
  return run.stdout;
}

try {
  pnpm(["pack", "--pack-destination", cwd], 0, process.cwd());
  writeFileSync(join(cwd, "package.json"), '{"private":true,"type":"module"}');
  pnpm([
    "add",
    "--prefer-offline",
    "--ignore-scripts",
    `./trybacked-anchor-${manifest.version}.tgz`,
    `typescript@${devDependencies.typescript}`,
    `@types/node@${devDependencies["@types/node"]}`,
  ]);
  const installed = join(cwd, "node_modules", manifest.name);
  for (const file of ["CHANGELOG.md", "LICENSE", "NOTICE", manifest.types])
    assert.ok(readFileSync(join(installed, file)).length);
  const base = "node_modules/@trybacked/anchor/examples";
  const a = `${base}/net.yaml`;
  const b = `${base}/regression.yaml`;
  const check = (file, status) =>
    pnpm(["exec", "anchor-diff", a, file, "--check"], status);
  assert.equal(JSON.parse(check(a, 0)).risky, false);
  assert.match(check(b, 2), /sql-changed/);
  check("missing.yaml", 1);
  const snippets = [
    new URL("../../../README.md", import.meta.url),
    new URL("../../../docs/cloud.md", import.meta.url),
    new URL("../../../docs/typescript.md", import.meta.url),
    join(installed, "README.md"),
  ].flatMap((file) => {
    const readme = readFileSync(file, "utf8");
    const blocks = [
      ...readme.matchAll(/```(?:ts|typescript)\r?\n([\s\S]*?)```/g),
    ];
    assert.ok(blocks.length, "Missing TypeScript README example");
    return blocks;
  });
  const examples = snippets.map(([, code], index) => {
    const name = `readme-${index}.ts`;
    writeFileSync(join(cwd, name), code);
    return name;
  });
  writeFileSync(
    join(cwd, "quickstart.ts"),
    readFileSync("examples/quickstart.ts"),
  );
  writeFileSync(
    join(cwd, "index.ts"),
    `
    import Anchor, { Anchor as NamedAnchor, diff, type Build } from "@trybacked/anchor";
    if (Anchor !== NamedAnchor) throw new Error("Inconsistent Anchor exports");
    async function workflow(client: Anchor, url: string) {
      const source = await client.connect({ url });
      const document = await client.upload(new Uint8Array([35]), { name: "notes.md" });
      const build: Build = await client
        .build({ sourceId: source.id, documentIds: [document.id], mode: "auto" })
        .wait();
      const bytes: Buffer = await client.export(build.digest ?? undefined);
      for await (const event of client.stream("Revenue?"))
        if (event.type === "result") console.log(event.answer);
      return bytes;
    }
    if (!(await diff("${a}", "${b}")).risky) process.exit(1);
  `,
  );
  pnpm([
    "exec",
    "tsc",
    "--strict",
    "--module",
    "NodeNext",
    "--target",
    "ES2023",
    "index.ts",
    "quickstart.ts",
    ...examples,
  ]);
  pnpm(["exec", "node", "index.js"]);
  console.log("Tarball install, CLI, strict TypeScript and ESM passed");
} finally {
  rmSync(cwd, { recursive: true, force: true });
}
