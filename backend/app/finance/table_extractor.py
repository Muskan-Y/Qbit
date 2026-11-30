"""Deterministic financial extraction: table parsing + regex over statement text lines.

Works without an LLM and doubles as a cross-check for LLM extraction.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from typing import Literal

from app.finance.metrics import (
    HELPER_METRICS,
    METRICS,
    UNSCALED_METRICS,
    detect_scale,
    match_metric,
    parse_number,
)
from app.services.parsing import ParsedDocument

YEAR_RE = re.compile(r"(?<![\d,.])(?:FY\s?'?|F)?((?:19|20)\d{2})(?![\d,.])", re.IGNORECASE)
HEADER_HINT = re.compile(
    r"fiscal|\bfy\b|year|years ended|as of|as at|december|june|march|september|period", re.IGNORECASE
)
NUM = r"(?:\(?-?\$?\s?\d[\d,]*(?:\.\d+)?\)?|[—–])"
ROW_RE = re.compile(rf"^(?P<label>[A-Za-z][^\d$—–]*?)[\s.:$]+(?P<nums>{NUM}(?:[\s$]+{NUM})*)\s*$")

STATEMENT_KEYWORDS = (
    "consolidated statements of operations", "consolidated statements of income", "statement of income",
    "statements of income", "income statement", "statement of profit and loss", "profit and loss",
    "statement of operations", "balance sheet", "statement of financial position",
    "statements of cash flows", "statement of cash flows", "cash flow statement",
    "financial highlights", "selected financial data", "key figures",
)

Source = Literal["table", "regex"]


@dataclass
class Candidate:
    metric: str
    year: int
    value: float
    page: int
    source: Source
    priority: int
    page_score: float

    def rank(self) -> tuple:
        return (self.priority, -self.page_score, 0 if self.source == "table" else 1, self.page)


def page_statement_score(text: str) -> float:
    lower = text.lower()
    score = sum(2.0 for kw in STATEMENT_KEYWORDS if kw in lower)
    score += min(len(re.findall(r"\btotal\b", lower)), 10) * 0.3
    return score


def _header_years(text: str) -> list[int] | None:
    years = [int(y) for y in YEAR_RE.findall(text)]
    if not years:
        return None
    stripped = YEAR_RE.sub(" ", text)
    other_numbers = [n for n in re.findall(r"\d[\d,]*(?:\.\d+)?", stripped) if len(n.replace(",", "")) > 2]
    if other_numbers:
        return None
    distinct = list(dict.fromkeys(years))
    if len(distinct) != len(years):
        return None
    if len(distinct) >= 2:
        return distinct
    if HEADER_HINT.search(text) and len(text) < 80:
        return distinct
    return None


def _row_from_cells(cells: list[str]) -> tuple[str, list[float | None]] | None:
    cells = [c for c in cells if c not in {"", "$", "€", "£", "₹"}]
    if len(cells) < 2:
        return None
    label = cells[0]
    if not re.search(r"[A-Za-z]", label):
        return None
    numbers = [parse_number(c) for c in cells[1:]]
    if all(n is None for n in numbers):
        return None
    return label, numbers


def _row_from_line(line: str) -> tuple[str, list[float | None]] | None:
    m = ROW_RE.match(line.strip())
    if not m:
        return None
    tokens = re.findall(NUM, m.group("nums"))
    numbers = [parse_number(t.replace(" ", "")) for t in tokens]
    if all(n is None for n in numbers):
        return None
    return m.group("label"), numbers


def _assign(numbers: list[float | None], years: list[int]) -> dict[int, float]:
    if len(numbers) < len(years):
        if len(numbers) == 1 and len(years) >= 1:
            return {years[0]: numbers[0]} if numbers[0] is not None else {}
        return {}
    numbers = numbers[-len(years):]  # leading extras are usually note references
    return {y: n for y, n in zip(years, numbers, strict=True) if n is not None}


def _collect(
    rows: list[tuple[str, list[str] | None]],
    *,
    page: int,
    source: Source,
    scale: float,
    page_score: float,
) -> list[Candidate]:
    """rows: (raw_line, cells or None)."""
    out: list[Candidate] = []
    years: list[int] | None = None
    for raw, cells in rows:
        header = _header_years(" ".join(cells) if cells else raw)
        if header:
            years = header
            continue
        if not years:
            continue
        parsed = _row_from_cells(cells) if cells else _row_from_line(raw)
        if not parsed:
            continue
        label, numbers = parsed
        matched = match_metric(label)
        if not matched:
            continue
        metric, priority = matched
        for year, value in _assign(numbers, years).items():
            factor = 1.0 if metric in UNSCALED_METRICS else scale
            out.append(Candidate(metric, year, value * factor, page, source, priority, page_score))
    return out


def extract_candidates(doc: ParsedDocument) -> list[Candidate]:
    page_scales = {p.number: detect_scale(p.text) for p in doc.pages}
    statement_scales = [
        page_scales[p.number] for p in doc.pages if page_scales[p.number] != 1.0 and page_statement_score(p.text) > 0
    ]
    default_scale = Counter(statement_scales).most_common(1)[0][0] if statement_scales else 1.0

    candidates: list[Candidate] = []
    for page in doc.pages:
        scale = page_scales[page.number] if page_scales[page.number] != 1.0 else default_scale
        score = page_statement_score(page.text)
        for table in page.tables:
            candidates += _collect(
                [(" ".join(r), r) for r in table.rows], page=page.number, source="table", scale=scale, page_score=score
            )
        candidates += _collect(
            [(line, None) for line in page.text.splitlines() if line.strip()],
            page=page.number, source="regex", scale=scale, page_score=score,
        )
    return candidates


@dataclass
class MetricValue:
    value: float
    source: str
    page: int | None
    confidence: float


def select_best(candidates: list[Candidate]) -> dict[int, dict[str, MetricValue]]:
    best: dict[tuple[int, str], Candidate] = {}
    agreement: Counter[tuple[int, str, float]] = Counter()
    for c in candidates:
        key = (c.year, c.metric)
        agreement[(c.year, c.metric, round(c.value, 2))] += 1
        if key not in best or c.rank() < best[key].rank():
            best[key] = c
    result: dict[int, dict[str, MetricValue]] = {}
    for (year, metric), c in best.items():
        votes = agreement[(year, metric, round(c.value, 2))]
        confidence = min(0.6 + 0.1 * votes + (0.1 if c.page_score > 0 else 0) - 0.1 * c.priority, 0.95)
        result.setdefault(year, {})[metric] = MetricValue(c.value, c.source, c.page, round(confidence, 2))
    return result


def derive_metrics(values: dict[str, MetricValue]) -> dict[str, MetricValue]:
    """Fill canonical metrics from helper line items. Mutates and returns `values`."""

    def v(name: str) -> float | None:
        mv = values.get(name)
        return mv.value if mv else None

    def put(name: str, value: float, *inputs: str) -> None:
        conf = min((values[i].confidence for i in inputs if i in values), default=0.7) * 0.95
        values[name] = MetricValue(value, "derived", None, round(conf, 2))

    if "capex" in values:
        values["capex"].value = abs(values["capex"].value)
    if v("debt") is None and (v("long_term_debt") is not None or v("short_term_debt") is not None):
        put("debt", (v("long_term_debt") or 0.0) + (v("short_term_debt") or 0.0), "long_term_debt", "short_term_debt")
    if v("gross_profit") is None and v("revenue") is not None and v("cost_of_revenue") is not None:
        put("gross_profit", v("revenue") - abs(v("cost_of_revenue")), "revenue", "cost_of_revenue")
    if v("ebitda") is None and v("operating_income") is not None and v("depreciation_amortization") is not None:
        put("ebitda", v("operating_income") + abs(v("depreciation_amortization")), "operating_income", "depreciation_amortization")
    if v("free_cash_flow") is None and v("operating_cash_flow") is not None and v("capex") is not None:
        put("free_cash_flow", v("operating_cash_flow") - v("capex"), "operating_cash_flow", "capex")
    if v("liabilities") is None and v("equity") is not None:
        total = v("liabilities_and_equity") or v("assets")
        if total is not None:
            put("liabilities", total - v("equity"), "assets", "equity")
    for helper in HELPER_METRICS:
        values.pop(helper, None)
    return values


def extract_financials(doc: ParsedDocument) -> dict[int, dict[str, MetricValue]]:
    by_year = select_best(extract_candidates(doc))
    max_year = date.today().year
    out: dict[int, dict[str, MetricValue]] = {}
    for year, values in by_year.items():
        if year > max_year:  # e.g. debt-maturity schedules
            continue
        derived = derive_metrics(values)
        canonical = {k: mv for k, mv in derived.items() if k in METRICS}
        # a lone match for a year is usually noise from narrative text
        if len(canonical) >= 2 or "revenue" in canonical:
            out[year] = canonical
    return dict(sorted(out.items()))
