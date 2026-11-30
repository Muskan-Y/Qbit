import io

from PIL import Image, ImageDraw

from app.agents import ingestion
from app.finance.table_extractor import extract_financials
from app.services.parsing import parse_document

SCANNED_TEXT = """Consolidated Statements of Operations
(In millions, except per share data)
Fiscal Year  2024  2023
Total revenue  5,000  4,000
Net income  800  600"""


def _scanned_pdf() -> bytes:
    import pymupdf

    img = Image.new("RGB", (1200, 800), "white")
    ImageDraw.Draw(img).multiline_text((60, 60), SCANNED_TEXT, fill="black", spacing=20)
    png = io.BytesIO()
    img.save(png, format="PNG")
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(page.rect, stream=png.getvalue())
    return doc.tobytes()


def test_scanned_page_routed_to_ocr(monkeypatch):
    parsed = parse_document(_scanned_pdf(), "pdf")
    assert parsed.pages[0].image_png, "image-only page must be rendered for OCR"
    assert ingestion.needs_ocr({"parsed": parsed}) == "ocr"

    monkeypatch.setattr(ingestion, "ocr_page", lambda png: (SCANNED_TEXT, "tesseract"))
    monkeypatch.setattr(ingestion, "_set_status", lambda *a, **k: None)
    out = ingestion.ocr_node({"document_id": "x", "parsed": parsed})
    assert out["ocr_pages"] == 1 and out["ocr_engines"] == ["tesseract"]
    assert out["parsed"].pages[0].ocr and out["parsed"].pages[0].image_png is None

    got = extract_financials(out["parsed"])
    assert got[2024]["revenue"].value == 5_000e6
    assert got[2023]["net_income"].value == 600e6
