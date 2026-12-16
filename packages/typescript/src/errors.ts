const byStatus = {
  400: "bad_request",
  401: "unauthorized",
  402: "payment_required",
  403: "forbidden",
  404: "not_found",
  409: "conflict",
  422: "validation_error",
  429: "rate_limited",
} as const;

const messages = {
  bad_request: "Invalid request",
  unauthorized: "Authentication failed",
  payment_required: "Payment required",
  forbidden: "Access denied",
  not_found: "Resource not found",
  conflict: "Resource conflict",
  validation_error: "Request validation failed",
  rate_limited: "Rate limit exceeded",
  server_error: "Anchor server error",
  http_error: "Anchor HTTP request failed",
  usage_limit_exceeded: "Usage limit exceeded",
  insufficient_credits: "Insufficient credits",
  workspace_unavailable: "Workspace unavailable",
  busy: "Try later",
  models_disabled: "Enable model inference on the Anchor server",
  invalid_api_key: "Check ANCHOR_API_KEY",
  not_ready: "Publish a successful build first",
  engine_timeout: "Engine execution timed out",
  invalid_source: "Check the source URL, allowlist and reader permissions",
  build_active: "A build is already active",
  stream_error: "Ask failed",
  timeout: "Anchor request timed out",
  aborted: "Anchor request aborted",
  network_error: "Anchor request failed",
  invalid_response: "Invalid Anchor response",
};

export type AnchorErrorCode = keyof typeof messages;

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

export function failure(
  code: AnchorErrorCode,
  status?: number,
  requestId?: string,
) {
  return new AnchorError(messages[code], status, code, requestId);
}

export function serverErrorCode(
  value: unknown,
  fallback: AnchorErrorCode,
): AnchorErrorCode {
  switch (value) {
    case "usage_limit_exceeded":
    case "insufficient_credits":
    case "workspace_unavailable":
    case "busy":
    case "models_disabled":
    case "invalid_api_key":
    case "not_ready":
    case "engine_timeout":
    case "invalid_source":
    case "build_active":
      return value;
    default:
      return fallback;
  }
}

export async function httpError(response: Response, key: string) {
  const { status } = response;
  const fallback =
    byStatus[status as keyof typeof byStatus] ??
    (status >= 500 ? "server_error" : "http_error");
  const payload = await response.json().catch(() => null);
  const detail = payload?.error ?? payload?.detail ?? payload;
  const code = serverErrorCode(detail?.code, fallback);
  const id = detail?.request_id ?? response.headers.get("x-request-id");
  const safeId =
    typeof id === "string" &&
    !id.includes(key) &&
    /^(?:rid|[a-f\d-]{16,64}|req[_-][a-z0-9-]{1,64})$/i.test(id);
  return failure(code, status, safeId ? id : undefined);
}
