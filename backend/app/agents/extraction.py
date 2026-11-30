"""Financial Extraction Agent: LLM extraction + deterministic table/regex extraction, reconciled."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from app.agents.prompts import EXTRACTION_SYSTEM
from app.config import get_settings
from app.finance.metrics import METRICS
from app.finance.table_extractor import MetricValue, extract_financials, page_statement_score
from app.services.llm import LLMError, LLMUnavailable, get_llm
from app.services.parsing import ParsedDocument

logger = logging.getLogger(__name__)

METRIC_KEYWORDS = re.compile(
    r"revenue|net sales|net income|earnings per share|diluted|total assets|total liabilities|"
    r"cash flows?|operating activities|ebitda|gross profit|borrowings|long-term debt|equity",
    re.IGNORECASE,
)


class YearFinancials(BaseModel):
    fiscal_year: int = Field(description="Fiscal year the figures belong to (e.g. 2024)")
    revenue: float | None
    gross_profit: float | None
    operating_income: float | None
    ebitda: float | None
    net_income: float | None
    eps: float | None = Field(description="Diluted EPS, per share, not scaled")
    shares_outstanding: float | None
    cash: float | None
    debt: float | None
    assets: float | None
    liabilities: float | None
    equity: float | None
    operating_cash_flow: float | None
    capex: float | None
    free_cash_flow: float | None
    source_pages: list[int]


class LLMExtraction(BaseModel):
    company_name: str | None
    ticker: str | None
    currency: str | None = Field(description="ISO currency code, e.g. USD, EUR, INR")
    fiscal_year_end: str | None = Field(description="e.g. 'June 30' or 'December 31'")
    years: list[YearFinancials]


@dataclass
class ExtractionOutput:
    years: dict[int, dict[str, MetricValue]]
    company_name: str | None = None
    ticker: str | None = None
    currency: str | None = None
    conflicts: list[dict] = field(default_factory=list)
    methods: list[str] = field(default_factory=list)

    def values(self) -> dict[int, dict[str, float | None]]:
        return {y: {m: mv.value for m, mv in metrics.items()} for y, metrics in self.years.items()}

    def derived(self) -> dict[int, set[str]]:
        return {y: {m for m, mv in metrics.items() if mv.source == "derived"} for y, metrics in self.years.items()}


def select_pages(doc: ParsedDocument, max_chars: int) -> str:
    """Pick the statement-heavy pages (plus page 1 for company identity) within a char budget."""
    scored = []
    for page in doc.pages:
        score = page_statement_score(page.text) + 0.2 * len(METRIC_KEYWORDS.findall(page.text))
        if page.number == 1:
            score += 100  # cover page: company name / ticker
        scored.append((score, page))
    scored.sort(key=lambda t: t[0], reverse=True)
    chosen, used = [], 0
    for score, page in scored:
        if score <= 0 and chosen:
            break
        block = f"--- Page {page.number} ---\n{page.text.strip()}\n"
        if used + len(block) > max_chars and chosen:
            continue
        chosen.append((page.number, block))
        used += len(block)
    return "\n".join(block for _, block in sorted(chosen))


def llm_extract(doc: ParsedDocument) -> LLMExtraction:
    settings = get_settings()
    pages = select_pages(doc, settings.extraction_max_chars)
    return get_llm().structured(
        system=EXTRACTION_SYSTEM,
        content=f"Extract the financial statements data from these document pages.\n\n{pages}",
        output_model=LLMExtraction,
        effort=settings.extraction_effort,
    )


def _close(a: float, b: float, tol: float = 0.01) -> bool:
    return abs(a - b) <= tol * max(abs(a), abs(b), 1e-9)


def reconcile(llm: LLMExtraction | None, table: dict[int, dict[str, MetricValue]]) -> ExtractionOutput:
    out = ExtractionOutput(years={})
    if llm:
        out.company_name, out.ticker, out.currency = llm.company_name, llm.ticker, llm.currency
        out.methods.append("llm")
    if table:
        out.methods.append("table")

    llm_years: dict[int, YearFinancials] = {y.fiscal_year: y for y in (llm.years if llm else [])}
    for year in sorted(set(llm_years) | set(table)):
        merged: dict[str, MetricValue] = {}
        ly = llm_years.get(year)
        ty = table.get(year, {})
        page = ly.source_pages[0] if ly and ly.source_pages else None
        for metric in METRICS:
            lv = getattr(ly, metric) if ly else None
            tv = ty.get(metric)
            if metric == "capex" and lv is not None:
                lv = abs(lv)
            if lv is not None and tv is not None:
                if _close(lv, tv.value):
                    merged[metric] = MetricValue(tv.value, f"llm+{tv.source}", tv.page or page, 0.98)
                else:
                    # LLM handles unit headers and restatements better; keep it, flag the disagreement.
                    merged[metric] = MetricValue(lv, "llm", page, 0.6)
                    out.conflicts.append({"year": year, "metric": metric, "llm": lv, "table": tv.value})
            elif lv is not None:
                merged[metric] = MetricValue(lv, "llm", page, 0.85)
            elif tv is not None:
                merged[metric] = tv
        if merged:
            out.years[year] = merged
    return out


def run_extraction(doc: ParsedDocument) -> ExtractionOutput:
    table = extract_financials(doc)
    llm_result: LLMExtraction | None = None
    try:
        llm_result = llm_extract(doc)
    except LLMUnavailable:
        logger.info("LLM disabled; using deterministic extraction only")
    except LLMError as exc:
        logger.warning("LLM extraction failed (%s); using deterministic extraction only", exc)
    except Exception:
        logger.exception("LLM extraction raised; using deterministic extraction only")
    return reconcile(llm_result, table)
