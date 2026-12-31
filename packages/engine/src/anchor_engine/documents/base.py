"""Documents as the engine sees them: raw input, parsed sections and chunks."""

from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MARKDOWN = "text/markdown"
HTML = "text/html"
PLAIN = "text/plain"
# Content types that say nothing about the file.
GENERIC = frozenset(
    {"application/octet-stream", "application/x-www-form-urlencoded", "binary/octet-stream"}
)

EXTENSIONS = {
    ".pdf": PDF,
    ".docx": DOCX,
    ".pptx": PPTX,
    ".xlsx": XLSX,
    ".md": MARKDOWN,
    ".markdown": MARKDOWN,
    ".html": HTML,
    ".htm": HTML,
    ".txt": PLAIN,
    ".text": PLAIN,
    ".rst": PLAIN,
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".json": "application/json",
    ".yaml": "application/yaml",
    ".yml": "application/yaml",
}


@dataclass(frozen=True)
class DocumentLimits:
    max_bytes: int = 32 * 1024 * 1024
    max_pages: int = 600
    # Text kept per document after extraction. Longer documents are truncated.
    max_chars: int = 2_000_000
    # Total uncompressed size read from an Office archive.
    max_archive_bytes: int = 256 * 1024 * 1024


@dataclass(frozen=True)
class Document:
    """A file to learn from. ``id`` becomes the citation target in the ontology."""

    name: str
    data: bytes = field(repr=False)
    media_type: str | None = None
    id: str | None = None

    @classmethod
    def from_path(cls, path: str | Path) -> Document:
        file = Path(path)
        return cls(name=file.name, data=file.read_bytes())

    @property
    def sha256(self) -> str:
        return sha256(self.data).hexdigest()


@dataclass(frozen=True)
class Section:
    """A page, slide, sheet or headed part of a document."""

    text: str
    title: str | None = None
    page: int | None = None


@dataclass(frozen=True)
class ParsedDocument:
    id: str
    name: str
    media_type: str
    sha256: str
    sections: tuple[Section, ...]
    pages: int | None = None
    truncated: bool = False
    # A PDF without a text layer. Only a model that reads documents can use it.
    needs_vision: bool = False
    data: bytes = field(default=b"", repr=False)

    @property
    def chars(self) -> int:
        return sum(len(section.text) for section in self.sections)


@dataclass(frozen=True)
class Chunk:
    """A span of consecutive sections sized for one model request."""

    document_id: str
    index: int
    text: str
    page_start: int | None = None
    page_end: int | None = None
    title: str | None = None


def guess_media_type(name: str, data: bytes, hint: str | None = None) -> str:
    """Decide how to read a file: its content first, then its name, then the caller's hint.

    Names win over hints because clients routinely mislabel uploads: a browser on a
    machine with a spreadsheet application reports CSV files as Excel, for example.
    """
    if data.startswith(b"%PDF-"):
        return PDF
    extension = Path(name).suffix.lower()
    if extension in EXTENSIONS:
        return EXTENSIONS[extension]
    declared = (hint or "").split(";")[0].strip().lower()
    if declared and declared not in GENERIC:
        return declared
    return PLAIN
