"""OCR for scanned pages. Engine order for `auto`: Tesseract -> PaddleOCR -> Claude vision."""

from __future__ import annotations

import io
import logging
import shutil
from functools import lru_cache

from app.config import get_settings
from app.services.llm import get_llm

logger = logging.getLogger(__name__)


@lru_cache
def _tesseract_available() -> bool:
    settings = get_settings()
    try:
        import pytesseract
    except ImportError:
        return False
    if settings.tesseract_cmd:
        pytesseract.pytesseract.tesseract_cmd = settings.tesseract_cmd
        return True
    return shutil.which("tesseract") is not None


@lru_cache
def _paddle():
    try:
        from paddleocr import PaddleOCR  # optional heavy dependency
    except ImportError:
        return None
    return PaddleOCR(use_angle_cls=True, lang="en", show_log=False)


def _ocr_tesseract(png: bytes) -> str:
    import pytesseract
    from PIL import Image

    # psm 6 = uniform block of text; preserve_interword_spaces keeps table columns apart
    return pytesseract.image_to_string(
        Image.open(io.BytesIO(png)), config="--psm 6 -c preserve_interword_spaces=1"
    )


def _ocr_paddle(png: bytes) -> str:
    import numpy as np
    from PIL import Image

    engine = _paddle()
    result = engine.ocr(np.array(Image.open(io.BytesIO(png)).convert("RGB")), cls=True)
    lines: list[tuple[float, float, str]] = []
    for item in result[0] or []:
        box, (text, _conf) = item
        lines.append((box[0][1], box[0][0], text))
    # group words into rows by y coordinate
    lines.sort()
    rows: list[list[tuple[float, str]]] = []
    last_y = None
    for y, x, text in lines:
        if last_y is None or abs(y - last_y) > 12:
            rows.append([])
            last_y = y
        rows[-1].append((x, text))
    return "\n".join("  ".join(t for _, t in sorted(r)) for r in rows)


def available_engines() -> list[str]:
    engines = []
    if _tesseract_available():
        engines.append("tesseract")
    if _paddle() is not None:
        engines.append("paddle")
    if get_llm().enabled:
        engines.append("claude")
    return engines


def ocr_page(png: bytes) -> tuple[str, str]:
    """Returns (text, engine_used). Empty text if no engine is available."""
    settings = get_settings()
    if settings.ocr_engine == "none":
        return "", "none"
    order = [settings.ocr_engine] if settings.ocr_engine != "auto" else ["tesseract", "paddle", "claude"]
    for engine in order:
        try:
            if engine == "tesseract" and _tesseract_available():
                return _ocr_tesseract(png), engine
            if engine == "paddle" and _paddle() is not None:
                return _ocr_paddle(png), engine
            if engine == "claude" and get_llm().enabled:
                return get_llm().transcribe_image(png), engine
        except Exception:
            logger.exception("OCR engine %s failed", engine)
    return "", "none"
