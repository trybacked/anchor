"""The opponent that reads: every document as a file, with the tools of a coding agent."""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

_LINES = 60
_LINE = 300
_NAMES = 200
_PAGE = 12_000


class Files:
    """A folder of documents that an agent can list, search and read."""

    def __init__(self, documents: Sequence[tuple[str, Path]]):
        """``documents`` pairs the name a file is shown under with its place."""
        self._texts = {name: path.read_text(encoding="utf-8") for name, path in sorted(documents)}

    def call(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        if name == "list_documents":
            return self._list(str(arguments.get("contains") or ""), int(arguments.get("skip", 0)))
        if name == "search_documents":
            return self._search(str(arguments.get("pattern") or ""), arguments.get("in"))
        if name == "read_document":
            return self._read(str(arguments.get("name") or ""), int(arguments.get("skip", 0)))
        return f"No such tool: {name}", False

    def _list(self, contains: str, skip: int) -> tuple[str, bool]:
        names = [name for name in self._texts if contains.casefold() in name.casefold()]
        shown = names[skip : skip + _NAMES]
        more = f"\n(more: skip={skip + _NAMES})" if len(names) > skip + _NAMES else ""
        return f"{len(names)} documents\n" + "\n".join(shown) + more, True

    def _search(self, pattern: str, within: Any) -> tuple[str, bool]:
        """Like ``grep -i -n``: matching lines with their file and number."""
        if not pattern:
            return "pattern is required", False
        try:
            expression = re.compile(pattern, re.IGNORECASE)
        except re.error as error:
            return f"Not a regular expression: {error}", False
        scope = str(within or "").casefold()
        lines: list[str] = []
        total = 0
        for name, text in self._texts.items():
            if scope not in name.casefold():
                continue
            for number, line in enumerate(text.splitlines(), start=1):
                if expression.search(line):
                    total += 1
                    if len(lines) < _LINES:
                        lines.append(f"{name}:{number}: {line.strip()[:_LINE]}")
        more = f"\n({total} matches, the first {_LINES} are shown)" if total > _LINES else ""
        return ("\n".join(lines) + more) if lines else "No matches.", True

    def _read(self, name: str, skip: int) -> tuple[str, bool]:
        text = self._texts.get(name)
        if text is None:
            return "No such document. Use a name exactly as listed.", False
        more = f"\n(more: skip={skip + _PAGE})" if len(text) > skip + _PAGE else ""
        return text[skip : skip + _PAGE] + more, True
