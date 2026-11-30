"""Generate synthetic annual reports (PDF, HTML, DOCX) with known ground truth.

Used by tests, the extraction evaluation harness, and for local demos:
    python -m samples.generate            # writes files into samples/out/
"""

from __future__ import annotations
import sys
import json
from pathlib import Path

OUT_DIR = Path(__file__).parent / "out"

ACME = {
    "company": "Acme Analytics Inc.",
    "ticker": "ACME",
    "currency": "USD",
    "scale": 1e6,
    "unit_label": "(In millions, except per share amounts)",
    "years": [2024, 2023, 2022],
    "income": [
        ("Total revenue", [12450, 10980, 9310]),
        ("Cost of revenue", [5230, 4720, 4100]),
        ("Gross profit", [7220, 6260, 5210]),
        ("Research and development", [2150, 1930, 1720]),
        ("Selling, general and administrative", [1960, 1690, 1440]),
        ("Operating income", [3110, 2640, 2050]),
        ("Interest expense", [(290), (310), (330)]),
        ("Income before income taxes", [2950, 2480, 1940]),
        ("Provision for income taxes", [570, 470, 380]),
        ("Net income", [2380, 2010, 1560]),
        ("Diluted", [4.76, 4.02, 3.12]),
        ("Weighted-average diluted shares outstanding", [500, 500, 500]),
    ],
    "balance": [
        ("Cash and cash equivalents", [3400, 2900, 2100]),
        ("Accounts receivable, net", [2100, 1850, 1600]),
        ("Total current assets", [7900, 6800, 5600]),
        ("Property and equipment, net", [9800, 8900, 8100]),
        ("Goodwill", [10900, 9400, 8600]),
        ("Total assets", [28600, 25100, 22300]),
        ("Short-term borrowings", [400, 500, 300]),
        ("Long-term debt", [6200, 6800, 7100]),
        ("Total liabilities", [14100, 13200, 12600]),
        ("Total stockholders' equity", [14500, 11900, 9700]),
        ("Total liabilities and stockholders' equity", [28600, 25100, 22300]),
    ],
    "cashflow": [
        ("Net income", [2380, 2010, 1560]),
        ("Depreciation and amortization", [610, 560, 520]),
        ("Net cash provided by operating activities", [3650, 3120, 2480]),
        ("Purchases of property and equipment", [-1050, -940, -820]),
        ("Net cash used in investing activities", [-1400, -1300, -1100]),
        ("Net cash used in financing activities", [-1750, -1020, -900]),
    ],
    "risks": [
        "Competition: We face intense competition from larger cloud analytics vendors, which could reduce our pricing power.",
        "Regulation: New data-privacy regulations in the European Union and several U.S. states may increase compliance costs.",
        "Litigation: We are a defendant in a patent infringement lawsuit filed in 2024; an adverse outcome could require licensing fees.",
        "Customer concentration: Our ten largest customers accounted for 31% of revenue in fiscal 2024.",
    ],
    "overview": (
        "Acme Analytics Inc. provides cloud-based business intelligence software to enterprises. "
        "Revenue grew 13.4% in fiscal 2024, driven by subscription growth of 18% in our Enterprise segment "
        "and expansion in Europe. We expect fiscal 2025 revenue growth in the low double digits."
    ),
}

