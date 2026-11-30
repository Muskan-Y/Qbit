"""Document parsing: PDF (text layer + tables), HTML and DOCX into a page-oriented structure."""

from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

SUPPORTED_TYPES = {"pdf", "html", "htm", "docx"}

# HTML/DOCX have no physical pages; we split them into pseudo-pages of this many characters.
PSEUDO_PAGE_CHARS = 4000


@dataclass
class Table:
    page: int
    rows: list[list[str]]


@dataclass
class Page:
    number: int
    text: str
    tables: list[Table] = field(default_factory=list)
    ocr: bool = False
    image_png: bytes | None = None  # rendered page, kept only for pages that need OCR


@dataclass
class ParsedDocument:
    file_type: str
    pages: list[Page]

    @property
    def full_text(self) -> str:
        return "\n\n".join(p.text for p in self.pages)


def file_type_from_name(name: str) -> str:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext == "htm":
        ext = "html"
    if ext not in SUPPORTED_TYPES:
        raise ValueError(f"Unsupported file type '.{ext}'. Supported: PDF, HTML, DOCX")
    return ext


def parse_document(data: bytes, file_type: str, ocr_min_chars: int = 40) -> ParsedDocument:
    if file_type == "pdf":
        return _parse_pdf(data, ocr_min_chars)
    if file_type in {"html", "htm"}:
        return _parse_html(data)
    if file_type == "docx":
        return _parse_docx(data)
    raise ValueError(f"Unsupported file type: {file_type}")


def _clean_cell(cell: object) -> str:
    return re.sub(r"\s+", " ", str(cell)).strip() if cell is not None else ""


def _parse_pdf(data: bytes, ocr_min_chars: int) -> ParsedDocument:
    import pdfplumber
    import pymupdf as fitz

    pages: list[Page] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf, fitz.open(stream=data, filetype="pdf") as mu:
        for i, plumber_page in enumerate(pdf.pages):
            number = i + 1
            try:
                text = plumber_page.extract_text(x_tolerance=1.5, y_tolerance=3) or ""
            except Exception:  # malformed page content streams
                logger.exception("pdfplumber text extraction failed on page %s", number)
                text = ""
            if len(text.strip()) < ocr_min_chars:
                # PyMuPDF sometimes recovers text pdfplumber misses.
                alt = mu[i].get_text("text") or ""
                if len(alt.strip()) > len(text.strip()):
                    text = alt
            tables: list[Table] = []
            try:
                for raw in plumber_page.extract_tables():
                    rows = [[_clean_cell(c) for c in row] for row in raw if row and any(c for c in row)]
                    if len(rows) >= 2:
                        tables.append(Table(page=number, rows=rows))
            except Exception:
                logger.exception("table extraction failed on page %s", number)
            page = Page(number=number, text=text, tables=tables)
            if len(text.strip()) < ocr_min_chars:
                pix = mu[i].get_pixmap(dpi=200)
                page.image_png = pix.tobytes("png")
            pages.append(page)
    return ParsedDocument(file_type="pdf", pages=pages)


def _split_pseudo_pages(blocks: list[str], tables_by_block: dict[int, list[list[list[str]]]]) -> list[Page]:
    pages: list[Page] = []
    buf: list[str] = []
    buf_tables: list[list[list[str]]] = []
    size = 0
    for idx, block in enumerate(blocks):
        buf.append(block)
        buf_tables.extend(tables_by_block.get(idx, []))
        size += len(block)
        if size >= PSEUDO_PAGE_CHARS:
            n = len(pages) + 1
            pages.append(Page(number=n, text="\n".join(buf), tables=[Table(n, t) for t in buf_tables]))
            buf, buf_tables, size = [], [], 0
    if buf:
        n = len(pages) + 1
        pages.append(Page(number=n, text="\n".join(buf), tables=[Table(n, t) for t in buf_tables]))
    return pages


def _parse_html(data: bytes) -> ParsedDocument:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(data, "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    blocks: list[str] = []
    tables_by_block: dict[int, list[list[list[str]]]] = {}
    body = soup.body or soup
    for el in body.find_all(["p", "div", "h1", "h2", "h3", "h4", "li", "table"], recursive=True):
        if el.name == "table":
            rows = []
            for tr in el.find_all("tr"):
                cells = [_clean_cell(td.get_text(" ")) for td in tr.find_all(["td", "th"])]
                cells = [c for c in cells if c not in {"", "$"}]
                if cells:
                    rows.append(cells)
            if rows:
                blocks.append("\n".join(" ".join(r) for r in rows))
                tables_by_block.setdefault(len(blocks) - 1, []).append(rows)
            el.decompose()
            continue
        if el.find(["p", "div", "table", "li"]):
            continue  # only leaf-ish blocks, avoid duplicating nested text
        text = _clean_cell(el.get_text(" "))
        if text:
            blocks.append(text)
    if not blocks:
        blocks = [t for t in (line.strip() for line in soup.get_text("\n").splitlines()) if t]
    return ParsedDocument(file_type="html", pages=_split_pseudo_pages(blocks, tables_by_block))


def _parse_docx(data: bytes) -> ParsedDocument:
    import docx
    from docx.table import Table as DocxTable
    from docx.text.paragraph import Paragraph

    document = docx.Document(io.BytesIO(data))
    blocks: list[str] = []
    tables_by_block: dict[int, list[list[list[str]]]] = {}
    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            text = _clean_cell(Paragraph(child, document).text)
            if text:
                blocks.append(text)
        elif tag == "tbl":
            table = DocxTable(child, document)
            rows = []
            for row in table.rows:
                cells: list[str] = []
                seen: list = []  # hold element refs so identity checks stay valid
                for cell in row.cells:
                    if any(cell._tc is tc for tc in seen):  # horizontally merged cells repeat the same element
                        continue
                    seen.append(cell._tc)
                    cells.append(_clean_cell(cell.text))
                if any(cells):
                    rows.append(cells)
            if rows:
                blocks.append("\n".join(" ".join(r) for r in rows))
                tables_by_block.setdefault(len(blocks) - 1, []).append(rows)
    return ParsedDocument(file_type="docx", pages=_split_pseudo_pages(blocks, tables_by_block))
