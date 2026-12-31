"""Split a parsed document into chunks that fit one model request.

Chunks follow the document's own structure: whole sections (pages, slides, headed
parts) are packed together, and only a section larger than the budget is split, at
paragraph and then sentence boundaries. Each chunk starts with the tail of the
previous one, so a definition that straddles a boundary is seen whole once.
"""

from __future__ import annotations

import re

from .base import Chunk, ParsedDocument, Section

_PARAGRAPH = re.compile(r"\n\s*\n")
_SENTENCE = re.compile(r"(?<=[.!?;:])\s+")


def _pieces(text: str, limit: int) -> list[str]:
    """Break text into pieces no longer than ``limit``, at the best boundary available."""
    if len(text) <= limit:
        return [text]
    pieces: list[str] = []
    for paragraph in _PARAGRAPH.split(text):
        if len(paragraph) <= limit:
            pieces.append(paragraph)
            continue
        current = ""
        for sentence in _SENTENCE.split(paragraph):
            while len(sentence) > limit:
                pieces.append(sentence[:limit])
                sentence = sentence[limit:]
            if current and len(current) + 1 + len(sentence) > limit:
                pieces.append(current)
                current = sentence
            else:
                current = f"{current} {sentence}".strip()
        if current:
            pieces.append(current)
    return [piece for piece in pieces if piece.strip()]


def chunk(document: ParsedDocument, *, max_chars: int = 6000, overlap: int = 400) -> list[Chunk]:
    chunks: list[Chunk] = []
    parts: list[tuple[Section, str]] = []
    size = 0
    carry = ""

    def emit() -> None:
        nonlocal parts, size, carry
        body = "\n\n".join(piece for _, piece in parts)
        chunks.append(
            Chunk(
                document_id=document.id,
                index=len(chunks),
                text=f"{carry}\n\n{body}" if carry else body,
                page_start=parts[0][0].page,
                page_end=parts[-1][0].page,
                title=parts[0][0].title,
            )
        )
        carry = body[-overlap:] if overlap and len(body) > overlap else ""
        parts, size = [], 0

    for section in document.sections:
        for piece in _pieces(section.text, max_chars):
            if parts and size + len(piece) + 2 > max_chars:
                emit()
            parts.append((section, piece))
            size += len(piece) + 2
    if parts:
        emit()
    return chunks
