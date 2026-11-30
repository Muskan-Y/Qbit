"""Market Intelligence data sources: Yahoo Finance (yfinance) and Alpha Vantage."""

from __future__ import annotations

import logging
import re
import threading
import time
from typing import Any

import httpx
import pandas as pd

from app.config import get_settings

logger = logging.getLogger(__name__)

_TICKER = re.compile(r"^[A-Z0-9.\-^=]{1,15}$")
_CACHE: dict[tuple, tuple[float, Any]] = {}
_LOCK = threading.Lock()
_TTL = 900.0
PERIOD_DAYS = {"1mo": 31, "3mo": 92, "6mo": 183, "1y": 365, "2y": 730, "5y": 1826}


class MarketDataError(RuntimeError):
    pass


def normalize_ticker(ticker: str) -> str:
    t = (ticker or "").strip().upper()
    if not _TICKER.match(t):
        raise MarketDataError(f"Invalid ticker '{ticker}'")
    return t


def _cached(key: tuple, fn):
    now = time.time()
    with _LOCK:
        hit = _CACHE.get(key)
        if hit and now - hit[0] < _TTL:
            return hit[1]
    value = fn()
    with _LOCK:
        _CACHE[key] = (now, value)
    return value


# ---------------------------------------------------------------- Yahoo
def _yahoo_history(ticker: str, period: str) -> pd.DataFrame:
    import yfinance as yf

    df = yf.Ticker(ticker).history(period=period, auto_adjust=True)
    if df is None or df.empty:
        raise MarketDataError(f"No price history for {ticker}")
    df = df.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]]
    df.index = pd.to_datetime(df.index).tz_localize(None)
    return df


def _yahoo_snapshot(ticker: str) -> dict:
    import yfinance as yf

    t = yf.Ticker(ticker)
    try:
        info = t.info or {}
    except Exception as exc:  # yfinance raises on unknown tickers / throttling
        raise MarketDataError(f"Yahoo Finance lookup failed for {ticker}: {exc}") from exc
    price = info.get("currentPrice") or info.get("regularMarketPrice")
    if price is None:
        try:
            price = float(t.fast_info["last_price"])
        except Exception:
            price = None
    if price is None and not info.get("shortName"):
        raise MarketDataError(f"Unknown ticker {ticker}")
    return {
        "ticker": ticker,
        "name": info.get("longName") or info.get("shortName"),
        "currency": info.get("currency"),
        "sector": info.get("sector"),
        "industry": info.get("industry"),
        "price": price,
        "previous_close": info.get("previousClose"),
        "market_cap": info.get("marketCap"),
        "beta": info.get("beta"),
        "shares_outstanding": info.get("sharesOutstanding"),
        "trailing_pe": info.get("trailingPE"),
        "forward_pe": info.get("forwardPE"),
        "price_to_book": info.get("priceToBook"),
        "ev_to_ebitda": info.get("enterpriseToEbitda"),
        "dividend_yield": info.get("dividendYield"),
        "fifty_two_week_high": info.get("fiftyTwoWeekHigh"),
        "fifty_two_week_low": info.get("fiftyTwoWeekLow"),
        "analyst_recommendation": info.get("recommendationKey"),
        "analyst_mean_score": info.get("recommendationMean"),
        "analyst_count": info.get("numberOfAnalystOpinions"),
        "target_mean_price": info.get("targetMeanPrice"),
        "target_high_price": info.get("targetHighPrice"),
        "target_low_price": info.get("targetLowPrice"),
        "source": "yahoo",
    }


# ---------------------------------------------------------- Alpha Vantage
def _av(params: dict) -> dict:
    key = get_settings().alpha_vantage_api_key
    if not key:
        raise MarketDataError("ALPHA_VANTAGE_API_KEY is not configured")
    r = httpx.get("https://www.alphavantage.co/query", params=params | {"apikey": key}, timeout=30)
    r.raise_for_status()
    data = r.json()
    if "Error Message" in data or "Note" in data or "Information" in data:
        raise MarketDataError(data.get("Error Message") or data.get("Note") or data.get("Information"))
    return data


def _num(v: Any) -> float | None:
    try:
        return float(v) if v not in (None, "None", "-", "") else None
    except (TypeError, ValueError):
        return None


