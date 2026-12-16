// Adapted from Anchor preview for the platform's flat v1 SSE events.
import { AnchorError, failure, serverErrorCode } from "./errors.js";
import type { RequestScope } from "./request.js";
import type { StreamEvent } from "./types.js";

function parseEvent(raw: string) {
  try {
    return JSON.parse(raw);
  } catch {
    throw failure("invalid_response");
  }
}

export async function* readEvents(
  response: Response,
  scope: RequestScope,
): AsyncGenerator<StreamEvent> {
  if (
    !response.body ||
    !response.headers.get("content-type")?.startsWith("text/event-stream")
  )
    throw new AnchorError("Expected an SSE response");
  const reader = response.body
    .pipeThrough(new TextDecoderStream("utf-8", { fatal: true }), {
      signal: scope.signal,
    })
    .getReader();
  let pending = "";
  let receivedResult = false;
  let data: string[] = [];
  let size = 0;
  try {
    for (;;) {
      const { done, value } = await scope.run(() => reader.read());
      if (done) throw new AnchorError("Stream ended before [DONE]");
      size += value.length;
      if (size > 16_777_216) throw new AnchorError("Stream too large");
      const lines = (pending + value).split(/\r?\n/);
      pending = lines.pop() ?? "";
      for (const line of lines) {
        scope.check();
        if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
        if (line || !data.length) continue;
        const raw = data.join("\n").trim();
        data = [];
        if (raw === "[DONE]") {
          if (!receivedResult) throw new AnchorError("Stream has no result");
          return;
        }
        const event = parseEvent(raw);
        if (event?.type === "error")
          throw failure(
            serverErrorCode(event.code ?? event.error?.code, "stream_error"),
          );
        if (receivedResult)
          throw new AnchorError("Unexpected event after result");
        if (event?.type === "progress" && typeof event.stage === "string") {
          yield { type: "progress", stage: event.stage };
        } else if (
          event?.type === "result" &&
          typeof event.answer === "string"
        ) {
          receivedResult = true;
          yield event;
        } else {
          throw new AnchorError("Invalid stream event");
        }
      }
    }
  } finally {
    void reader.cancel().catch(() => {});
  }
}
