import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import {
  chmod,
  lstat,
  mkdir,
  mkdtemp,
  open,
  rename,
  rmdir,
  unlink,
  writeFile,
} from "node:fs/promises";
import { basename, join, resolve } from "node:path";
import { promisify } from "node:util";
import { AnchorError } from "./errors.js";
import { compare, type Model, maxSize, model } from "./model.js";

export { maxSize };

/**
 * A scope names what a snapshot belongs to, for example a workspace or an
 * environment. Snapshots of different scopes are never compared.
 */
export function checkScope(scope: string) {
  if (typeof scope !== "string" || !scope.trim() || scope !== scope.trim())
    throw new AnchorError("Explicit snapshot scope required");
}

const hash = (bytes: Buffer) =>
  createHash("sha256").update(bytes).digest("hex");

async function read(path: string) {
  if (!(await lstat(path)).isFile())
    throw new AnchorError("Expected regular file");
  const file = await open(path, "r");
  try {
    const { size } = await file.stat();
    if (size > maxSize) throw new AnchorError("Export too large");
    const bytes = Buffer.alloc(size);
    const result = await file.read(bytes);
    if (result.bytesRead !== size) throw new AnchorError("Incomplete read");
    return bytes;
  } finally {
    await file.close();
  }
}

async function load(path: string): Promise<Model & { scope?: string }> {
  if (!(await lstat(path)).isDirectory()) return model(await read(path));
  const bytes = await read(join(path, "ontology.yaml"));
  const meta = JSON.parse((await read(join(path, "metadata.json"))).toString());
  if (hash(bytes) !== meta.digest || basename(resolve(path)) !== meta.digest)
    throw new AnchorError("Snapshot integrity check failed");
  checkScope(meta.scope);
  return { ...model(bytes), scope: meta.scope };
}

async function restrictWindowsAccess(stage: string) {
  // Node's Windows mode flags only control the read-only attribute.
  const run = promisify(execFile);
  const system = join(process.env.SystemRoot ?? "C:\\Windows", "System32");
  const { stdout } = await run(join(system, "whoami.exe"), [
    "/user",
    "/fo",
    "csv",
    "/nh",
  ]);
  const sid = stdout.match(/\bS-1-\d+(?:-\d+)+\b/)?.[0];
  if (!sid) throw new AnchorError("Cannot identify snapshot owner");
  await run(join(system, "icacls.exe"), [
    resolve(stage),
    "/inheritance:r",
    "/grant:r",
    `*${sid}:(OI)(CI)F`,
  ]);
}

/**
 * Store an exported ontology under its SHA-256. A snapshot is immutable: saving
 * the same bytes again returns the existing one, and a changed file fails the
 * integrity check instead of being overwritten.
 */
export async function saveSnapshot(
  bytes: Buffer,
  scope: string,
  directory = ".anchor",
) {
  checkScope(scope);
  const original = Buffer.from(bytes);
  model(original);
  const digest = hash(original);
  const path = join(directory, digest);
  await mkdir(directory, { recursive: true, mode: 0o700 });
  const stat = await lstat(directory);
  if (
    !stat.isDirectory() ||
    (process.platform !== "win32" && stat.mode & 0o077)
  )
    throw new AnchorError("Use a private snapshot directory (0700)");
  const stage = await mkdtemp(join(directory, ".pending-"));
  const files = [join(stage, "ontology.yaml"), join(stage, "metadata.json")];
  let published = false;
  try {
    if (process.platform === "win32") await restrictWindowsAccess(stage);
    await writeFile(join(stage, "ontology.yaml"), original, {
      mode: 0o400,
      flag: "wx",
    });
    await writeFile(
      join(stage, "metadata.json"),
      JSON.stringify({ scope, digest }),
      { mode: 0o400, flag: "wx" },
    );
    try {
      await rename(stage, path);
      published = true;
    } catch (error) {
      if (
        !["EEXIST", "ENOTEMPTY", "EPERM", "EACCES"].includes(
          (error as NodeJS.ErrnoException).code ?? "",
        )
      )
        throw error;
      if (
        !(await lstat(path)).isDirectory() ||
        (await load(path)).scope !== scope
      )
        throw new AnchorError("Snapshot conflict");
    }
  } finally {
    if (!published) {
      for (const file of files) {
        if (process.platform === "win32")
          await chmod(file, 0o600).catch(() => {});
        await unlink(file).catch(() => {});
      }
      await rmdir(stage);
    }
  }
  return { scope, digest, path };
}

export async function snapshotFile(
  path: string,
  scope: string,
  directory?: string,
) {
  checkScope(scope);
  return saveSnapshot(await read(path), scope, directory);
}

/** Compare two exports. Each side is a YAML file or a snapshot directory. */
export async function diff(a: string, b: string) {
  const [before, after] = [await load(a), await load(b)];
  if (
    before.scope !== undefined &&
    after.scope !== undefined &&
    before.scope !== after.scope
  )
    throw new AnchorError("Cannot compare snapshots of different scopes");
  return compare(before, after);
}