def _av_history(ticker: str, period: str) -> pd.DataFrame:
    days = PERIOD_DAYS.get(period, 365)
    data = _av({"function": "TIME_SERIES_DAILY", "symbol": ticker, "outputsize": "full" if days > 140 else "compact"})
    series = data.get("Time Series (Daily)") or {}
    if not series:
        raise MarketDataError(f"No price history for {ticker}")
    df = pd.DataFrame.from_dict(series, orient="index").astype(float)
    df.columns = ["open", "high", "low", "close", "volume"]
    df.index = pd.to_datetime(df.index)
    df = df.sort_index()
    return df[df.index >= df.index.max() - pd.Timedelta(days=days)]


def _av_snapshot(ticker: str) -> dict:
    ov = _av({"function": "OVERVIEW", "symbol": ticker})
    quote = _av({"function": "GLOBAL_QUOTE", "symbol": ticker}).get("Global Quote", {})
    ratings = {k: _num(ov.get(f"AnalystRating{k}")) or 0 for k in ("StrongBuy", "Buy", "Hold", "Sell", "StrongSell")}
    count = sum(ratings.values())
    mean = (
        sum(w * ratings[k] for w, k in zip((1, 2, 3, 4, 5), ratings, strict=True)) / count if count else None
    )
    return {
        "ticker": ticker,
        "name": ov.get("Name"),
        "currency": ov.get("Currency"),
        "sector": ov.get("Sector"),
        "industry": ov.get("Industry"),
        "price": _num(quote.get("05. price")),
        "previous_close": _num(quote.get("08. previous close")),
        "market_cap": _num(ov.get("MarketCapitalization")),
        "beta": _num(ov.get("Beta")),
        "shares_outstanding": _num(ov.get("SharesOutstanding")),
        "trailing_pe": _num(ov.get("TrailingPE")),
        "forward_pe": _num(ov.get("ForwardPE")),
        "price_to_book": _num(ov.get("PriceToBookRatio")),
        "ev_to_ebitda": _num(ov.get("EVToEBITDA")),
        "dividend_yield": _num(ov.get("DividendYield")),
        "fifty_two_week_high": _num(ov.get("52WeekHigh")),
        "fifty_two_week_low": _num(ov.get("52WeekLow")),
        "analyst_recommendation": None,
        "analyst_mean_score": round(mean, 2) if mean else None,
        "analyst_count": int(count) or None,
        "target_mean_price": _num(ov.get("AnalystTargetPrice")),
        "target_high_price": None,
        "target_low_price": None,
        "source": "alphavantage",
    }


# ---------------------------------------------------------------- public
def get_history(ticker: str, period: str = "1y") -> pd.DataFrame:
    ticker = normalize_ticker(ticker)
    if period not in PERIOD_DAYS:
        raise MarketDataError(f"Unsupported period {period}; use one of {list(PERIOD_DAYS)}")
    provider = get_settings().market_provider
    fn = _av_history if provider == "alphavantage" else _yahoo_history
    return _cached(("history", provider, ticker, period), lambda: fn(ticker, period))


def get_snapshot(ticker: str) -> dict:
    ticker = normalize_ticker(ticker)
    provider = get_settings().market_provider
    fn = _av_snapshot if provider == "alphavantage" else _yahoo_snapshot
    return _cached(("snapshot", provider, ticker), lambda: fn(ticker))


def price_performance(df: pd.DataFrame) -> dict:
    close = df["close"]
    last = float(close.iloc[-1])

    def ret(days: int) -> float | None:
        cutoff = close.index.max() - pd.Timedelta(days=days)
        past = close[close.index <= cutoff]
        if past.empty and close.index.min() - cutoff <= pd.Timedelta(days=7):
            past = close.iloc[:1]  # window starts a few days after the cutoff (weekends/holidays)
        return round((last / float(past.iloc[-1]) - 1) * 100, 2) if not past.empty else None

    daily = close.pct_change().dropna()
    return {
        "last_close": round(last, 4),
        "return_1m": ret(30),
        "return_3m": ret(91),
        "return_6m": ret(182),
        "return_1y": ret(365),
        "volatility_annualized": round(float(daily.std() * (252 ** 0.5) * 100), 2) if len(daily) > 5 else None,
        "max_drawdown": round(float(((close / close.cummax()) - 1).min() * 100), 2),
    }
