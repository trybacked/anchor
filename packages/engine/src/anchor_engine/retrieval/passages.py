"""The documents themselves, cut into short passages that search can return.

An ontology keeps what documents define. A question can still turn on a sentence
nobody would call a definition, so the original text stays searchable next to it:
extraction can then organize knowledge without ever losing any.
"""

from __future__ import annotations

import gzip
import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass

from ..documents import ParsedDocument
from ..errors import EngineError

_MAX_CHARS = 700
_FORMAT = "anchor.passages/v1"
_BLANK = re.compile(r"\n\s*\n")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class Passage:
    id: str
    # Id of the document in the ontology's ``sources``.
    source: str
    text: str
    section: str | None = None
    page: int | None = None


def _pieces(text: str, limit: int) -> Iterable[str]:
    """Paragraphs, joined while they fit and split at lines or sentences when they do not."""
    current = ""
    for paragraph in filter(None, map(str.strip, _BLANK.split(text))):
        parts = [paragraph]
        if len(paragraph) > limit:
            separator = "\n" if "\n" in paragraph else " "
            units = paragraph.split("\n") if separator == "\n" else _SENTENCE.split(paragraph)
            parts = []
            for unit in units:
                if parts and len(parts[-1]) + len(unit) < limit:
                    parts[-1] += separator + unit
                else:
                    parts += [unit[i : i + limit] for i in range(0, len(unit), limit)]
        for part in parts:
            if current and len(current) + len(part) + 2 > limit:
                yield current
                current = ""
            current = f"{current}\n\n{part}" if current else part
    if current:
        yield current


def cut(documents: Sequence[ParsedDocument], *, max_chars: int = _MAX_CHARS) -> list[Passage]:
    """Every document as passages of at most ``max_chars``, in reading order."""
    passages = []
    for document in documents:
        count = 0
        for section in document.sections:
            for text in _pieces(section.text, max_chars):
                passages.append(
                    Passage(
                        id=f"{document.id}#{count}",
                        source=document.id,
                        text=text,
                        section=section.title,
                        page=section.page,
                    )
                )
                count += 1
    return passages


def to_bytes(passages: Sequence[Passage]) -> bytes:
    body = {"format": _FORMAT, "passages": [asdict(passage) for passage in passages]}
    raw = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    # A fixed timestamp keeps equal passages equal as bytes.
    return gzip.compress(raw, mtime=0)


def from_bytes(raw: bytes) -> list[Passage]:
    try:
        body = json.loads(gzip.decompress(raw))
        if body["format"] != _FORMAT:
            raise ValueError
        return [Passage(**item) for item in body["passages"]]
    except (OSError, EOFError, ValueError, KeyError, TypeError):
        raise EngineError("Stored passages are corrupt.") from None
