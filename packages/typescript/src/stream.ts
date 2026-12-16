// Adapted from Anchor preview for the platform's flat v1 SSE events.
import type { StreamEvent } from "./types.js";

export class AnchorError extends Error {
  override name = "AnchorError";
  constructor(
    message: string,
    readonly status?: number,
    readonly code?: string,
    readonly requestId?: string,
  ) {
    super(message);
  }
}

export async function* readEvents(
  response: Response,
): AsyncGenerator<StreamEvent> {
  if (
    !response.body ||
    !response.headers.get("content-type")?.startsWith("text/event-stream")
  )
    throw new AnchorError("Expected an SSE response");
  const reader = response.body
    .pipeThrough(new TextDecoderStream("utf-8", { fatal: true }))
    .getReader();
  let pending = "";
  let receivedResult = false;
  let data: string[] = [];
  let size = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) throw new AnchorError("Stream ended before [DONE]");
      size += value.length;
      if (size > 16_777_216) throw new AnchorError("Stream too large");
      const lines = (pending + value).split(/\r?\n/);
      pending = lines.pop() ?? "";
      for (const line of lines) {
        if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
        if (line || !data.length) continue;
        const raw = data.join("\n").trim();
        data = [];
        if (raw === "[DONE]") {
          if (!receivedResult) throw new AnchorError("Stream has no result");
          return;
        }
        const event = JSON.parse(raw);
        if (event?.type === "error")
          throw new AnchorError(event.message ?? "Ask failed");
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
    await reader.cancel().catch(() => {});
  }
}