GLOBEX = {
    "company": "Globex Corporation",
    "ticker": "GLBX",
    "currency": "USD",
    "scale": 1e3,
    "unit_label": "(In thousands, except per share data)",
    "years": [2024, 2023, 2022],
    "income": [
        ("Net sales", [8450000, 8900000, 9100000]),
        ("Cost of sales", [6100000, 6300000, 6350000]),
        ("Gross profit", [2350000, 2600000, 2750000]),
        ("Operating income", [520000, 780000, 910000]),
        ("Net income", [310000, 505000, 640000]),
        ("Diluted earnings per share", [1.24, 2.02, 2.56]),
        ("Diluted shares", [250000, 250000, 250000]),
    ],
    "balance": [
        ("Cash and cash equivalents", [610000, 720000, 890000]),
        ("Total assets", [12400000, 12100000, 11800000]),
        ("Total debt", [5200000, 4700000, 4300000]),
        ("Total liabilities", [8900000, 8450000, 8050000]),
        ("Total shareholders' equity", [3500000, 3650000, 3750000]),
    ],
    "cashflow": [
        ("Net cash provided by operating activities", [690000, 880000, 1010000]),
        ("Capital expenditures", [-480000, -450000, -430000]),
        ("Free cash flow", [210000, 430000, 580000]),
    ],
    "risks": [
        "Leverage: Our total debt increased to $5.2 billion and covenant headroom has narrowed.",
        "Demand: Weak consumer demand in our core markets reduced volumes by 6%.",
        "Regulatory: Proposed tariffs on imported components could raise our cost of sales.",
    ],
    "overview": "Globex Corporation manufactures consumer appliances. Net sales declined 5.1% in 2024.",
}


def truth(spec: dict) -> dict[int, dict[str, float]]:
    """Ground-truth canonical metrics, absolute units."""
    rows = {label.lower(): vals for label, vals in spec["income"] + spec["balance"] + spec["cashflow"]}
    s = spec["scale"]

    def get(*labels: str) -> list[float] | None:
        for lab in labels:
            if lab.lower() in rows:
                return rows[lab.lower()]
        return None

    out: dict[int, dict[str, float]] = {}
    for i, year in enumerate(spec["years"]):
        m: dict[str, float] = {}

        def put(metric: str, vals: list[float] | None, scale: float = s) -> None:
            if vals is not None:
                m[metric] = vals[i] * scale

        put("revenue", get("total revenue", "net sales"))
        put("gross_profit", get("gross profit"))
        put("operating_income", get("operating income"))
        put("net_income", get("net income"))
        put("eps", get("diluted", "diluted earnings per share"), 1.0)
        put("shares_outstanding", get("weighted-average diluted shares outstanding", "diluted shares"))
        put("cash", get("cash and cash equivalents"))
        put("assets", get("total assets"))
        put("liabilities", get("total liabilities"))
        put("equity", get("total stockholders' equity", "total shareholders' equity"))
        put("operating_cash_flow", get("net cash provided by operating activities"))
        capex = get("purchases of property and equipment", "capital expenditures")
        if capex:
            m["capex"] = abs(capex[i]) * s
        if get("total debt"):
            put("debt", get("total debt"))
        elif get("long-term debt"):
            m["debt"] = (get("long-term debt")[i] + get("short-term borrowings")[i]) * s
        da = get("depreciation and amortization")
        if da and "operating_income" in m:
            m["ebitda"] = m["operating_income"] + da[i] * s
        fcf = get("free cash flow")
        if fcf:
            put("free_cash_flow", fcf)
        elif "operating_cash_flow" in m and "capex" in m:
            m["free_cash_flow"] = m["operating_cash_flow"] - m["capex"]
        out[year] = m
    return out


def _fmt(v: float) -> str:
    if isinstance(v, float) and not v.is_integer():
        return f"{v:,.2f}"
    return f"({abs(v):,.0f})" if v < 0 else f"{v:,.0f}"


def _statement_lines(spec: dict, title: str, rows: list) -> list[str]:
    header = "Fiscal Year Ended December 31,  " + "  ".join(str(y) for y in spec["years"])
    lines = [spec["company"], title, spec["unit_label"], header]
    for label, vals in rows:
        prefix = "$ " if label.lower().startswith(("total revenue", "net sales", "cash and")) else ""
        lines.append(f"{label}  " + "  ".join(prefix + _fmt(v) for v in vals))
    return lines


