"""Turn files into text sections.

PDF uses ``pypdf``. Office formats are read directly from their ZIP/XML structure
with the standard library, and HTML with ``html.parser``, so the engine has no
native or heavyweight parsing dependencies. Untrusted input is bounded everywhere:
archive size, page count and extracted characters.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Callable, Iterator
from html.parser import HTMLParser
from xml.etree import ElementTree

from ..errors import DocumentError
from ..ontology.naming import slugify
from .base import (
    DOCX,
    HTML,
    MARKDOWN,
    PDF,
    PPTX,
    XLSX,
    Document,
    DocumentLimits,
    ParsedDocument,
    Section,
    guess_media_type,
)

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u00ad]")
_BLANK_LINES = re.compile(r"\n{3,}")
_TRAILING = re.compile(r"[ \t]+\n")
_NUMBER = re.compile(r"(\d+)")
_SHEET_ROWS = 2000
# A PDF with fewer characters per page than this has no usable text layer.
_SCANNED_CHARS_PER_PAGE = 40


def clean(text: str) -> str:
    text = _CONTROL.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
    return _BLANK_LINES.sub("\n\n", _TRAILING.sub("\n", text)).strip()


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeError:
        return data.decode("cp1252", errors="replace")


# --- PDF ---------------------------------------------------------------------


def _pdf(data: bytes, limits: DocumentLimits) -> tuple[list[Section], int, bool]:
    try:
        from pypdf import PdfReader
    except ImportError:
        raise DocumentError("PDF support is not installed. Install anchor-engine[pdf].") from None
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise DocumentError("The PDF is password protected.")
        pages = len(reader.pages)
    except DocumentError:
        raise
    except Exception:  # noqa: BLE001 - pypdf raises unrelated types on damaged files
        raise DocumentError("The PDF could not be read.") from None
    if pages > limits.max_pages:
        raise DocumentError(f"The PDF has more than {limits.max_pages} pages.")
    sections = []
    for number in range(pages):
        try:
            text = reader.pages[number].extract_text() or ""
        except Exception:  # noqa: BLE001 - one unreadable page must not lose the document
            text = ""
        sections.append(Section(text=text, page=number + 1))
    chars = sum(len(section.text.strip()) for section in sections)
    scanned = pages > 0 and chars < _SCANNED_CHARS_PER_PAGE * pages
    return sections, pages, scanned


# --- Office (OOXML) ----------------------------------------------------------


class _Archive:
    """A ZIP reader that refuses decompression bombs and XML entity tricks."""

    def __init__(self, data: bytes, limits: DocumentLimits):
        try:
            self._zip = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            raise DocumentError("The document is not a valid Office file.") from None
        self._budget = limits.max_archive_bytes
        self.names = self._zip.namelist()

    def xml(self, name: str) -> ElementTree.Element:
        try:
            info = self._zip.getinfo(name)
        except KeyError:
            raise DocumentError("The document is missing required content.") from None
        self._budget -= info.file_size
        if self._budget < 0:
            raise DocumentError("The document is too large when decompressed.")
        raw = self._zip.read(info)
        if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
            raise DocumentError("The document contains unsupported XML declarations.")
        try:
            # Entity expansion and external entities need a DOCTYPE, refused just above.
            return ElementTree.fromstring(raw)  # noqa: S314
        except ElementTree.ParseError:
            raise DocumentError("The document contains invalid XML.") from None

    def numbered(self, pattern: str) -> list[str]:
        """Members matching a regex, in natural (slide1, slide2, slide10) order."""
        regex = re.compile(pattern)
        names = [name for name in self.names if regex.fullmatch(name)]
        return sorted(names, key=lambda name: int(_NUMBER.findall(name)[-1]))


def _paragraph(element: ElementTree.Element) -> str:
    parts = []
    for node in element.iter():
        if node.tag == _W + "t":
            parts.append(node.text or "")
        elif node.tag == _W + "tab":
            parts.append("\t")
        elif node.tag in (_W + "br", _W + "cr"):
            parts.append("\n")
    return "".join(parts)


def _docx(data: bytes, limits: DocumentLimits) -> list[Section]:
    body = _Archive(data, limits).xml("word/document.xml").find(_W + "body")
    sections: list[Section] = []
    title: str | None = None
    lines: list[str] = []

    def flush() -> None:
        if lines:
            sections.append(Section(text="\n".join(lines), title=title))

    for child in body if body is not None else ():
        if child.tag == _W + "p":
            text = _paragraph(child).strip()
            style = child.find(f"{_W}pPr/{_W}pStyle")
            name = (style.get(_W + "val") or "").lower() if style is not None else ""
            if text and name.startswith(("heading", "title", "titolo", "titre", "berschrift")):
                flush()
                title, lines = text, [text]
            elif text:
                lines.append(text)
        elif child.tag == _W + "tbl":
            for row in child.iter(_W + "tr"):
                cells = [
                    " ".join(filter(None, (_paragraph(p).strip() for p in cell.iter(_W + "p"))))
                    for cell in row.iter(_W + "tc")
                ]
                if any(cells):
                    lines.append(" | ".join(cells))
    flush()
    return sections


def _pptx(data: bytes, limits: DocumentLimits) -> tuple[list[Section], int]:
    archive = _Archive(data, limits)
    slides = archive.numbered(r"ppt/slides/slide\d+\.xml")
    sections = []
    for number, name in enumerate(slides, start=1):
        lines = [
            "".join(node.text or "" for node in paragraph.iter(_A + "t")).strip()
            for paragraph in archive.xml(name).iter(_A + "p")
        ]
        lines = [line for line in lines if line]
        sections.append(
            Section(text="\n".join(lines), title=lines[0] if lines else None, page=number)
        )
    return sections, len(slides)


def _xlsx(data: bytes, limits: DocumentLimits) -> list[Section]:
    archive = _Archive(data, limits)
    shared: list[str] = []
    if "xl/sharedStrings.xml" in archive.names:
        shared = [
            "".join(node.text or "" for node in item.iter(_S + "t"))
            for item in archive.xml("xl/sharedStrings.xml").iter(_S + "si")
        ]
    names = [sheet.get("name") for sheet in archive.xml("xl/workbook.xml").iter(_S + "sheet")]
    sections = []
    for index, member in enumerate(archive.numbered(r"xl/worksheets/sheet\d+\.xml")):
        rows = []
        for row in archive.xml(member).iter(_S + "row"):
            cells = []
            for cell in row.iter(_S + "c"):
                value = cell.findtext(_S + "v") or ""
                if cell.get("t") == "s" and value.isdecimal() and int(value) < len(shared):
                    value = shared[int(value)]
                elif cell.get("t") == "inlineStr":
                    value = "".join(node.text or "" for node in cell.iter(_S + "t"))
                cells.append(value.strip())
            if any(cells):
                rows.append(" | ".join(cells))
            if len(rows) >= _SHEET_ROWS:
                break
        title = names[index] if index < len(names) and names[index] else f"Sheet {index + 1}"
        sections.append(Section(text="\n".join(rows), title=title))
    return sections


# --- Text formats ------------------------------------------------------------


def _markdown(data: bytes) -> list[Section]:
    sections: list[Section] = []
    title: str | None = None
    lines: list[str] = []
    fenced = False
    for line in _decode(data).splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        heading = None if fenced else _HEADING.match(line)
        if heading:
            if any(part.strip() for part in lines):
                sections.append(Section(text="\n".join(lines), title=title))
            title, lines = heading.group(2), [heading.group(2)]
        else:
            lines.append(line)
    if any(part.strip() for part in lines):
        sections.append(Section(text="\n".join(lines), title=title))
    return sections


class _HtmlText(HTMLParser):
    _SKIP = frozenset({"script", "style", "noscript", "template", "svg", "head"})
    _BLOCK = frozenset(
        {"p", "div", "br", "li", "tr", "section", "article", "table", "ul", "ol", "blockquote"}
    )
    _HEADINGS = frozenset({"h1", "h2", "h3", "h4"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.sections: list[Section] = []
        self._title: str | None = None
        self._parts: list[str] = []
        self._heading: list[str] | None = None
        self._skipping = 0

    def _flush(self) -> None:
        text = "".join(self._parts)
        if text.strip():
            self.sections.append(Section(text=text, title=self._title))
        self._parts = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIP:
            self._skipping += 1
        elif tag in self._HEADINGS:
            self._flush()
            self._heading = []
        elif tag in self._BLOCK:
            self._parts.append("\n")
        elif tag in ("td", "th"):
            self._parts.append(" | ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP:
            self._skipping = max(0, self._skipping - 1)
        elif tag in self._HEADINGS and self._heading is not None:
            self._title = " ".join("".join(self._heading).split()) or None
            self._parts.append((self._title or "") + "\n")
            self._heading = None
        elif tag in self._BLOCK:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skipping:
            return
        if self._heading is not None:
            self._heading.append(data)
        else:
            self._parts.append(data)

    def close(self) -> None:
        super().close()
        self._flush()


def _html(data: bytes) -> list[Section]:
    parser = _HtmlText()
    parser.feed(_decode(data))
    parser.close()
    return [
        Section(text=re.sub(r"[ \t]{2,}", " ", section.text), title=section.title)
        for section in parser.sections
    ]


# --- Entry point -------------------------------------------------------------


def _bounded(sections: Iterator[Section], limit: int) -> tuple[list[Section], bool]:
    kept: list[Section] = []
    remaining = limit
    for section in sections:
        text = clean(section.text)
        if not text:
            continue
        if len(text) > remaining:
            if remaining > 0:
                kept.append(Section(text=text[:remaining], title=section.title, page=section.page))
            return kept, True
        kept.append(Section(text=text, title=section.title, page=section.page))
        remaining -= len(text)
    return kept, False


def default_id(name: str) -> str:
    stem = name.rsplit(".", 1)[0] if "." in name else name
    return "doc." + slugify(stem, fallback="document")


def parse(document: Document, limits: DocumentLimits | None = None) -> ParsedDocument:
    """Extract the text of a document. Raises :class:`DocumentError` on bad input."""
    limits = limits or DocumentLimits()
    data = document.data
    if not data:
        raise DocumentError("The document is empty.")
    if len(data) > limits.max_bytes:
        raise DocumentError("The document exceeds the size limit.")
    # An explicit media type is the caller's decision. Only PDF content overrides it.
    media_type = document.media_type or guess_media_type(document.name, data)
    if data.startswith(b"%PDF-"):
        media_type = PDF

    pages: int | None = None
    scanned = False
    readers: dict[str, Callable[[], list[Section]]] = {
        DOCX: lambda: _docx(data, limits),
        XLSX: lambda: _xlsx(data, limits),
        MARKDOWN: lambda: _markdown(data),
        HTML: lambda: _html(data),
    }
    if media_type == PDF:
        sections, pages, scanned = _pdf(data, limits)
    elif media_type == PPTX:
        sections, pages = _pptx(data, limits)
    elif media_type in readers:
        sections = readers[media_type]()
    elif data.startswith(b"PK\x03\x04"):
        raise DocumentError("This archive format is not supported.")
    elif b"\x00" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise DocumentError("This binary format is not supported.")
    else:
        sections = [Section(text=_decode(data))]

    kept, truncated = _bounded(iter(sections), limits.max_chars)
    if not kept and not scanned:
        raise DocumentError("The document contains no readable text.")
    return ParsedDocument(
        id=document.id or default_id(document.name),
        name=document.name,
        media_type=media_type,
        sha256=document.sha256,
        sections=tuple(kept),
        pages=pages,
        truncated=truncated,
        needs_vision=scanned,
        data=data if scanned else b"",
    )
