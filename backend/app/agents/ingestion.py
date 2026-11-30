"""Ingestion workflow (LangGraph):

    load+parse -> [OCR Agent if scanned pages] -> ┬-> Extraction Agent -> Validation Agent -> Trend Agent ┬-> persist
                                                 └-> Vectorization (index) ---------------------------------┘
"""

from __future__ import annotations

import logging
import operator
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents.extraction import ExtractionOutput, run_extraction
from app.config import get_settings
from app.db import session_scope
from app.finance.trends import analyze
from app.finance.validation import validate_financials
from app.models import Document, ExtractedFinancials
from app.services.chunking import chunk_document
from app.services.ocr import ocr_page
from app.services.parsing import ParsedDocument, parse_document
from app.services.storage import get_storage
from app.services.vectorstore import get_vector_store

logger = logging.getLogger(__name__)


class IngestState(TypedDict, total=False):
    document_id: str
    user_id: str
    file_type: str
    s3_url: str
    file_name: str
    parsed: ParsedDocument
    ocr_pages: int
    ocr_engines: list[str]
    extraction: ExtractionOutput
    validation: dict
    analysis: dict
    chunks_indexed: int
    log: Annotated[list[str], operator.add]


def _set_status(document_id: str, status: str, detail: str | None = None, **fields: Any) -> None:
    with session_scope() as db:
        doc = db.get(Document, document_id)
        if doc:
            doc.status = status
            doc.status_detail = detail
            for k, v in fields.items():
                setattr(doc, k, v)


def parse_node(state: IngestState) -> IngestState:
    _set_status(state["document_id"], "parsing")
    data = get_storage().get(state["s3_url"])
    parsed = parse_document(data, state["file_type"], get_settings().ocr_min_chars_per_page)
    if not parsed.pages:
        raise ValueError("Document contains no readable pages")
    _set_status(state["document_id"], "parsing", page_count=len(parsed.pages))
    return {"parsed": parsed, "log": [f"parsed {len(parsed.pages)} pages ({state['file_type']})"]}


def needs_ocr(state: IngestState) -> str:
    return "ocr" if any(p.image_png for p in state["parsed"].pages) else "fanout"


def ocr_node(state: IngestState) -> IngestState:
    _set_status(state["document_id"], "ocr")
    parsed = state["parsed"]
    done, engines = 0, set()
    for page in parsed.pages:
        if not page.image_png:
            continue
        text, engine = ocr_page(page.image_png)
        page.image_png = None
        if text.strip():
            page.text, page.ocr = text, True
            done += 1
            engines.add(engine)
    note = f"OCR recovered text on {done} page(s) via {', '.join(sorted(engines)) or 'no engine'}"
    return {"parsed": parsed, "ocr_pages": done, "ocr_engines": sorted(engines), "log": [note]}


def fanout_node(state: IngestState) -> IngestState:
    _set_status(state["document_id"], "extracting")
    return {}


def extract_node(state: IngestState) -> IngestState:
    result = run_extraction(state["parsed"])
    return {"extraction": result,
            "log": [f"extracted {len(result.years)} fiscal year(s) via {'+'.join(result.methods) or 'none'}"]}


def validate_node(state: IngestState) -> IngestState:
    ex = state["extraction"]
    validation = validate_financials(ex.values(), ex.conflicts, ex.derived())
    return {"validation": validation, "log": [f"validation score {validation['score']}"]}


def analyze_node(state: IngestState) -> IngestState:
    return {"analysis": analyze(state["extraction"].values())}


def index_node(state: IngestState) -> IngestState:
    s = get_settings()
    chunks = chunk_document(state["document_id"], state["parsed"], s.chunk_size, s.chunk_overlap)
    store = get_vector_store()
    store.delete_document(state["document_id"])
    store.add(chunks, {"document_id": state["document_id"], "user_id": state["user_id"],
                       "file_name": state["file_name"]})
    return {"chunks_indexed": len(chunks), "log": [f"indexed {len(chunks)} chunks"]}


def persist_node(state: IngestState) -> IngestState:
    ex = state["extraction"]
    with session_scope() as db:
        doc = db.get(Document, state["document_id"])
        if doc is None:
            return {}
        doc.financials.clear()
        db.flush()
        for year, metrics in ex.years.items():
            row = ExtractedFinancials(document_id=doc.id, year=year)
            for metric, mv in metrics.items():
                setattr(row, metric, mv.value)
            row.provenance = {m: {"source": mv.source, "page": mv.page, "confidence": mv.confidence}
                              for m, mv in metrics.items()}
            doc.financials.append(row)
        doc.company_name = ex.company_name or doc.company_name
        ticker = doc.ticker or ex.ticker  # user-supplied ticker wins
        doc.ticker = ticker.upper()[:16] if ticker else None
        doc.currency = ex.currency or doc.currency
        doc.validation = state.get("validation")
        doc.analysis = state.get("analysis")
        doc.ocr_pages = state.get("ocr_pages", 0)
        doc.status = "completed"
        doc.status_detail = "; ".join(state.get("log", []))
    return {}


def build_ingestion_graph():
    g = StateGraph(IngestState)
    g.add_node("parse", parse_node)
    g.add_node("ocr", ocr_node)
    g.add_node("fanout", fanout_node)
    g.add_node("extract", extract_node)
    g.add_node("validate", validate_node)
    g.add_node("analyze", analyze_node)
    g.add_node("index", index_node)
    g.add_node("persist", persist_node)
    g.add_edge(START, "parse")
    g.add_conditional_edges("parse", needs_ocr, {"ocr": "ocr", "fanout": "fanout"})
    g.add_edge("ocr", "fanout")
    g.add_edge("fanout", "extract")
    g.add_edge("fanout", "index")
    g.add_edge("extract", "validate")
    g.add_edge("validate", "analyze")
    g.add_edge(["analyze", "index"], "persist")
    g.add_edge("persist", END)
    return g.compile()


_graph = None


def run_ingestion(document_id: str) -> None:
    """Entry point for the background job."""
    global _graph
    if _graph is None:
        _graph = build_ingestion_graph()
    with session_scope() as db:
        doc = db.get(Document, document_id)
        if doc is None:
            return
        init: IngestState = {
            "document_id": doc.id, "user_id": doc.user_id, "file_type": doc.file_type,
            "s3_url": doc.s3_url, "file_name": doc.file_name, "log": [],
        }
    try:
        _graph.invoke(init)
    except Exception as exc:
        logger.exception("ingestion failed for %s", document_id)
        _set_status(document_id, "failed", f"{type(exc).__name__}: {exc}")
