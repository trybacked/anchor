"""Private JSON-lines protocol. Reserve a dedicated descriptor before loading NVIDIA."""

import base64
import json
import os
import sys

from engine.nvidia import adapter


def run():
    with os.fdopen(os.dup(1), "w", encoding="utf-8") as channel:
        os.dup2(2, 1)

        def emit(event):
            channel.write(json.dumps(event, allow_nan=False, default=str) + "\n")
            channel.flush()

        request = json.load(sys.stdin)
        match request["operation"]:
            case "build":
                native = adapter.build(lambda stage: emit({"stage": stage}))
                emit({"native": base64.b64encode(native).decode("ascii")})
            case "ask":
                for event in adapter.ask(request["question"]):
                    emit(event)
            case "search":
                emit({"ids": adapter.search(request["query"], request["limit"])})
            case _:
                raise ValueError("Unsupported engine operation")


if __name__ == "__main__":
    run()
