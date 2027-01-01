"""Seats for agents: a directory with a task and one small program.

An agent in a seat sees ``TASK.md`` and ``./tool``. Everything it asks goes through one
server, which knows what the seat may use and writes down every call. Any program that can
read a file and run a command can sit there: Claude Code, Codex, Cursor or the runner of
this package.
"""

from __future__ import annotations

import json
import re
import secrets
import stat
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Protocol

from .database import Database, Rows

_CLIENT = '''\
#!/usr/bin/env python3
"""./tool <name> [argument]   The argument can also come from standard input."""
import sys
import urllib.error
import urllib.request

ADDRESS = "{address}"

if len(sys.argv) < 2 or len(sys.argv) > 3:
    sys.exit(__doc__)
argument = sys.argv[2] if len(sys.argv) == 3 else sys.stdin.read()
request = urllib.request.Request(ADDRESS + sys.argv[1], data=argument.encode())
opener = urllib.request.build_opener(urllib.request.ProxyHandler({{}}))
try:
    with opener.open(request, timeout=300) as reply:
        print(reply.read().decode())
except urllib.error.HTTPError as error:
    sys.exit(error.read().decode())
'''


# So that ./tool works in a Windows shell too.
_WINDOWS = '@python "%~dp0tool" %*\r\n'


class Knowledge(Protocol):
    """Where an agent looks up how the organization works."""

    def call(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]: ...


@dataclass(frozen=True)
class Seat:
    token: str
    organization: str
    arm: str
    model: str
    # Public question id -> (organization, question id).
    questions: dict[str, tuple[str, str]]
    answer_with: dict[str, str]
    # Length of the task, in characters: what the agent reads before it does anything.
    prompt: int = 0


@dataclass(frozen=True)
class Company:
    """What the seats of one organization share."""

    database: Database
    # Arm -> its tools. Arms without tools of their own are absent.
    knowledge: Mapping[str, Knowledge]


def new_token() -> str:
    return secrets.token_hex(6)


def furnish(root: Path, seat: Seat, task: str, port: int) -> Path:
    directory = root / seat.token
    directory.mkdir(parents=True)
    (directory / "TASK.md").write_text(task, encoding="utf-8")
    program = directory / "tool"
    program.write_text(
        _CLIENT.format(address=f"http://127.0.0.1:{port}/{seat.token}/"), encoding="utf-8"
    )
    program.chmod(program.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    (directory / "tool.cmd").write_text(_WINDOWS, encoding="utf-8", newline="")
    return directory


class Journal:
    """Every call of every seat, one JSON line each."""

    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        self._directory = directory
        self._lock = threading.Lock()

    def write(self, token: str, entry: dict[str, Any]) -> None:
        line = json.dumps({"at": round(time.time(), 3), **entry}, ensure_ascii=False, default=str)
        with self._lock, open(self._directory / f"{token}.jsonl", "a", encoding="utf-8") as file:
            file.write(line + "\n")


class SeatBook:
    """Which seats exist. One file each, so seats can be added while agents work."""

    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        self._directory = directory

    def add(self, seat: Seat) -> None:
        path = self._directory / f"{seat.token}.json"
        path.write_text(json.dumps(asdict(seat), indent=1), encoding="utf-8")

    def find(self, token: str) -> Seat | None:
        if not re.fullmatch(r"[0-9a-f]{12}", token):
            return None
        try:
            raw = json.loads((self._directory / f"{token}.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        raw["questions"] = {key: (owner, id) for key, (owner, id) in raw["questions"].items()}
        return Seat(**raw)

    def all(self) -> list[Seat]:
        found = (self.find(path.stem) for path in sorted(self._directory.glob("*.json")))
        return [seat for seat in found if seat is not None]


class Room:
    """Runs tools for the agents that sit in it."""

    def __init__(self, book: SeatBook, companies: Callable[[str], Company], journal: Journal):
        self._book = book
        self._company = companies
        self._journal = journal

    def use(self, token: str, tool: str, argument: str) -> tuple[bool, str]:
        seat = self._book.find(token)
        if seat is None:
            return False, "Unknown seat."
        company = self._company(seat.organization)
        started = time.monotonic()
        record: dict[str, Any] = {"tool": tool, "argument": argument}
        try:
            if tool == "sql":
                output = company.database.query(argument).text()
            elif tool == "submit":
                output = self._submit(seat, company, argument, record)
            elif seat.arm in company.knowledge:
                arguments = json.loads(argument) if argument.strip() else {}
                if not isinstance(arguments, dict):
                    raise ValueError("Arguments must be a JSON object.")
                output, worked = company.knowledge[seat.arm].call(tool, arguments)
                if not worked:
                    raise ValueError(output)
            else:
                raise ValueError(f"No such tool: {tool}")
            worked = True
        except ValueError as error:
            worked, output = False, f"Error: {error}"
        record |= {
            "ok": worked,
            "output": output,
            "seconds": round(time.monotonic() - started, 3),
        }
        self._journal.write(token, record)
        return worked, output

    def _submit(self, seat: Seat, company: Company, argument: str, record: dict[str, Any]) -> str:
        accepted: list[dict[str, Any]] = []
        messages: list[str] = []
        for line in filter(None, map(str.strip, argument.splitlines())):
            try:
                entry = json.loads(line)
                key = entry["question"]
                if key not in seat.questions:
                    raise ValueError(f"unknown question {key!r}")
                accepted.append({"question": key, **self._answer(seat, company, key, entry)})
                messages.append(f"{key}: received")
            except (ValueError, KeyError, TypeError, AttributeError) as error:
                messages.append(f"Not received ({line[:60]}...): {error}")
        record["accepted"] = accepted
        return "\n".join(messages) or "Nothing received: send one JSON object per line."

    @staticmethod
    def _answer(seat: Seat, company: Company, key: str, entry: dict[str, Any]) -> dict[str, Any]:
        status = entry.get("status")
        terms = entry.get("terms") or []
        if status == "not_defined":
            return {"status": status, "terms": terms}
        if status != "answered":
            raise ValueError('status must be "answered" or "not_defined"')
        if seat.answer_with[key] == "text":
            answer = str(entry.get("answer") or "").strip()
            if not answer:
                raise ValueError("this question needs an answer text")
            return {"status": status, "answer": answer, "terms": terms}
        statement = str(entry.get("sql") or "").strip()
        if not statement:
            raise ValueError("this question needs the final query in sql")
        result: Rows = company.database.query(statement)
        return {"status": status, "sql": statement, "terms": terms, "result": asdict(result)}


def serve(room: Room, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def do_POST(self) -> None:
            token, _, tool = self.path.strip("/").partition("/")
            argument = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            worked, output = room.use(token, tool, argument)
            data = output.encode()
            self.send_response(200 if worked else 400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server
