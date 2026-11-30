from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models import Document


class UploadResponse(BaseModel):
    document_id: str
    status: str


class ExtractRequest(BaseModel):
    document_id: str
    rerun: bool = False


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    document_ids: list[str] = []
    session_id: str | None = None
    history: list[ChatTurn] = []


class ChartRequest(BaseModel):
    document_ids: list[str] = Field(min_length=1)
    metrics: list[str] = ["revenue"]
    kind: Literal["auto", "line", "bar", "growth", "margins", "compare"] = "auto"


class ReportRequest(BaseModel):
    document_id: str


class CompareRequest(BaseModel):
    document_ids: list[str] = Field(min_length=2, max_length=8)
    metrics: list[str] = ["revenue", "net_income", "net_margin"]


class DCFRequest(BaseModel):
    document_id: str
    use_market_data: bool = True
    revenue_growth: float | list[float] | None = Field(None, description="Decimal, e.g. 0.08")
    fcf_margin: float | None = None
    terminal_growth: float | None = None
    beta: float | None = None
    risk_free_rate: float | None = None
    equity_risk_premium: float | None = None
    pre_tax_cost_of_debt: float | None = None
    tax_rate: float | None = None
    shares_outstanding: float | None = None
    current_price: float | None = None


class CommitteeRequest(BaseModel):
    document_id: str


class TokenRequest(BaseModel):
    email: str


def document_summary(doc: Document) -> dict[str, Any]:
    return {
        "id": doc.id,
        "file_name": doc.file_name,
        "file_type": doc.file_type,
        "upload_time": doc.upload_time.isoformat() if isinstance(doc.upload_time, datetime) else doc.upload_time,
        "status": doc.status,
        "status_detail": doc.status_detail,
        "company_name": doc.company_name,
        "ticker": doc.ticker,
        "currency": doc.currency,
        "page_count": doc.page_count,
        "ocr_pages": doc.ocr_pages,
        "years": [f.year for f in doc.financials],
        "validation_score": (doc.validation or {}).get("score"),
    }


def financial_rows(doc: Document) -> list[dict[str, Any]]:
    from app.finance.metrics import METRICS

    return [{"year": f.year, **{m: getattr(f, m) for m in METRICS}, "provenance": f.provenance or {}}
            for f in doc.financials]
