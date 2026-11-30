"""Canonical financial metric definitions, label synonyms and number parsing."""

from __future__ import annotations

import re
from dataclasses import dataclass

METRICS: tuple[str, ...] = (
    "revenue",
    "gross_profit",
    "operating_income",
    "ebitda",
    "net_income",
    "eps",
    "shares_outstanding",
    "cash",
    "debt",
    "assets",
    "liabilities",
    "equity",
    "operating_cash_flow",
    "capex",
    "free_cash_flow",
)

# Intermediate line items used only to derive canonical metrics.
HELPER_METRICS: tuple[str, ...] = (
    "long_term_debt",
    "short_term_debt",
    "cost_of_revenue",
    "depreciation_amortization",
    "liabilities_and_equity",
)

# Metrics that are per-share or counts and must NOT be scaled by "in millions" headers.
UNSCALED_METRICS = {"eps"}

METRIC_LABELS: dict[str, str] = {
    "revenue": "Revenue",
    "gross_profit": "Gross Profit",
    "operating_income": "Operating Income",
    "ebitda": "EBITDA",
    "net_income": "Net Income",
    "eps": "EPS (Diluted)",
    "shares_outstanding": "Shares Outstanding (Diluted)",
    "cash": "Cash & Equivalents",
    "debt": "Total Debt",
    "assets": "Total Assets",
    "liabilities": "Total Liabilities",
    "equity": "Shareholders' Equity",
    "operating_cash_flow": "Operating Cash Flow",
    "capex": "Capital Expenditures",
    "free_cash_flow": "Free Cash Flow",
}


@dataclass(frozen=True)
class LabelPattern:
    metric: str
    pattern: re.Pattern[str]
    priority: int  # lower = better match


def _p(metric: str, regex: str, priority: int = 0) -> LabelPattern:
    return LabelPattern(metric, re.compile(regex, re.IGNORECASE), priority)


# Ordered label patterns; matched against the *label* portion of a statement row.
LABEL_PATTERNS: list[LabelPattern] = [
    _p("revenue", r"^(total\s+)?(net\s+)?(revenues?|sales|net\s+sales|turnover)(\s*,?\s*net)?$", 0),
    _p("revenue", r"^total\s+(net\s+)?(revenues?|sales)(\s+and\s+other\s+income)?$", 0),
    _p("revenue", r"^revenue\s+from\s+operations$", 1),
    _p("revenue", r"^(operating\s+)?revenues?(\s*\(note\s*\d+\))?$", 1),
    _p("gross_profit", r"^gross\s+(profit|margin)$", 0),
    _p("operating_income", r"^(total\s+)?operating\s+(income|profit)(\s*\(loss\))?$", 0),
    _p("operating_income", r"^income\s+from\s+operations$", 0),
    _p("operating_income", r"^(ebit|operating\s+earnings)$", 1),
    _p("ebitda", r"^(adjusted\s+)?ebitda$", 0),
    _p("net_income", r"^net\s+(income|earnings|profit)(\s*\(loss\))?$", 0),
    _p("net_income", r"^net\s+(income|earnings|profit)\s+attributable\s+to\s+.*(shareholders|stockholders|owners|parent).*$", 0),
    _p("net_income", r"^profit\s+for\s+the\s+(year|period)$", 1),
    _p("eps", r"^diluted(\s+(eps|earnings\s+per\s+share|net\s+income\s+per\s+share))?$", 0),
    _p("eps", r"^(diluted\s+)?(earnings|net\s+income)\s+per\s+(common\s+)?share(\s*[-–:]\s*diluted|\s*\(diluted\)|,?\s+diluted)?$", 1),
    _p("eps", r"^(diluted\s+)?eps$", 1),
    _p("shares_outstanding", r"^(weighted[-\s]average\s+)?(diluted\s+)?(common\s+)?shares(\s+outstanding)?(\s*[-–:]\s*diluted|,?\s+diluted)?$", 1),
    _p("cash", r"^cash\s+and\s+cash\s+equivalents(\s*,?\s*(at\s+)?end\s+of\s+(year|period))?$", 0),
    _p("cash", r"^cash(\s+and\s+equivalents)?$", 1),
    _p("debt", r"^total\s+(debt|borrowings)$", 0),
    _p("long_term_debt", r"^(long[-\s]term\s+(debt|borrowings)|borrowings)(\s*,?\s*(net|non[-\s]current|excluding\s+current\s+portion))?$", 0),
    _p("short_term_debt", r"^(short[-\s]term\s+(debt|borrowings)|current\s+portion\s+of\s+long[-\s]term\s+(debt|borrowings)|commercial\s+paper)$", 0),
    _p("cost_of_revenue", r"^(total\s+)?cost\s+of\s+(revenues?|sales|goods\s+sold)$", 0),
    _p("depreciation_amortization", r"^depreciation(,)?\s+(and|&)\s+amortization(\s+expense)?$", 0),
    _p("liabilities_and_equity", r"^total\s+liabilities\s+and\s+(shareholders['’]?\s+|stockholders['’]?\s+)?equity$", 0),
    _p("assets", r"^total\s+assets$", 0),
    _p("liabilities", r"^total\s+liabilities$", 0),
    _p("equity", r"^total\s+(shareholders['’]?|stockholders['’]?)\s+equity$", 0),
    _p("equity", r"^total\s+equity$", 1),
    _p("operating_cash_flow", r"^net\s+cash\s+(provided\s+by|from|generated\s+(from|by))\s+operating\s+activities$", 0),
    _p("operating_cash_flow", r"^cash\s+(flows?\s+)?(from|generated\s+from)\s+operations$", 1),
    _p("capex", r"^(additions\s+to|purchases?\s+of|payments\s+for)\s+(property|plant|property,\s+plant)(,)?\s+(and\s+)?(plant\s+)?(and\s+)?equipment.*$", 0),
    _p("capex", r"^capital\s+expenditures?$", 0),
    _p("free_cash_flow", r"^free\s+cash\s+flows?$", 0),
]

