"""DCF Valuation Agent and Market Intelligence / Technical Indicator Agent."""

from __future__ import annotations

import json
import logging

import plotly.graph_objects as go

from app.agents.context import company_label, market_brief, years_of
from app.agents.prompts import DCF_SYSTEM, MARKET_SYSTEM
from app.config import get_settings
from app.finance import charts
from app.finance.dcf import build_assumptions, full_valuation
from app.finance.indicators import compute_all, signals
from app.models import Document
from app.services import market_data
from app.services.llm import get_llm

logger = logging.getLogger(__name__)


def _narrative(system: str, payload: dict) -> str | None:
    if not get_llm().enabled:
        return None
    try:
        return get_llm().complete(system=system, content=json.dumps(payload, default=str), effort="medium",
                                  max_tokens=8000)
    except Exception:
        logger.exception("narrative generation failed")
        return None


def _fcf_chart(result: dict) -> dict:
    fig = go.Figure()
    proj = result["projections"]
    x = [f"Y{p['year']}" for p in proj]
    fig.add_bar(x=x, y=[p["fcf"] / 1e9 for p in proj], name="Projected FCF",
                marker={"color": charts.SERIES[0], "cornerradius": 4},
                hovertemplate="FCF %{y:,.2f}B<extra></extra>")
    fig.add_bar(x=x, y=[p["pv_fcf"] / 1e9 for p in proj], name="Present value",
                marker={"color": charts.SERIES[1], "cornerradius": 4},
                hovertemplate="PV %{y:,.2f}B<extra></extra>")
    return charts._layout(fig, "Projected free cash flow vs present value", "B", barmode="group")


def run_dcf_agent(doc: Document, overrides: dict | None = None, use_market: bool = True) -> dict:
    s = get_settings()
    snapshot, market_error = None, None
    if use_market and doc.ticker:
        try:
            snapshot = market_data.get_snapshot(doc.ticker)
        except Exception as exc:
            market_error = str(exc)
    assumptions = build_assumptions(years_of(doc), snapshot, overrides,
                                    risk_free_rate=s.risk_free_rate, equity_risk_premium=s.equity_risk_premium)
    result = full_valuation(assumptions)
    result["company"] = company_label(doc)
    result["market_error"] = market_error
    result["charts"] = [
        {"id": "dcf_fcf", "figure": _fcf_chart(result)},
        {"id": "dcf_sensitivity", "figure": charts.sensitivity_heatmap(result["sensitivity"], result["current_price"])},
    ]
    summary = {k: result[k] for k in ("intrinsic_value", "current_price", "upside", "enterprise_value",
                                      "equity_value", "terminal_value_share", "wacc", "sensitivity")}
    summary["assumptions"] = result["assumptions"]
    summary["historical"] = {str(y): v for y, v in years_of(doc).items()}
    result["narrative"] = _narrative(DCF_SYSTEM, summary)
    return result


def run_market_agent(ticker: str, period: str = "1y", narrative: bool = True) -> dict:
    ticker = market_data.normalize_ticker(ticker)
    snapshot = market_data.get_snapshot(ticker)
    hist = market_data.get_history(ticker, period)
    df = compute_all(hist)
    perf = market_data.price_performance(hist)
    sig = signals(df)
    return {
        "ticker": ticker,
        "snapshot": snapshot,
        "performance": perf,
        "indicators": sig,
        "chart": charts.price_chart(df, ticker),
        "narrative": _narrative(MARKET_SYSTEM, {"brief": market_brief(snapshot, perf, sig)}) if narrative else None,
    }
