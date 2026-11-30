"""Validation Agent rules: accounting identities, sanity bounds and cross-source agreement."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

Status = Literal["pass", "warn", "fail"]


@dataclass
class Check:
    name: str
    status: Status
    message: str
    year: int | None = None
    metric: str | None = None


def _rel_diff(a: float, b: float) -> float:
    denom = max(abs(a), abs(b), 1e-9)
    return abs(a - b) / denom


def validate_financials(
    years: dict[int, dict[str, float | None]],
    conflicts: list[dict] | None = None,
    derived: dict[int, set[str]] | None = None,
) -> dict:
    checks: list[Check] = []
    derived = derived or {}

    for year, m in sorted(years.items()):
        g = m.get
        rev = g("revenue")
        if rev is not None:
            checks.append(Check("revenue_non_negative", "pass" if rev >= 0 else "fail",
                                f"Revenue {'is' if rev >= 0 else 'is NOT'} non-negative", year, "revenue"))
        if rev and g("gross_profit") is not None:
            ok = g("gross_profit") <= rev * 1.0001
            checks.append(Check("gross_profit_le_revenue", "pass" if ok else "fail",
                                "Gross profit does not exceed revenue" if ok else "Gross profit exceeds revenue",
                                year, "gross_profit"))
        if rev and g("net_income") is not None:
            margin = g("net_income") / rev
            ok = -2.0 <= margin <= 1.0
            checks.append(Check("net_margin_bounds", "pass" if ok else "warn",
                                f"Net margin {margin:.1%}" + ("" if ok else " is outside plausible bounds"),
                                year, "net_income"))
        assets, liabilities, equity = g("assets"), g("liabilities"), g("equity")
        if None not in (assets, liabilities, equity) and "liabilities" not in derived.get(year, set()):
            diff = _rel_diff(assets, liabilities + equity)
            status: Status = "pass" if diff <= 0.02 else ("warn" if diff <= 0.05 else "fail")
            checks.append(Check("balance_sheet_identity", status,
                                f"Assets vs liabilities + equity differ by {diff:.2%}", year, "assets"))
        eps, ni, shares = g("eps"), g("net_income"), g("shares_outstanding")
        if None not in (eps, ni, shares) and shares:
            implied = ni / shares
            diff = _rel_diff(eps, implied)
            status = "pass" if diff <= 0.1 else ("warn" if diff <= 0.25 else "fail")
            checks.append(Check("eps_consistency", status,
                                f"Reported EPS {eps:.2f} vs net income / diluted shares {implied:.2f}", year, "eps"))
        if g("ebitda") is not None and g("operating_income") is not None:
            ok = g("ebitda") >= g("operating_income") * 0.999
            checks.append(Check("ebitda_ge_operating_income", "pass" if ok else "warn",
                                "EBITDA >= operating income" if ok else "EBITDA below operating income", year, "ebitda"))
        ocf, capex, fcf = g("operating_cash_flow"), g("capex"), g("free_cash_flow")
        if None not in (ocf, capex, fcf) and "free_cash_flow" not in derived.get(year, set()):
            diff = _rel_diff(fcf, ocf - abs(capex))
            checks.append(Check("fcf_consistency", "pass" if diff <= 0.05 else "warn",
                                f"FCF vs OCF - capex differ by {diff:.1%}", year, "free_cash_flow"))
        if g("cash") is not None and g("cash") < 0:
            checks.append(Check("cash_non_negative", "fail", "Cash is negative", year, "cash"))

    # Unit-error detection: >20x jumps year-over-year are almost always scaling mistakes.
    ordered = sorted(years)
    for metric in ("revenue", "assets", "net_income"):
        for prev, cur in zip(ordered, ordered[1:], strict=False):
            a, b = years[prev].get(metric), years[cur].get(metric)
            if a and b and a > 0 and b > 0 and max(a / b, b / a) > 20:
                checks.append(Check("unit_consistency", "fail",
                                    f"{metric} changes {max(a / b, b / a):.0f}x between {prev} and {cur}: likely unit error",
                                    cur, metric))

    for c in conflicts or []:
        checks.append(Check("cross_source_agreement", "warn",
                            f"{c['metric']}: LLM {c['llm']:,.2f} vs table {c['table']:,.2f}", c["year"], c["metric"]))

    counts = {s: sum(1 for c in checks if c.status == s) for s in ("pass", "warn", "fail")}
    total = sum(counts.values())
    score = round(100 * (counts["pass"] + 0.5 * counts["warn"]) / total, 1) if total else None
    return {"score": score, "summary": counts, "checks": [asdict(c) for c in checks]}
