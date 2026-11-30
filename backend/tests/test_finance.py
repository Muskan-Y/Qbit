import math

import numpy as np
import pandas as pd
import pytest

from app.finance.dcf import DCFAssumptions, build_assumptions, run_dcf, sensitivity
from app.finance.indicators import bollinger, compute_all, ema, macd, rsi, signals, sma
from app.finance.metrics import detect_scale, match_metric, parse_number
from app.finance.trends import analyze, cagr, classify
from app.finance.validation import validate_financials


@pytest.mark.parametrize("token,expected", [
    ("1,234", 1234.0), ("(1,234)", -1234.0), ("$ 12.5", 12.5), ("-7", -7.0), ("—", None), ("12%", None), ("", None),
])
def test_parse_number(token, expected):
    assert parse_number(token) == expected


@pytest.mark.parametrize("text,scale", [
    ("(In millions, except per share amounts)", 1e6),
    ("(in thousands)", 1e3),
    ("USD in billions", 1e9),
    ("₹ in crores", 1e7),
    ("no units here", 1.0),
])
def test_detect_scale(text, scale):
    assert detect_scale(text) == scale


@pytest.mark.parametrize("label,metric", [
    ("Total revenue", "revenue"), ("Net sales", "revenue"), ("Revenue from operations", "revenue"),
    ("Net income attributable to Acme shareholders", "net_income"), ("Diluted", "eps"),
    ("Diluted earnings per share", "eps"), ("Total stockholders’ equity", "equity"),
    ("Net cash provided by operating activities", "operating_cash_flow"),
    ("Purchases of property and equipment", "capex"), ("Total assets", "assets"),
])
def test_match_metric(label, metric):
    assert match_metric(label)[0] == metric


def test_match_metric_rejects_unrelated():
    assert match_metric("Revenue recognition policy discussion") is None
    assert match_metric("Total current assets") is None


def test_cagr_and_classify():
    assert cagr(100, 121, 2) == pytest.approx(10.0)
    assert cagr(-5, 10, 2) is None
    assert classify([10, 12, 8]) == "positive"
    assert classify([-5, -8]) == "negative"
    assert classify([1, -1]) == "flat"
    assert classify([40, -35, 50]) == "volatile"


def test_analyze_growth_margins_ratios():
    years = {
        2022: {"revenue": 100.0, "net_income": 10.0, "gross_profit": 40.0, "debt": 50.0, "equity": 100.0, "cash": 20.0},
        2023: {"revenue": 110.0, "net_income": 12.0, "gross_profit": 45.0, "debt": 40.0, "equity": 110.0, "cash": 25.0},
        2024: {"revenue": 121.0, "net_income": 15.0, "gross_profit": 52.0, "debt": 30.0, "equity": 125.0, "cash": 30.0},
    }
    a = analyze(years)
    assert a["growth"]["revenue"]["cagr"] == pytest.approx(10.0)
    assert a["growth"]["revenue"]["yoy"] == {2023: 10.0, 2024: 10.0}
    assert a["headline"] == {"growth_rate": 10.0, "trend": "positive", "latest_year": 2024}
    assert a["margins"][2024]["net_margin"] == pytest.approx(12.4, abs=0.01)
    assert a["margin_trends"]["gross_margin"] == "expanding"
    assert a["ratios"][2024]["net_debt"] == 0.0
    assert 0 <= a["health"]["score"] <= 100


def test_validation_rules():
    good = {2024: {"revenue": 100.0, "gross_profit": 60.0, "assets": 200.0, "liabilities": 120.0, "equity": 80.0,
                   "net_income": 10.0, "eps": 1.0, "shares_outstanding": 10.0}}
    v = validate_financials(good)
    assert v["summary"]["fail"] == 0 and v["score"] == 100.0

    bad = {2024: {"revenue": -5.0, "gross_profit": 10.0, "assets": 200.0, "liabilities": 50.0, "equity": 80.0,
                  "net_income": 10.0, "eps": 5.0, "shares_outstanding": 10.0}}
    names = {c["name"] for c in validate_financials(bad)["checks"] if c["status"] == "fail"}
    assert {"revenue_non_negative", "balance_sheet_identity", "eps_consistency"} <= names


def test_validation_detects_unit_errors_and_conflicts():
    years = {2023: {"revenue": 1e9}, 2024: {"revenue": 1.1e6}}
    v = validate_financials(years, conflicts=[{"year": 2024, "metric": "revenue", "llm": 1.1e9, "table": 1.1e6}])
    names = [c["name"] for c in v["checks"]]
    assert "unit_consistency" in names and "cross_source_agreement" in names


def test_dcf_math_matches_closed_form():
    a = DCFAssumptions(base_revenue=1000, revenue_growth=[0.0] * 5, fcf_margin=0.1, terminal_growth=0.0,
                       risk_free_rate=0.1, beta=0.0, equity_risk_premium=0.0, shares_outstanding=10, current_price=8)
    r = run_dcf(a)
    # zero growth, r=10%: value = perpetuity of 100 = 1000 total
    assert r["enterprise_value"] == pytest.approx(1000.0)
    assert r["intrinsic_value"] == pytest.approx(100.0)
    assert r["upside"] == pytest.approx(1150.0)
    s = sensitivity(a, 0.1)
    assert len(s["intrinsic_values"]) == 5 and len(s["intrinsic_values"][0]) == 5


def test_dcf_rejects_rate_below_growth():
    a = DCFAssumptions(base_revenue=1, revenue_growth=[0.1], fcf_margin=0.1, terminal_growth=0.05,
                       risk_free_rate=0.02, beta=0.0, equity_risk_premium=0.0)
    with pytest.raises(ValueError):
        run_dcf(a)


def test_build_assumptions_from_history():
    years = {2022: {"revenue": 100.0, "free_cash_flow": 10.0, "eps": 1.0, "net_income": 10.0},
             2024: {"revenue": 121.0, "free_cash_flow": 14.0, "eps": 1.5, "net_income": 15.0, "debt": 5.0, "cash": 2.0}}
    a = build_assumptions(years, {"price": 20.0, "beta": 1.2})
    assert a.revenue_growth[0] == pytest.approx(0.10)
    assert a.shares_outstanding == pytest.approx(10.0)
    assert a.beta == 1.2 and a.current_price == 20.0
    assert run_dcf(a)["intrinsic_value"] > 0


def _prices(n=260, seed=1):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.02, n)))
    idx = pd.bdate_range("2024-01-01", periods=n)
    return pd.DataFrame({"open": close, "high": close * 1.01, "low": close * 0.99, "close": close, "volume": 1e6},
                        index=idx)


def test_indicator_definitions():
    s = pd.Series(np.arange(1, 31, dtype=float))
    assert sma(s, 5).iloc[-1] == pytest.approx(28.0)
    assert ema(s, 10).iloc[-1] < s.iloc[-1]
    assert rsi(s).iloc[-1] == pytest.approx(100.0)  # monotonic gains
    down = pd.Series(np.arange(30, 0, -1, dtype=float))
    assert rsi(down).iloc[-1] == pytest.approx(0.0)
    m = macd(s)
    assert (m["histogram"].dropna() == (m["macd"] - m["signal"]).dropna()).all()
    bb = bollinger(s)
    assert (bb["upper"].dropna() >= bb["lower"].dropna()).all()


def test_compute_all_and_signals():
    df = compute_all(_prices())
    sig = signals(df)
    assert 0 <= sig["rsi_14"] <= 100
    assert sig["sma_200"] is not None and not math.isnan(sig["sma_200"])
    assert sig["interpretation"]
