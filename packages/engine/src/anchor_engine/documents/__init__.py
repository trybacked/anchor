"""Document ingestion: PDF, Word, PowerPoint, Excel, HTML, Markdown and text."""

from .base import (
    EXTENSIONS,
    Chunk,
    Document,
    DocumentLimits,
    ParsedDocument,
    Section,
    guess_media_type,
)
from .chunking import chunk
from .parsers import parse

__all__ = [
    "EXTENSIONS",
    "Chunk",
    "Document",
    "DocumentLimits",
    "ParsedDocument",
    "Section",
    "chunk",
    "guess_media_type",
    "parse",
]
