import { AnchorError, failure } from "./errors.js";

/** One deadline covers headers and body, including the complete SSE stream. */
export class RequestScope {
  readonly signal: AbortSignal;
  readonly #timer: NodeJS.Timeout;
  readonly #deadline = new AbortController();

  constructor(
    timeoutMs: number,
    ...signals: (AbortSignal | undefined | null)[]
  ) {
    this.signal = AbortSignal.any([
      this.#deadline.signal,
      ...signals.filter((s): s is AbortSignal => s != null),
    ]);
    this.#timer = setTimeout(() => this.#deadline.abort(), timeoutMs);
  }

  close() {
    clearTimeout(this.#timer);
  }

  check() {
    if (this.signal.aborted)
      throw failure(this.#deadline.signal.aborted ? "timeout" : "aborted");
  }

  async run<T>(operation: () => Promise<T>, transport = false): Promise<T> {
    const { signal } = this;
    let abort: (() => void) | undefined;
    const interrupted = new Promise<never>((_, reject) => {
      abort = () => reject();
      signal.addEventListener("abort", abort, { once: true });
    });
    try {
      signal.throwIfAborted();
      return await Promise.race([operation(), interrupted]);
    } catch (error) {
      this.check();
      if (transport) throw failure("network_error");
      if (error instanceof AnchorError) throw error;
      throw failure("invalid_response");
    } finally {
      if (abort) signal.removeEventListener("abort", abort);
    }
  }
}
