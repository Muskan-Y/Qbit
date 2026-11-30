"""DCF Valuation engine: revenue projection -> FCF -> WACC -> discounting -> terminal value -> per-share value."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from app.finance.trends import cagr


@dataclass
class DCFAssumptions:
    base_revenue: float
    revenue_growth: list[float]          # per projection year, decimal (0.08 = 8%)
    fcf_margin: float                    # decimal
    terminal_growth: float = 0.025
    risk_free_rate: float = 0.043
    beta: float = 1.0
    equity_risk_premium: float = 0.055
    pre_tax_cost_of_debt: float = 0.05
    tax_rate: float = 0.21
    market_cap: float | None = None      # equity weight; falls back to book equity
    total_debt: float = 0.0
    cash: float = 0.0
    shares_outstanding: float = 1.0
    current_price: float | None = None
    book_equity: float | None = None
    notes: list[str] = field(default_factory=list)


def wacc(a: DCFAssumptions) -> dict:
    cost_of_equity = a.risk_free_rate + a.beta * a.equity_risk_premium
    after_tax_debt = a.pre_tax_cost_of_debt * (1 - a.tax_rate)
    equity_value = a.market_cap if a.market_cap else (a.book_equity or 0.0)
    total = equity_value + a.total_debt
    if total <= 0:
        we, wd = 1.0, 0.0
    else:
        we, wd = equity_value / total, a.total_debt / total
    return {
        "cost_of_equity": cost_of_equity,
        "after_tax_cost_of_debt": after_tax_debt,
        "equity_weight": we,
        "debt_weight": wd,
        "wacc": we * cost_of_equity + wd * after_tax_debt,
    }


def run_dcf(a: DCFAssumptions, discount_rate: float | None = None, terminal_growth: float | None = None) -> dict:
    w = wacc(a)
    r = discount_rate if discount_rate is not None else w["wacc"]
    g = terminal_growth if terminal_growth is not None else a.terminal_growth
    if r <= g:
        raise ValueError(f"Discount rate ({r:.2%}) must exceed terminal growth ({g:.2%}).")

    projections = []
    revenue = a.base_revenue
    pv_sum = 0.0
    fcf = 0.0
    for year_idx, growth in enumerate(a.revenue_growth, start=1):
        revenue *= 1 + growth
        fcf = revenue * a.fcf_margin
        discount = (1 + r) ** year_idx
        pv = fcf / discount
        pv_sum += pv
        projections.append({"year": year_idx, "revenue": revenue, "growth": growth, "fcf": fcf,
                            "discount_factor": 1 / discount, "pv_fcf": pv})
    n = len(a.revenue_growth)
    terminal_value = fcf * (1 + g) / (r - g)
    pv_terminal = terminal_value / (1 + r) ** n
    enterprise_value = pv_sum + pv_terminal
    equity_value = enterprise_value - a.total_debt + a.cash
    per_share = equity_value / a.shares_outstanding if a.shares_outstanding else None
    upside = (per_share / a.current_price - 1) * 100 if per_share is not None and a.current_price else None
    return {
        "wacc": w | {"used_discount_rate": r},
        "projections": projections,
        "pv_fcf_sum": pv_sum,
        "terminal_value": terminal_value,
        "pv_terminal_value": pv_terminal,
        "terminal_value_share": pv_terminal / enterprise_value if enterprise_value else None,
        "enterprise_value": enterprise_value,
        "equity_value": equity_value,
        "intrinsic_value": round(per_share, 2) if per_share is not None else None,
        "current_price": a.current_price,
        "upside": round(upside, 1) if upside is not None else None,
    }


def sensitivity(a: DCFAssumptions, base_rate: float, rate_step: float = 0.01, growth_step: float = 0.005) -> dict:
    rates = [round(base_rate + i * rate_step, 4) for i in (-2, -1, 0, 1, 2)]
    growths = [round(a.terminal_growth + i * growth_step, 4) for i in (-2, -1, 0, 1, 2)]
    grid = []
    for r in rates:
        row = []
        for g in growths:
            try:
                row.append(run_dcf(a, discount_rate=r, terminal_growth=g)["intrinsic_value"])
            except ValueError:
                row.append(None)
        grid.append(row)
    return {"discount_rates": rates, "terminal_growth_rates": growths, "intrinsic_values": grid}


def build_assumptions(
    years: dict[int, dict[str, float | None]],
    market: dict | None = None,
    overrides: dict | None = None,
    risk_free_rate: float = 0.043,
    equity_risk_premium: float = 0.055,
    projection_years: int = 5,
) -> DCFAssumptions:
    """Derive defensible default assumptions from extracted history + market snapshot."""
    if not years:
        raise ValueError("No extracted financials available for DCF.")
    market = market or {}
    overrides = {k: v for k, v in (overrides or {}).items() if v is not None}
    ordered = sorted(years)
    latest = years[ordered[-1]]
    notes: list[str] = []

    base_revenue = latest.get("revenue")
    if not base_revenue:
        raise ValueError("Latest revenue is required for a DCF.")

    revs = [(y, years[y].get("revenue")) for y in ordered if years[y].get("revenue")]
    hist_growth = cagr(revs[0][1], revs[-1][1], revs[-1][0] - revs[0][0]) if len(revs) > 1 else None
    start_growth = (hist_growth / 100) if hist_growth is not None else 0.05
    start_growth = max(min(start_growth, 0.30), -0.10)
    terminal_growth = float(overrides.get("terminal_growth", 0.025))
    if "revenue_growth" in overrides:
        g = overrides["revenue_growth"]
        growth_path = list(g) if isinstance(g, list) else [float(g)] * projection_years
    else:
        # linear fade from historical CAGR to terminal growth
        growth_path = [
            start_growth + (terminal_growth - start_growth) * i / projection_years for i in range(projection_years)
        ]
        notes.append(f"Revenue growth fades linearly from {start_growth:.1%} (historical CAGR) to {terminal_growth:.1%}.")

    margins = [
        years[y]["free_cash_flow"] / years[y]["revenue"]
        for y in ordered
        if years[y].get("free_cash_flow") is not None and years[y].get("revenue")
    ]
    if "fcf_margin" in overrides:
        fcf_margin = float(overrides["fcf_margin"])
    elif margins:
        fcf_margin = sum(margins[-3:]) / len(margins[-3:])
        notes.append(f"FCF margin = average of last {len(margins[-3:])} years ({fcf_margin:.1%}).")
    elif latest.get("net_income") is not None:
        fcf_margin = latest["net_income"] / base_revenue
        notes.append("No FCF history; using net margin as an FCF-margin proxy.")
    else:
        fcf_margin = 0.10
        notes.append("No FCF or net income history; assumed 10% FCF margin.")

    shares = overrides.get("shares_outstanding") or market.get("shares_outstanding") or latest.get("shares_outstanding")
    if not shares:
        eps, ni = latest.get("eps"), latest.get("net_income")
        shares = ni / eps if eps and ni else None
        if shares:
            notes.append("Shares outstanding implied from net income / EPS.")
    if not shares:
        raise ValueError("Shares outstanding unavailable; pass it as an override.")

    debt = latest.get("debt") or 0.0
    interest_rate = overrides.get("pre_tax_cost_of_debt", 0.05)
    return DCFAssumptions(
        base_revenue=base_revenue,
        revenue_growth=growth_path,
        fcf_margin=fcf_margin,
        terminal_growth=terminal_growth,
        risk_free_rate=float(overrides.get("risk_free_rate", risk_free_rate)),
        beta=float(overrides.get("beta", market.get("beta") or 1.0)),
        equity_risk_premium=float(overrides.get("equity_risk_premium", equity_risk_premium)),
        pre_tax_cost_of_debt=float(interest_rate),
        tax_rate=float(overrides.get("tax_rate", 0.21)),
        market_cap=overrides.get("market_cap") or market.get("market_cap"),
        total_debt=float(overrides.get("total_debt", debt)),
        cash=float(overrides.get("cash", latest.get("cash") or 0.0)),
        shares_outstanding=float(shares),
        current_price=overrides.get("current_price") or market.get("price"),
        book_equity=latest.get("equity"),
        notes=notes,
    )


def full_valuation(a: DCFAssumptions) -> dict:
    base = run_dcf(a)
    return base | {
        "assumptions": asdict(a),
        "sensitivity": sensitivity(a, base["wacc"]["used_discount_rate"]),
    }
