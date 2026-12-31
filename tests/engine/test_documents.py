import io
import zipfile

import pytest

from anchor_engine.documents import Document, DocumentLimits, chunk, guess_media_type, parse
from anchor_engine.documents.base import DOCX, PDF, PPTX, XLSX
from anchor_engine.errors import DocumentError
from support.store import POLICY, make_pdf

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


def archive(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zipped:
        for name, content in files.items():
            zipped.writestr(name, content)
    return buffer.getvalue()


def docx() -> bytes:
    def paragraph(text: str, style: str | None = None) -> str:
        properties = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
        return f"<w:p>{properties}<w:r><w:t>{text}</w:t></w:r></w:p>"

    table = (
        "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Term</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>Meaning</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    )
    body = (
        paragraph("Glossary", "Heading1")
        + paragraph("A customer buys.")
        + table
        + paragraph("Rules", "Heading2")
        + "<w:p><w:r><w:t>Refunds</w:t><w:tab/><w:t>reduce revenue.</w:t></w:r></w:p>"
    )
    return archive(
        {"word/document.xml": f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>'}
    )


def test_pdf_pages_become_sections_with_page_numbers():
    lines = POLICY.splitlines()
    parsed = parse(Document(name="Revenue policy.pdf", data=make_pdf([lines[:8], lines[8:]])))
    assert (parsed.id, parsed.media_type, parsed.pages) == ("doc.revenue_policy", PDF, 2)
    assert [section.page for section in parsed.sections] == [1, 2]
    assert "Net revenue is defined as" in parsed.sections[0].text
    assert "churned customer" in parsed.sections[1].text
    assert not parsed.needs_vision and not parsed.data


def test_pdf_without_text_layer_is_kept_for_models_that_read_documents():
    scanned = make_pdf([[], []])
    parsed = parse(Document(name="scan.bin", data=scanned))
    assert parsed.media_type == PDF, "content wins over a misleading name"
    assert parsed.needs_vision and parsed.data == scanned and parsed.sections == ()


def test_word_headings_tables_and_tabs():
    parsed = parse(Document(name="glossary.docx", data=docx()))
    assert parsed.media_type == DOCX
    assert [(s.title, s.text) for s in parsed.sections] == [
        ("Glossary", "Glossary\nA customer buys.\nTerm | Meaning"),
        ("Rules", "Rules\nRefunds\treduce revenue."),
    ]


def test_powerpoint_slides_in_numeric_order():
    def slide(*lines: str) -> str:
        shapes = "".join(f"<a:p><a:r><a:t>{line}</a:t></a:r></a:p>" for line in lines)
        return f'<p:sld xmlns:p="p" xmlns:a="{A}">{shapes}</p:sld>'

    files = {f"ppt/slides/slide{n}.xml": slide(f"Slide {n}", "Body") for n in (10, 2, 1)}
    parsed = parse(Document(name="deck.pptx", data=archive(files)))
    assert (parsed.media_type, parsed.pages) == (PPTX, 3)
    assert [(s.page, s.title) for s in parsed.sections] == [
        (1, "Slide 1"),
        (2, "Slide 2"),
        (3, "Slide 10"),
    ]


def test_excel_shared_and_inline_strings():
    files = {
        "xl/workbook.xml": f'<workbook xmlns="{S}"><sheets><sheet name="Dictionary"/></sheets></workbook>',
        "xl/sharedStrings.xml": f'<sst xmlns="{S}"><si><t>status</t></si><si><t>Order state</t></si></sst>',
        "xl/worksheets/sheet1.xml": (
            f'<worksheet xmlns="{S}"><sheetData>'
            '<row><c t="s"><v>0</v></c><c t="s"><v>1</v></c></row>'
            '<row><c t="inlineStr"><is><t>amount</t></is></c><c><v>42</v></c></row>'
            "<row><c><v></v></c></row>"
            "</sheetData></worksheet>"
        ),
    }
    parsed = parse(Document(name="dictionary.xlsx", data=archive(files)))
    assert parsed.media_type == XLSX
    assert [(s.title, s.text) for s in parsed.sections] == [
        ("Dictionary", "status | Order state\namount | 42")
    ]


def test_markdown_html_and_plain_text():
    markdown = parse(Document(name="policy.md", data=POLICY.encode()))
    assert [s.title for s in markdown.sections] == ["Revenue policy", "Glossary", "Rules"]
    fenced = parse(Document(name="a.md", data=b"# Title\n\n```\n# not a heading\n```\n"))
    assert len(fenced.sections) == 1

    html = parse(
        Document(
            name="page.html",
            data=b"<html><head><title>t</title><script>steal()</script><style>p{}</style></head>"
            b"<body><h2>Refunds</h2><p>A refund &amp; its <b>payment</b>.</p></body></html>",
        )
    )
    assert [(s.title, s.text) for s in html.sections] == [
        ("Refunds", "Refunds\n\nA refund & its payment.")
    ]
    assert "steal" not in html.sections[0].text

    latin = parse(Document(name="note.txt", data="Città: è una definizione".encode("cp1252")))
    assert latin.sections[0].text == "Città: è una definizione"
    assert guess_media_type("data.csv", b"a,b") == "text/csv"
    assert guess_media_type("unknown", b"hello") == "text/plain"
    # Names beat the content type a client declares; hints only fill the gap.
    assert guess_media_type("data.csv", b"a,b", "application/vnd.ms-excel") == "text/csv"
    assert guess_media_type("notes", b"# Title", "Text/Markdown; charset=utf-8") == "text/markdown"
    assert guess_media_type("notes", b"hello", "application/octet-stream") == "text/plain"
    assert guess_media_type("scan.txt", b"%PDF-1.7", "text/plain") == "application/pdf"


@pytest.mark.parametrize(
    ("document", "message"),
    [
        (Document(name="empty.txt", data=b""), "empty"),
        (Document(name="blank.txt", data=b"  \n \n"), "no readable text"),
        (Document(name="broken.pdf", data=b"%PDF-1.4 nonsense"), "could not be read"),
        (Document(name="fake.docx", data=b"not a zip"), "not a valid Office file"),
        (Document(name="other.docx", data=archive({"other.xml": "<a/>"})), "missing required"),
        (Document(name="app.exe", data=b"MZ\x00\x00\x00binary"), "binary format"),
        (Document(name="bundle", data=archive({"a.txt": "a"})), "archive format"),
        (
            Document(
                name="entity.docx",
                data=archive({"word/document.xml": '<!DOCTYPE x [<!ENTITY a "b">]><w:document/>'}),
            ),
            "unsupported XML",
        ),
    ],
)
def test_unreadable_documents_fail_with_a_safe_reason(document, message):
    with pytest.raises(DocumentError, match=message):
        parse(document)


def test_limits_bound_bytes_pages_text_and_decompression():
    text = Document(name="long.txt", data=b"word " * 1000)
    with pytest.raises(DocumentError, match="size limit"):
        parse(text, DocumentLimits(max_bytes=100))
    truncated = parse(text, DocumentLimits(max_chars=120))
    assert truncated.truncated and truncated.chars == 120
    with pytest.raises(DocumentError, match="more than 1 pages"):
        parse(Document(name="two.pdf", data=make_pdf([["a"], ["b"]])), DocumentLimits(max_pages=1))
    bomb = archive(
        {"word/document.xml": f'<w:document xmlns:w="{W}">' + " " * 200_000 + "</w:document>"}
    )
    assert len(bomb) < 2000
    with pytest.raises(DocumentError, match="too large when decompressed"):
        parse(Document(name="bomb.docx", data=bomb), DocumentLimits(max_archive_bytes=10_000))


def test_chunks_follow_structure_and_overlap():
    parsed = parse(Document(name="policy.md", data=POLICY.encode()))
    whole = chunk(parsed, max_chars=10_000)
    assert len(whole) == 1 and whole[0].title == "Revenue policy"

    pieces = chunk(parsed, max_chars=200, overlap=40)
    assert len(pieces) > 2
    assert [piece.index for piece in pieces] == list(range(len(pieces)))
    # Every sentence of the source appears whole in at least one chunk.
    for line in filter(None, (line.strip("# ") for line in POLICY.splitlines())):
        assert any(line in piece.text for piece in pieces), line
    assert pieces[1].text.startswith(pieces[0].text[-40:])
    assert all(len(piece.text) <= 200 + 40 + 2 for piece in pieces)

    pdf = parse(Document(name="p.pdf", data=make_pdf([["first page"], ["second page"]])))
    (both,) = chunk(pdf)
    assert (both.page_start, both.page_end) == (1, 2)

    giant = parse(Document(name="g.txt", data=("x" * 950 + ". ").encode() * 3))
    assert all(len(piece.text) <= 500 for piece in chunk(giant, max_chars=500, overlap=0))
