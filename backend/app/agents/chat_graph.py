"""Chat workflow (LangGraph). The Orchestrator routes the query, specialists gather evidence in
parallel, the Visualization Agent attaches charts; the Reasoning Agent then streams the answer.

    route -> ┬-> retrieve (RAG Agent)          ┬-> visualize -> END
             ├-> analytics (Trend/DCF Agents)  ┤
             └-> market (Market Agent)         ┘
"""

from __future__ import annotations

import logging
import operator
import re
from typing import Annotated, Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from app.agents.context import company_label, document_brief, market_brief, years_of
from app.agents.prompts import ROUTER_SYSTEM
from app.agents.rag import retrieve
from app.db import SessionLocal
from app.finance import charts
from app.finance.dcf import build_assumptions, run_dcf
from app.finance.indicators import compute_all, signals
from app.finance.metrics import METRICS
from app.models import Document
from app.services import market_data
from app.services.llm import get_llm
from app.services.vectorstore import Hit

logger = logging.getLogger(__name__)

Intent = Literal["qa", "trend", "compare", "chart", "market", "valuation", "committee"]


class RouteDecision(BaseModel):
    intent: Intent
    metrics: list[str] = Field(description=f"Canonical metric names from: {', '.join(METRICS)}")
    tickers: list[str]
    wants_chart: bool


class ChatState(TypedDict, total=False):
    query: str
    user_id: str
    document_ids: list[str]
    route: RouteDecision
    hits: list[Hit]
    analytics: Annotated[list[str], operator.add]
    charts: Annotated[list[dict], operator.add]
    trace: Annotated[list[str], operator.add]


_KEYWORDS: list[tuple[Intent, re.Pattern[str]]] = [
    ("committee", re.compile(r"\b(buy|sell|hold|bull|bear|recommend|investment (thesis|committee)|should i invest)\b", re.I)),
    ("valuation", re.compile(r"\b(dcf|intrinsic value|fair value|valuation|discounted cash|wacc|undervalued|overvalued)\b", re.I)),
    ("market", re.compile(r"\b(stock price|share price|rsi|macd|moving average|bollinger|ema|sma|technical|analyst rating|price target)\b", re.I)),
    ("compare", re.compile(r"\b(compare|comparison|versus|vs\.?|relative to|against)\b", re.I)),
    ("chart", re.compile(r"\b(chart|plot|graph|visuali[sz]e|show me)\b", re.I)),
    ("trend", re.compile(r"\b(grow|growth|trend|cagr|over the (last|past)|year[- ]over[- ]year|yoy|margin|change[ds]?|increase|decline)\b", re.I)),
]
_METRIC_WORDS = {
    "revenue": r"revenue|sales|top line",
    "gross_profit": r"gross (profit|margin)",
    "operating_income": r"operating (income|profit)|ebit\b",
    "ebitda": r"ebitda",
    "net_income": r"net (income|profit|earnings)|profit\b|earnings\b",
    "eps": r"\beps\b|earnings per share",
    "free_cash_flow": r"free cash flow|fcf",
    "operating_cash_flow": r"operating cash flow|cash from operations",
    "debt": r"\bdebt\b|borrowings|leverage",
    "cash": r"\bcash\b(?! flow)",
    "assets": r"assets",
    "equity": r"equity",
}
_TICKER_RE = re.compile(r"(?:\$|\b(?:ticker|symbol)\s+)([A-Z]{1,5})\b|\b([A-Z]{2,5})\b(?=\s+(?:stock|shares))")


def keyword_route(query: str) -> RouteDecision | None:
    intent: Intent | None = None
    for name, pattern in _KEYWORDS:
        if pattern.search(query):
            intent = name
            break
    metrics = [m for m, p in _METRIC_WORDS.items() if re.search(p, query, re.I)]
    tickers = [a or b for a, b in _TICKER_RE.findall(query)]
    wants_chart = bool(re.search(r"\b(chart|plot|graph|visuali[sz]e|trend)\b", query, re.I))
    if intent is None:
        return None
    return RouteDecision(intent=intent, metrics=metrics, tickers=tickers, wants_chart=wants_chart)


def route_node(state: ChatState) -> ChatState:
    query = state["query"]
    decision = keyword_route(query)
    via = "keywords"
    if decision is None:
        if get_llm().enabled:
            try:
                decision = get_llm().structured(system=ROUTER_SYSTEM, content=query, output_model=RouteDecision,
                                                effort="low", max_tokens=2000)
                via = "llm"
            except Exception:
                logger.exception("LLM routing failed")
        if decision is None:
            decision = RouteDecision(intent="qa", metrics=[], tickers=[], wants_chart=False)
            via = "default"
    decision.metrics = [m for m in decision.metrics if m in METRICS]
    decision.tickers = [t.upper() for t in decision.tickers][:3]
    return {"route": decision, "trace": [f"orchestrator: intent={decision.intent} via {via}"]}


def _docs(db, state: ChatState) -> list[Document]:
    q = db.query(Document).filter(Document.user_id == state["user_id"], Document.status == "completed")
    if state.get("document_ids"):
        q = q.filter(Document.id.in_(state["document_ids"]))
    return q.order_by(Document.upload_time.desc()).limit(6).all()


