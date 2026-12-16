import { AnchorError } from "./errors.js";

export interface Options {
  apiKey?: string;
  baseURL?: string;
  /** Alias for baseURL. */
  baseUrl?: string;
  timeoutMs?: number;
  signal?: AbortSignal;
  fetch?: typeof fetch;
}

const production = "https://api.backed.app";
const loopback = new Set(["localhost", "127.0.0.1", "[::1]"]);

function credentialKind(key: string) {
  if (typeof key !== "string" || !/^[!-~]+$/.test(key))
    throw new AnchorError("Missing or invalid ANCHOR_API_KEY");
  // Old random tokens can start with any of the new reserved prefixes.
  if (/^anchor_[A-Za-z0-9_-]{43}$/.test(key)) return "legacy";
  const match = /^anchor_(live|test|local)_[A-Za-z0-9_-]+$/.exec(key);
  if (match) return match[1];
  if (/^anchor_(?:(?:live|test|local)(?:_|$)|$)/i.test(key))
    throw new AnchorError("Invalid ANCHOR_API_KEY");
  return "legacy";
}

function origin(value: string) {
  // Check raw authority and path before URL normalizes escapes, aliases and dot segments.
  const match =
    typeof value === "string" &&
    /^https?:\/\/([a-z0-9.-]+|\[[a-f0-9:]+\])(?::\d{1,5})?(?:\/v1)?\/?$/i.exec(
      value,
    );
  const url = match && URL.canParse(value) ? new URL(value) : null;
  if (
    !url ||
    !match ||
    !["/", "/v1", "/v1/"].includes(url.pathname) ||
    url.hostname !== match[1]?.toLowerCase() ||
    url.port === "0" ||
    url.hostname === "0.0.0.0" ||
    url.hostname === "[::]" ||
    url.hostname.length > 253 ||
    (!url.hostname.startsWith("[") &&
      !url.hostname
        .split(".")
        .every((label) =>
          /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label),
        )) ||
    (url.protocol === "http:" && !loopback.has(url.hostname))
  )
    throw new AnchorError("Use an HTTPS origin (HTTP only on loopback)");
  return url;
}

export function resolveOptions(options: Options) {
  const { baseURL, baseUrl, timeoutMs = 915_000 } = options;
  if (
    !Number.isInteger(timeoutMs) ||
    timeoutMs < 1 ||
    timeoutMs > 2_147_483_647
  )
    throw new AnchorError("Invalid timeoutMs");
  const key =
    options.apiKey === undefined
      ? (process.env.ANCHOR_API_KEY ?? "")
      : options.apiKey;
  const kind = credentialKind(key);
  if (
    baseURL !== undefined &&
    baseUrl !== undefined &&
    origin(baseURL).origin !== origin(baseUrl).origin
  )
    throw new AnchorError("Conflicting baseURL and baseUrl");
  const endpoint =
    baseURL !== undefined
      ? baseURL
      : baseUrl !== undefined
        ? baseUrl
        : process.env.ANCHOR_BASE_URL;
  if (kind === "test" && endpoint === undefined)
    throw new AnchorError("Test credentials require an explicit baseURL");
  const fallback = kind === "live" ? production : "http://localhost:8000";
  const url = origin(endpoint === undefined ? fallback : endpoint);
  const backed =
    url.hostname === "backed.app" || url.hostname.endsWith(".backed.app");
  if (
    (kind === "live" && url.protocol !== "https:") ||
    (kind === "test" &&
      ["api.backed.app", "backed.app"].includes(url.hostname)) ||
    (kind !== "live" && kind !== "test" && backed)
  )
    throw new AnchorError("Credential not permitted for this endpoint");
  return { key, origin: url.origin, timeoutMs };
}
