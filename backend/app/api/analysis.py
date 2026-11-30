"""Charts, reports, comparisons, valuation, committee, market and system endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.agents.committee import run_committee
from app.agents.context import company_label, years_of
from app.agents.report import generate_report
from app.agents.specialists import run_dcf_agent, run_market_agent
from app.api.deps import owned_document, owned_documents
from app.config import get_settings
from app.db import get_db
from app.finance import charts
from app.finance.metrics import METRICS
from app.finance.trends import MARGINS
from app.models import AuditLog, Report, User
from app.schemas import ChartRequest, CommitteeRequest, CompareRequest, DCFRequest, ReportRequest, TokenRequest
from app.security import audit, enforce_report_quota, get_current_user, issue_dev_token
from app.services import market_data
from app.services.llm import LLMError, get_llm
from app.services.ocr import available_engines

router = APIRouter()
ALLOWED_METRICS = set(METRICS) | set(MARGINS)


def _check_metrics(metrics: list[str]) -> list[str]:
    bad = [m for m in metrics if m not in ALLOWED_METRICS]
    if bad:
        raise HTTPException(400, f"Unknown metric(s): {bad}. Allowed: {sorted(ALLOWED_METRICS)}")
    return metrics


def _with_margins(doc) -> dict[int, dict]:
    years = years_of(doc)
    margins = (doc.analysis or {}).get("margins", {})
    for y, m in years.items():
        m.update(margins.get(str(y), margins.get(y, {})))
    return years


@router.post("/chart", tags=["visualization"])
def make_chart(body: ChartRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    metrics = _check_metrics(body.metrics)
    docs = owned_documents(db, user, body.document_ids)
    if body.kind == "compare" or len(docs) > 1:
        companies = [{"name": company_label(d), "years": _with_margins(d)} for d in docs]
        out = [{"id": f"compare_{m}", "figure": charts.comparison_chart(companies, m)} for m in metrics]
    else:
        doc = docs[0]
        years = years_of(doc)
        if body.kind == "auto":
            out = charts.auto_charts(years, doc.analysis or {})
        elif body.kind == "growth":
            out = [{"id": f"growth_{m}", "figure": charts.growth_chart(doc.analysis or {}, m)} for m in metrics]
        elif body.kind == "margins":
            out = [{"id": "margins", "figure": charts.margin_chart(doc.analysis or {})}]
        else:
            out = [{"id": f"{body.kind}_{'_'.join(metrics)}",
                    "figure": charts.metric_trend(years, metrics, kind=body.kind)}]
    audit(db, user, "chart.generate", ",".join(body.document_ids), {"kind": body.kind, "metrics": metrics})
    return {"charts": out}


@router.post("/report", tags=["reports"])
async def make_report(body: ReportRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    doc = owned_document(db, user, body.document_id, require_completed=True)
    enforce_report_quota(db, user)
    try:
        text = await run_in_threadpool(generate_report, doc)
    except LLMError as exc:
        raise HTTPException(502, str(exc)) from exc
    report = Report(document_id=doc.id, user_id=user.id, kind="research", report_text=text)
    db.add(report)
    db.commit()
    audit(db, user, "report.generate", report.id, {"document_id": doc.id, "llm": get_llm().enabled})
    return {"report_id": report.id, "document_id": doc.id, "report_text": text,
            "generated_at": report.generated_at.isoformat()}


@router.get("/reports", tags=["reports"])
def list_reports(document_id: str | None = None, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    q = db.query(Report).filter(Report.user_id == user.id)
    if document_id:
        q = q.filter(Report.document_id == document_id)
    return [{"id": r.id, "document_id": r.document_id, "kind": r.kind, "generated_at": r.generated_at.isoformat(),
             "report_text": r.report_text} for r in q.order_by(Report.generated_at.desc()).all()]


@router.post("/compare", tags=["analysis"])
def compare(body: CompareRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    metrics = _check_metrics(body.metrics)
    docs = owned_documents(db, user, body.document_ids)
    companies = []
    for d in docs:
        years = _with_margins(d)
        latest = max(years) if years else None
        growth = (d.analysis or {}).get("growth", {})
        companies.append({
            "document_id": d.id,
            "name": company_label(d),
            "currency": d.currency,
            "latest_year": latest,
            "latest": {m: years[latest].get(m) for m in metrics} if latest else {},
            "cagr": {m: growth.get(m, {}).get("cagr") for m in metrics if m in growth},
            "health_score": ((d.analysis or {}).get("health") or {}).get("score"),
            "years": years,
        })
    currencies = {c["currency"] for c in companies if c["currency"]}
    out_charts = [{"id": f"compare_{m}", "figure": charts.comparison_chart(companies, m)} for m in metrics]
    audit(db, user, "analysis.compare", ",".join(body.document_ids))
    return {"companies": [{k: v for k, v in c.items() if k != "years"} for c in companies], "charts": out_charts,
            "warnings": ["Companies report in different currencies; values are not converted."]
            if len(currencies) > 1 else []}


@router.post("/valuation/dcf", tags=["valuation"])
async def dcf(body: DCFRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    doc = owned_document(db, user, body.document_id, require_completed=True)
    overrides = body.model_dump(exclude={"document_id", "use_market_data"}, exclude_none=True)
    try:
        result = await run_in_threadpool(run_dcf_agent, doc, overrides, body.use_market_data)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    audit(db, user, "valuation.dcf", doc.id, {"intrinsic_value": result["intrinsic_value"]})
    return result


@router.post("/committee", tags=["committee"])
async def committee(body: CommitteeRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    doc = owned_document(db, user, body.document_id, require_completed=True)
    try:
        result = await run_in_threadpool(run_committee, doc)
    except LLMError as exc:
        raise HTTPException(502, str(exc)) from exc
    audit(db, user, "committee.run", doc.id, {"verdict": result["verdict"]})
    return {"document_id": doc.id, "company": company_label(doc), **result}


@router.get("/market/{ticker}", tags=["market"])
async def market(ticker: str, period: str = Query("1y"), narrative: bool = True,
                 db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        result = await run_in_threadpool(run_market_agent, ticker, period, narrative)
    except market_data.MarketDataError as exc:
        raise HTTPException(404, str(exc)) from exc
    audit(db, user, "market.lookup", result["ticker"], {"period": period})
    return result


@router.get("/system/status", tags=["system"])
def system_status(user: User = Depends(get_current_user)):
    s = get_settings()
    return {
        "llm_enabled": get_llm().enabled,
        "llm_model": s.llm_model if get_llm().enabled else None,
        "vector_backend": s.vector_backend,
        "storage_backend": s.storage_backend,
        "ocr_engines": available_engines(),
        "market_provider": s.market_provider,
        "auth_mode": s.auth_mode,
        "user": {"email": user.email, "plan": user.subscription_type},
    }


@router.get("/audit", tags=["system"])
def audit_log(limit: int = 100, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = (db.query(AuditLog).filter(AuditLog.user_id == user.id).order_by(AuditLog.timestamp.desc())
            .limit(min(limit, 500)).all())
    return [{"id": r.id, "action": r.action, "resource_id": r.resource_id, "details": r.details,
             "timestamp": r.timestamp.isoformat()} for r in rows]


@router.post("/auth/token", tags=["auth"])
def dev_token(body: TokenRequest):
    s = get_settings()
    if s.environment == "prod" or s.auth_mode != "jwt" or not s.jwt_secret or s.jwt_jwks_url:
        raise HTTPException(404, "Not available")
    return {"access_token": issue_dev_token(body.email), "token_type": "bearer"}
