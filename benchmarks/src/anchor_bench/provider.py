"""A model provider for the bench, on localhost.

It speaks the OpenAI protocol and serves two things without a key and without a network:

* embeddings, from a small model that comes with a package;
* chat completions, from recorded replies: what makes a published build repeatable.
"""

from __future__ import annotations

import gzip
import json
import secrets
import threading
from collections.abc import Mapping
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from .embedding import MODEL, LocalEmbedder


def request_key(body: dict[str, Any]) -> str:
    """The identity of a request: what is asked and in which shape, not by which model."""
    asked = {"messages": body.get("messages"), "response_format": body.get("response_format")}
    canonical = json.dumps(asked, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return sha256(canonical.encode()).hexdigest()[:16]


def recorded(path: Path) -> dict[str, str]:
    """Replies by the key of their request."""
    found: dict[str, str] = json.loads(gzip.decompress(path.read_bytes()))
    return found


class Provider:
    """The server, for as long as the ``with`` block lasts."""

    def __init__(self, replies: Mapping[str, str] | None = None):
        self.replies = replies or {}
        self.key = secrets.token_urlsafe(24)
        # Requests nobody recorded a reply for.
        self.missing: list[str] = []
        self._embedder = LocalEmbedder()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._server.daemon_threads = True

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_port}/v1"

    def __enter__(self) -> Self:
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self._server.shutdown()

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        provider = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:
                pass

            def _send(self, status: int, body: dict[str, Any]) -> None:
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.headers.get("Authorization") != f"Bearer {provider.key}":
                    self._send(401, {"error": {"message": "Unknown key"}})
                elif self.path == "/v1/embeddings":
                    self._send(200, provider.embeddings(body))
                elif self.path == "/v1/chat/completions":
                    self._send(*provider.completion(body))
                else:
                    self._send(404, {"error": {"message": "Not found"}})

        return Handler

    def embeddings(self, body: dict[str, Any]) -> dict[str, Any]:
        texts = body["input"] if isinstance(body["input"], list) else [body["input"]]
        data = [
            {"object": "embedding", "index": index, "embedding": vector}
            for index, vector in enumerate(self._embedder.embed(texts))
        ]
        size = sum(map(len, texts)) // 4
        usage = {"prompt_tokens": size, "total_tokens": size}
        return {"object": "list", "data": data, "model": MODEL, "usage": usage}

    def completion(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        key = request_key(body)
        reply = self.replies.get(key)
        if reply is None:
            self.missing.append(key)
            return 404, {"error": {"message": f"No recorded reply for request {key}"}}
        prompt = sum(len(str(message["content"])) for message in body["messages"]) // 4
        usage = {"prompt_tokens": prompt, "completion_tokens": len(reply) // 4}
        choice = {
            "index": 0,
            "finish_reason": "stop",
            "message": {"role": "assistant", "content": reply},
        }
        return 200, {
            "id": f"chatcmpl-{key}",
            "object": "chat.completion",
            "created": 0,
            "model": body["model"],
            "choices": [choice],
            "usage": {**usage, "total_tokens": sum(usage.values())},
        }
