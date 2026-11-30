"""Helpers that turn persisted extraction/analysis into compact, LLM-ready evidence."""

from __future__ import annotations

import json
from typing import Any

from app.finance.metrics import METRIC_LABELS, METRICS
from app.models import Document

TABLE_METRICS = ("revenue", "gross_profit", "operating_income", "ebitda", "net_income", "eps",
                 "operating_cash_flow", "free_cash_flow", "cash", "debt", "assets", "liabilities", "equity")


def years_of(doc: Document) -> dict[int, dict[str, float | None]]:
    return {f.year: {m: getattr(f, m) for m in METRICS} for f in doc.financials}


def company_label(doc: Document) -> str:
    name = doc.company_name or doc.file_name
    return f"{name} ({doc.ticker})" if doc.ticker else name


def fmt_value(value: float | None, metric: str = "", currency: str | None = None) -> str:
    if value is None:
        return "—"
    if metric == "eps":
        return f"{value:,.2f}"
    sign = "-" if value < 0 else ""
    v = abs(value)
    for factor, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if v >= factor:
            return f"{sign}{v / factor:,.2f}{suffix}"
    return f"{sign}{v:,.2f}"


def financial_table_md(doc: Document) -> str:
    years = years_of(doc)
    if not years:
        return "_No financial statement data was extracted._"
    ordered = sorted(years)
    header = "| Metric | " + " | ".join(f"FY{y}" for y in ordered) + " |"
    sep = "|---|" + "---|" * len(ordered)
    rows = []
    for m in TABLE_METRICS:
        if any(years[y].get(m) is not None for y in ordered):
            rows.append(f"| {METRIC_LABELS[m]} | " + " | ".join(fmt_value(years[y].get(m), m) for y in ordered) + " |")
    unit = f"Currency: {doc.currency or 'unknown'}; values absolute (K/M/B/T suffixes), EPS per share."
    return "\n".join([unit, header, sep, *rows])


def analytics_md(doc: Document) -> str:
    a = doc.analysis or {}
    if not a:
        return ""
    lines = []
    for metric, g in (a.get("growth") or {}).items():
        yoy = ", ".join(f"FY{y}: {v:+.1f}%" for y, v in g.get("yoy", {}).items())
        cagr = f"CAGR {g['cagr']:.1f}%" if g.get("cagr") is not None else "CAGR n/a"
        lines.append(f"- {METRIC_LABELS.get(metric, metric)}: {cagr}; trend {g.get('trend')}; YoY {yoy or 'n/a'}")
    for year, m in sorted((a.get("margins") or {}).items(), key=lambda kv: int(kv[0])):
        lines.append(f"- FY{year} margins: " + ", ".join(f"{k.replace('_', ' ')} {v:.1f}%" for k, v in m.items()))
    for year, r in sorted((a.get("ratios") or {}).items(), key=lambda kv: int(kv[0])):
        parts = [f"{k.replace('_', ' ')} {fmt_value(v) if k == 'net_debt' else v}" for k, v in r.items()]
        lines.append(f"- FY{year} ratios: " + ", ".join(parts))
    health = a.get("health") or {}
    if health.get("score") is not None:
        lines.append(f"- Heuristic financial health score: {health['score']}/100"
                     + (f" (flags: {'; '.join(health['flags'])})" if health.get("flags") else ""))
    v = doc.validation or {}
    if v.get("score") is not None:
        fails = [c["message"] for c in v.get("checks", []) if c["status"] != "pass"][:6]
        lines.append(f"- Extraction validation score: {v['score']}/100"
                     + (f"; issues: {'; '.join(fails)}" if fails else "; all checks passed"))
    return "\n".join(lines)


def document_brief(doc: Document) -> str:
    return (f"### {company_label(doc)} — source file: {doc.file_name}\n"
            f"{financial_table_md(doc)}\n\nComputed analytics:\n{analytics_md(doc) or '_none_'}")


def market_brief(snapshot: dict[str, Any] | None, performance: dict | None = None,
                 signals: dict | None = None) -> str:
    if not snapshot:
        return ""
    keep = {k: v for k, v in snapshot.items() if v is not None}
    parts = [f"Market snapshot: {json.dumps(keep, default=str)}"]
    if performance:
        parts.append(f"Price performance: {json.dumps(performance)}")
    if signals:
        parts.append(f"Technical indicators: {json.dumps({k: v for k, v in signals.items() if v is not None})}")
    return "\n".join(parts)