def retrieve_node(state: ChatState) -> ChatState:
    hits = retrieve(state["query"], state["user_id"], state.get("document_ids"))
    return {"hits": hits, "trace": [f"rag: retrieved {len(hits)} passages"]}


def analytics_node(state: ChatState) -> ChatState:
    route = state["route"]
    db = SessionLocal()
    try:
        docs = _docs(db, state)
        if not docs:
            return {"trace": ["analytics: no processed documents in scope"]}
        briefs = [document_brief(d) for d in docs]
        if route.intent == "valuation":
            briefs.append(_quick_dcf(docs[0]))
        if route.intent == "committee":
            briefs.append("Note: the full multi-agent Investment Committee (bull/bear/neutral/risk/judge) "
                          "is available on the Committee page for a formal recommendation.")
        return {"analytics": briefs, "trace": [f"analytics: briefed {len(docs)} document(s)"]}
    finally:
        db.close()


def _quick_dcf(doc: Document) -> str:
    snapshot = None
    if doc.ticker:
        try:
            snapshot = market_data.get_snapshot(doc.ticker)
        except Exception as exc:
            logger.info("market snapshot unavailable for DCF: %s", exc)
    try:
        a = build_assumptions(years_of(doc), snapshot)
        r = run_dcf(a)
    except ValueError as exc:
        return f"DCF not computable for {company_label(doc)}: {exc}"
    return (f"Computed base-case DCF for {company_label(doc)}: intrinsic value/share {r['intrinsic_value']}, "
            f"current price {r['current_price']}, upside {r['upside']}%, WACC {r['wacc']['wacc']:.2%}, "
            f"terminal growth {a.terminal_growth:.1%}, FCF margin {a.fcf_margin:.1%}, "
            f"terminal value share of EV {r['terminal_value_share']:.0%}. Notes: {' '.join(a.notes)}")


def market_node(state: ChatState) -> ChatState:
    route = state["route"]
    tickers = list(route.tickers)
    if not tickers and route.intent in {"market", "valuation", "committee"}:
        db = SessionLocal()
        try:
            tickers = [d.ticker for d in _docs(db, state) if d.ticker][:1]
        finally:
            db.close()
    if not tickers:
        return {}
    briefs, figs = [], []
    for t in tickers[:2]:
        try:
            snap = market_data.get_snapshot(t)
            hist = market_data.get_history(t, "1y")
            df = compute_all(hist)
            briefs.append(f"### Market data: {t}\n" + market_brief(snap, market_data.price_performance(hist), signals(df)))
            if route.intent == "market":
                figs.append({"id": f"price_{t}", "figure": charts.price_chart(df, t)})
        except Exception as exc:
            briefs.append(f"Market data for {t} unavailable: {exc}")
    return {"analytics": briefs, "charts": figs, "trace": [f"market: fetched {', '.join(tickers[:2])}"]}


def visualize_node(state: ChatState) -> ChatState:
    route = state["route"]
    if not (route.wants_chart or route.intent in {"trend", "chart", "compare"}):
        return {}
    db = SessionLocal()
    try:
        docs = _docs(db, state)
        figs: list[dict] = []
        metrics = route.metrics or ["revenue"]
        if route.intent == "compare" and len(docs) > 1:
            companies = [{"name": company_label(d), "years": years_of(d)} for d in docs]
            for m in metrics[:2]:
                figs.append({"id": f"compare_{m}", "figure": charts.comparison_chart(companies, m)})
        elif docs:
            doc = docs[0]
            years = years_of(doc)
            if years:
                absolute = [m for m in metrics if m != "eps"]
                if absolute:
                    figs.append({"id": "trend", "figure": charts.metric_trend(
                        years, absolute[:3], title=f"{company_label(doc)}: " + ", ".join(absolute[:3]).replace("_", " "))})
                if "eps" in metrics:
                    figs.append({"id": "eps", "figure": charts.metric_trend(years, ["eps"])})
                if doc.analysis and re.search(r"margin", state["query"], re.I):
                    figs.append({"id": "margins", "figure": charts.margin_chart(doc.analysis)})
                elif doc.analysis and route.intent == "trend":
                    figs.append({"id": "growth", "figure": charts.growth_chart(doc.analysis, absolute[0] if absolute else "revenue")})
        return {"charts": figs, "trace": [f"visualization: {len(figs)} chart(s)"]}
    finally:
        db.close()


def build_chat_graph():
    g = StateGraph(ChatState)
    g.add_node("route", route_node)
    g.add_node("retrieve", retrieve_node)
    g.add_node("analytics", analytics_node)
    g.add_node("market", market_node)
    g.add_node("visualize", visualize_node)
    g.add_edge(START, "route")
    for n in ("retrieve", "analytics", "market"):
        g.add_edge("route", n)
    g.add_edge(["retrieve", "analytics", "market"], "visualize")
    g.add_edge("visualize", END)
    return g.compile()


_graph = None


def plan(query: str, user_id: str, document_ids: list[str] | None) -> dict[str, Any]:
    global _graph
    if _graph is None:
        _graph = build_chat_graph()
    return _graph.invoke({"query": query, "user_id": user_id, "document_ids": document_ids or [],
                          "analytics": [], "charts": [], "trace": []})
