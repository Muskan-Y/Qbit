"""Page-aware chunking so every retrieved passage can be cited back to a page."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.services.parsing import ParsedDocument


@dataclass
class Chunk:
    id: str
    text: str
    page: int
    chunk_index: int


def _split(text: str, size: int, overlap: int) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text).strip()
    if len(text) <= size:
        return [text] if text else []
    parts: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            # prefer breaking at a paragraph, then line, then sentence boundary
            window = text[start:end]
            for sep in ("\n\n", "\n", ". "):
                cut = window.rfind(sep)
                if cut > size * 0.5:
                    end = start + cut + len(sep)
                    break
        parts.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return [p for p in parts if p]


def chunk_document(document_id: str, doc: ParsedDocument, size: int = 1200, overlap: int = 200) -> list[Chunk]:
    chunks: list[Chunk] = []
    for page in doc.pages:
        for piece in _split(page.text, size, overlap):
            idx = len(chunks)
            chunks.append(Chunk(id=f"{document_id}:{idx}", text=piece, page=page.number, chunk_index=idx))
    return chunks
