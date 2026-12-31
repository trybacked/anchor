const byStatus = {
  400: "bad_request",
  401: "unauthorized",
  402: "payment_required",
  403: "forbidden",
  404: "not_found",
  409: "conflict",
  413: "payload_too_large",
  422: "validation_error",
  429: "rate_limited",
} as const;

/**
 * Display text for the codes this SDK knows. Text sent by a server is never
 * shown: it can carry SQL, row values or provider diagnostics.
 */
const messages = {
  bad_request: "Invalid request",
  unauthorized: "Authentication failed",
  payment_required: "Payment required",
  forbidden: "Access denied",
  not_found: "Resource not found",
  conflict: "Resource conflict",
  payload_too_large: "Upload exceeds the size limit",
  validation_error: "Request validation failed",
  rate_limited: "Rate limit exceeded",
  server_error: "Anchor server error",
  http_error: "Anchor HTTP request failed",
  usage_limit_exceeded: "Usage limit exceeded",
  insufficient_credits: "Insufficient credits",
  workspace_unavailable: "Workspace unavailable",
  busy: "Try later",
  invalid_api_key: "Check ANCHOR_API_KEY",
  not_ready: "Publish a successful build first",
  rebuild_required: "Start a new build to read this ontology",
  build_active: "A build is already active",
  nothing_to_build: "Provide a source, documents or both",
  invalid_source: "Check the source URL, allowlist and reader permissions",
  invalid_document: "The document could not be read",
  document_too_large: "The document exceeds the size limit",
  document_limit: "This workspace has too many documents",
  models_disabled:
    "No model is configured. Configure one or build deterministically",
  invalid_models: "Check the model settings",
  models_locked: "Model settings are managed by the operator",
  endpoint_not_allowed: "This model endpoint is not allowed",
  model_error: "The model provider failed",
  model_authentication: "The model provider rejected the configured key",
  model_rate_limited: "The model provider rate limit was reached",
  model_refused: "The model declined to answer",
  model_invalid_output: "The model returned an unusable reply",
  source_error: "The source database could not be queried",
  ask_failed: "The question could not be answered with a valid query",
  engine_timeout: "Engine execution timed out",
  stream_error: "Ask failed",
  timeout: "Anchor request timed out",
  aborted: "Anchor request aborted",
  network_error: "Anchor request failed",
  invalid_response: "Invalid Anchor response",
};

type KnownCode = keyof typeof messages;

/**
 * A code from the table above, or any other stable code a newer server
 * returns. Branch on codes, never on messages.
 */
export type AnchorErrorCode = KnownCode | (string & {});

export class AnchorError extends Error {
  override name = "AnchorError";
  constructor(
    message: string,
    readonly status?: number,
    readonly code?: AnchorErrorCode,
    readonly requestId?: string,
  ) {
    super(message);
  }
}

export function failure(code: KnownCode, status?: number, requestId?: string) {
  return new AnchorError(messages[code], status, code, requestId);
}

/**
 * Accept a server code only when it has the shape of a code. Anything else,
 * including a string that contains the caller's key, becomes the fallback.
 */
export function serverFailure(
  reported: unknown,
  fallback: KnownCode,
  key: string,
  status?: number,
  requestId?: string,
) {
  const safe =
    typeof reported === "string" &&
    /^[a-z][a-z0-9_]{0,63}$/.test(reported) &&
    !reported.startsWith("anchor_") &&
    !(key && reported.includes(key));
  if (!safe) return failure(fallback, status, requestId);
  const message = Object.hasOwn(messages, reported)
    ? messages[reported as KnownCode]
    : messages[fallback];
  return new AnchorError(message, status, reported, requestId);
}

export async function httpError(response: Response, key: string) {
  const { status } = response;
  const fallback =
    byStatus[status as keyof typeof byStatus] ??
    (status >= 500 ? "server_error" : "http_error");
  const payload = await response.json().catch(() => null);
  const detail = payload?.error ?? payload?.detail ?? payload;
  const id = detail?.request_id ?? response.headers.get("x-request-id");
  const safeId =
    typeof id === "string" &&
    !id.includes(key) &&
    /^(?:rid|[a-f\d-]{16,64}|req[_-][a-z0-9-]{1,64})$/i.test(id);
  return serverFailure(
    detail?.code,
    fallback,
    key,
    status,
    safeId ? id : undefined,
  );
}
