#!/usr/bin/env node
import { parseArgs } from "node:util";
import { AnchorError, diff } from "./index.js";

const usage = "Usage: anchor-diff A B [--check] [--json]";
try {
  const { positionals, values } = parseArgs({
    allowPositionals: true,
    options: {
      check: { type: "boolean" },
      json: { type: "boolean" },
      help: { type: "boolean", short: "h" },
    },
  });
  const [a, b] = positionals;
  if (values.help) {
    console.log(usage);
  } else {
    if (!a || !b || positionals.length !== 2) throw new AnchorError(usage);
    const result = await diff(a, b);
    console.log(JSON.stringify(result, null, values.json ? 0 : 2));
    if (values.check && result.risky) process.exitCode = 2;
  }
} catch (error) {
  console.error(
    error instanceof AnchorError
      ? error.message
      : `Check input files and arguments. ${usage}`,
  );
  process.exitCode = 1;
}