SCALE_PATTERNS: list[tuple[re.Pattern[str], float]] = [
    (re.compile(r"in\s+billions|\(\s*\$?\s*bn\s*\)|\$\s*bn\b", re.IGNORECASE), 1e9),
    (re.compile(r"in\s+millions|\(\s*\$?\s*m(n|m)?\s*\)|\$\s*m\b|\bin\s+crores?\b", re.IGNORECASE), 1e6),
    (re.compile(r"in\s+thousands|\(\s*\$?\s*(000|'000)s?\s*\)|\$\s*000", re.IGNORECASE), 1e3),
]
_CRORE = re.compile(r"\bin\s+crores?\b", re.IGNORECASE)
_LAKH = re.compile(r"\bin\s+lakhs?\b", re.IGNORECASE)

NUMBER_TOKEN = re.compile(r"\(?-?\$?\s?\d[\d,]*(?:\.\d+)?\)?%?|—|–|-(?=\s|$)")


def detect_scale(text: str) -> float:
    if _CRORE.search(text):
        return 1e7
    if _LAKH.search(text):
        return 1e5
    for pattern, factor in SCALE_PATTERNS:
        if pattern.search(text):
            return factor
    return 1.0


def parse_number(token: str) -> float | None:
    """Parse '1,234.5', '(1,234)', '$12', '—' etc. Returns None for dashes/blank/percentages."""
    t = token.strip()
    if not t or t in {"—", "–", "-", "n/a", "N/A", "nm", "NM"} or t.endswith("%"):
        return None
    negative = t.startswith("(") and t.endswith(")") or t.startswith("-")
    t = t.strip("()").replace("$", "").replace(",", "").replace("-", "").strip()
    if not t:
        return None
    try:
        value = float(t)
    except ValueError:
        return None
    return -value if negative else value


def normalize_label(label: str) -> str:
    label = re.sub(r"\s+", " ", label).strip(" :.$\t")
    label = re.sub(r"\(note\s*\d+[a-z]?\)|\bnote\s*\d+[a-z]?\b", "", label, flags=re.IGNORECASE)
    label = re.sub(r"[‘’]", "'", label)
    return label.strip(" :.$")


def match_metric(label: str) -> tuple[str, int] | None:
    norm = normalize_label(label)
    if not norm or len(norm) > 120:
        return None
    best: tuple[str, int] | None = None
    for lp in LABEL_PATTERNS:
        if lp.pattern.match(norm) and (best is None or lp.priority < best[1]):
            best = (lp.metric, lp.priority)
    return best
