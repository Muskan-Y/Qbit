"""Trend Analysis Agent: growth, CAGR, margins, ratios and a simple financial-health score."""

from __future__ import annotations

import statistics

GROWTH_METRICS = ("revenue", "gross_profit", "operating_income", "ebitda", "net_income", "eps", "free_cash_flow")
MARGINS = {
    "gross_margin": "gross_profit",
    "operating_margin": "operating_income",
    "ebitda_margin": "ebitda",
    "net_margin": "net_income",
    "fcf_margin": "free_cash_flow",
}


def pct(a: float | None, b: float | None) -> float | None:
    """Percent change from b to a."""
    if a is None or b is None or b == 0:
        return None
    return round((a - b) / abs(b) * 100, 2)


def cagr(first: float | None, last: float | None, periods: int) -> float | None:
    if first is None or last is None or periods <= 0 or first <= 0 or last <= 0:
        return None
    return round(((last / first) ** (1 / periods) - 1) * 100, 2)


def classify(changes: list[float]) -> str:
    if not changes:
        return "insufficient_data"
    mean = statistics.fmean(changes)
    if len(changes) >= 3 and statistics.pstdev(changes) > 25 and any(c > 0 for c in changes) and any(c < 0 for c in changes):
        return "volatile"
    if mean > 2:
        return "positive"
    if mean < -2:
        return "negative"
    return "flat"


def _margin_trend(values: list[float]) -> str:
    if len(values) < 2:
        return "insufficient_data"
    delta = values[-1] - values[0]
    if delta > 1:
        return "expanding"
    if delta < -1:
        return "contracting"
    return "stable"


def analyze(years: dict[int, dict[str, float | None]]) -> dict:
    ordered = sorted(years)
    growth: dict[str, dict] = {}
    for metric in GROWTH_METRICS:
        series = [(y, years[y].get(metric)) for y in ordered if years[y].get(metric) is not None]
        if not series:
            continue
        yoy: dict[int, float] = {}
        for (py, pv), (cy, cv) in zip(series, series[1:], strict=False):
            change = pct(cv, pv)
            if change is not None:
                yoy[cy] = change
        growth[metric] = {
            "values": {y: v for y, v in series},
            "yoy": yoy,
            "cagr": cagr(series[0][1], series[-1][1], series[-1][0] - series[0][0]) if len(series) > 1 else None,
            "trend": classify(list(yoy.values())),
        }

    margins: dict[int, dict[str, float]] = {}
    ratios: dict[int, dict[str, float]] = {}
    for y in ordered:
        m = years[y]
        rev = m.get("revenue")
        row = {}
        if rev:
            for name, metric in MARGINS.items():
                if m.get(metric) is not None:
                    row[name] = round(m[metric] / rev * 100, 2)
        if row:
            margins[y] = row
        r: dict[str, float] = {}
        eq, assets, debt, cash, ni, liab = (m.get(k) for k in ("equity", "assets", "debt", "cash", "net_income", "liabilities"))
        if debt is not None and eq:
            r["debt_to_equity"] = round(debt / eq, 3)
        if debt is not None and cash is not None:
            r["net_debt"] = debt - cash
        if ni is not None and eq:
            r["roe"] = round(ni / eq * 100, 2)
        if ni is not None and assets:
            r["roa"] = round(ni / assets * 100, 2)
        if liab is not None and assets:
            r["liabilities_to_assets"] = round(liab / assets, 3)
        if debt is not None and m.get("ebitda"):
            r["debt_to_ebitda"] = round(debt / m["ebitda"], 2)
        if r:
            ratios[y] = r

    margin_trends = {
        name: _margin_trend([margins[y][name] for y in ordered if y in margins and name in margins[y]])
        for name in MARGINS
        if any(name in margins.get(y, {}) for y in ordered)
    }

    rev_growth = growth.get("revenue", {})
    headline = {
        "growth_rate": rev_growth.get("cagr")
        if rev_growth.get("cagr") is not None
        else (list(rev_growth.get("yoy", {}).values()) or [None])[-1],
        "trend": rev_growth.get("trend", "insufficient_data"),
        "latest_year": ordered[-1] if ordered else None,
    }
    return {
        "years": ordered,
        "growth": growth,
        "margins": margins,
        "ratios": ratios,
        "margin_trends": margin_trends,
        "headline": headline,
        "health": health_score(years, growth, ratios),
    }


def health_score(years: dict[int, dict], growth: dict, ratios: dict) -> dict:
    """0-100 heuristic: profitability, growth, leverage, cash generation."""
    if not years:
        return {"score": None, "flags": []}
    latest_year = max(years)
    latest = years[latest_year]
    r = ratios.get(latest_year, {})
    score, flags = 50.0, []
    rev, ni, fcf = latest.get("revenue"), latest.get("net_income"), latest.get("free_cash_flow")
    if rev and ni is not None:
        margin = ni / rev
        score += 15 if margin > 0.15 else 8 if margin > 0.05 else 0 if margin > 0 else -15
        if margin <= 0:
            flags.append("Net loss in latest year")
    trend = growth.get("revenue", {}).get("trend")
    score += {"positive": 10, "flat": 0, "negative": -10, "volatile": -5}.get(trend, 0)
    if trend == "negative":
        flags.append("Revenue declining")
    de = r.get("debt_to_equity")
    if de is not None:
        score += 10 if de < 0.5 else 3 if de < 1.5 else -10
        if de >= 1.5:
            flags.append(f"High leverage (D/E {de:.2f})")
    if fcf is not None:
        score += 10 if fcf > 0 else -10
        if fcf <= 0:
            flags.append("Negative free cash flow")
    dte = r.get("debt_to_ebitda")
    if dte is not None and dte > 4:
        score -= 5
        flags.append(f"Debt/EBITDA {dte:.1f}x")
    return {"score": max(0.0, min(100.0, round(score, 1))), "flags": flags}