def build_pdf(spec: dict, path: Path) -> Path:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=letter)
    width, height = letter

    def page(lines: list[str], numeric_cols: bool = False) -> None:
        y = height - 60
        for line in lines:
            if numeric_cols and "  " in line:
                label, *nums = line.split("  ")
                c.drawString(50, y, label)
                for j, n in enumerate(nums):
                    c.drawRightString(400 + j * 80, y, n)
            else:
                c.drawString(50, y, line[:110])
            y -= 18
        c.showPage()

    page([f"{spec['company']} (NASDAQ: {spec['ticker']})", "Annual Report on Form 10-K", "", "Business Overview",
          *[spec["overview"][i:i + 100] for i in range(0, len(spec["overview"]), 100)]])
    page(["Item 1A. Risk Factors", *[r[i:i + 100] for r in spec["risks"] for i in range(0, len(r), 100)]])
    page(_statement_lines(spec, "CONSOLIDATED STATEMENTS OF OPERATIONS", spec["income"]), numeric_cols=True)
    page(_statement_lines(spec, "CONSOLIDATED BALANCE SHEETS", spec["balance"]), numeric_cols=True)
    page(_statement_lines(spec, "CONSOLIDATED STATEMENTS OF CASH FLOWS", spec["cashflow"]), numeric_cols=True)
    c.save()
    return path


def build_html(spec: dict, path: Path) -> Path:
    def table(title: str, rows: list) -> str:
        head = "".join(f"<th>{y}</th>" for y in spec["years"])
        body = "".join(
            f"<tr><td>{label}</td>" + "".join(f"<td>{_fmt(v)}</td>" for v in vals) + "</tr>" for label, vals in rows
        )
        return (f"<h2>{title}</h2><p>{spec['unit_label']}</p>"
                f"<table><tr><th>Fiscal year</th>{head}</tr>{body}</table>")

    html = (
        f"<!DOCTYPE html><html><head><title>{spec['company']} Annual Report</title></head><body>"
        f"<h1>{spec['company']} (NYSE: {spec['ticker']}) Annual Report</h1><p>{spec['overview']}</p>"
        "<h2>Risk Factors</h2>" + "".join(f"<p>{r}</p>" for r in spec["risks"])
        + table("Consolidated Statements of Income", spec["income"])
        + table("Consolidated Balance Sheets", spec["balance"])
        + table("Consolidated Statements of Cash Flows", spec["cashflow"])
        + "</body></html>"
    )
    path.write_text(html, encoding="utf-8")
    return path


def build_docx(spec: dict, path: Path) -> Path:
    import docx

    d = docx.Document()
    d.add_heading(f"{spec['company']} ({spec['ticker']}) Annual Report", 0)
    d.add_paragraph(spec["overview"])
    for title, rows in (("Consolidated Statements of Income", spec["income"]),
                        ("Consolidated Balance Sheets", spec["balance"]),
                        ("Consolidated Statements of Cash Flows", spec["cashflow"])):
        d.add_heading(title, 1)
        d.add_paragraph(spec["unit_label"])
        t = d.add_table(rows=1, cols=len(spec["years"]) + 1)
        t.rows[0].cells[0].text = "Fiscal year"
        for j, y in enumerate(spec["years"]):
            t.rows[0].cells[j + 1].text = str(y)
        for label, vals in rows:
            cells = t.add_row().cells
            cells[0].text = label
            for j, v in enumerate(vals):
                cells[j + 1].text = _fmt(v)
    d.save(str(path))
    return path


def main() -> None:
    OUT_DIR.mkdir(exist_ok=True)
    build_pdf(ACME, OUT_DIR / "acme_10k.pdf")
    build_html(GLOBEX, OUT_DIR / "globex_annual_report.html")
    build_docx(ACME, OUT_DIR / "acme_annual_report.docx")
    (OUT_DIR / "ground_truth.json").write_text(json.dumps({
        "acme_10k.pdf": truth(ACME),
        "acme_annual_report.docx": truth(ACME),
        "globex_annual_report.html": truth(GLOBEX),
    }, indent=2))
    print(f"wrote samples to {OUT_DIR}", file=sys.stderr)


if __name__ == "__main__":
    main()
