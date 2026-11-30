"""Technical indicators implemented in pandas (TA-Lib-compatible definitions, no C dependency)."""

from __future__ import annotations

import math

import pandas as pd


def sma(close: pd.Series, window: int) -> pd.Series:
    return close.rolling(window=window, min_periods=window).mean()


def ema(close: pd.Series, span: int) -> pd.Series:
    return close.ewm(span=span, adjust=False, min_periods=span).mean()


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Wilder's RSI."""
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss
    out = 100 - 100 / (1 + rs)
    return out.where(avg_loss != 0, 100.0).where(avg_gain.notna())


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    line = ema(close, fast) - ema(close, slow)
    sig = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return pd.DataFrame({"macd": line, "signal": sig, "histogram": line - sig})


def bollinger(close: pd.Series, window: int = 20, num_std: float = 2.0) -> pd.DataFrame:
    mid = sma(close, window)
    std = close.rolling(window=window, min_periods=window).std(ddof=0)
    return pd.DataFrame({"upper": mid + num_std * std, "middle": mid, "lower": mid - num_std * std})


def compute_all(prices: pd.DataFrame) -> pd.DataFrame:
    """prices: DataFrame indexed by date with a `close` column."""
    close = prices["close"].astype(float)
    out = prices.copy()
    out["sma_20"] = sma(close, 20)
    out["sma_50"] = sma(close, 50)
    out["sma_200"] = sma(close, 200)
    out["ema_12"] = ema(close, 12)
    out["ema_26"] = ema(close, 26)
    out["rsi_14"] = rsi(close, 14)
    out = out.join(macd(close)).join(bollinger(close).add_prefix("bb_"))
    return out


def _last(series: pd.Series) -> float | None:
    s = series.dropna()
    if s.empty:
        return None
    v = float(s.iloc[-1])
    return None if math.isnan(v) else round(v, 4)


def signals(df: pd.DataFrame) -> dict:
    """Plain-language interpretation of the latest indicator values."""
    close = _last(df["close"])
    rsi_v = _last(df["rsi_14"])
    out: dict = {
        "close": close,
        "rsi_14": rsi_v,
        "sma_20": _last(df["sma_20"]),
        "sma_50": _last(df["sma_50"]),
        "sma_200": _last(df["sma_200"]),
        "ema_12": _last(df["ema_12"]),
        "ema_26": _last(df["ema_26"]),
        "macd": _last(df["macd"]),
        "macd_signal": _last(df["signal"]),
        "macd_histogram": _last(df["histogram"]),
        "bb_upper": _last(df["bb_upper"]),
        "bb_middle": _last(df["bb_middle"]),
        "bb_lower": _last(df["bb_lower"]),
        "interpretation": [],
    }
    notes: list[str] = out["interpretation"]
    if rsi_v is not None:
        if rsi_v > 70:
            notes.append(f"RSI {rsi_v:.1f} > 70: overbought")
        elif rsi_v < 30:
            notes.append(f"RSI {rsi_v:.1f} < 30: oversold")
        else:
            notes.append(f"RSI {rsi_v:.1f}: neutral momentum")
    if out["macd"] is not None and out["macd_signal"] is not None:
        notes.append("MACD above signal line: bullish momentum" if out["macd"] > out["macd_signal"]
                     else "MACD below signal line: bearish momentum")
    if close is not None and out["sma_200"] is not None:
        notes.append("Price above 200-day SMA: long-term uptrend" if close > out["sma_200"]
                     else "Price below 200-day SMA: long-term downtrend")
    if out["sma_50"] is not None and out["sma_200"] is not None:
        notes.append("50-day SMA above 200-day (golden-cross regime)" if out["sma_50"] > out["sma_200"]
                     else "50-day SMA below 200-day (death-cross regime)")
    if close is not None and out["bb_upper"] is not None and out["bb_lower"] is not None:
        if close > out["bb_upper"]:
            notes.append("Price above upper Bollinger Band: stretched to the upside")
        elif close < out["bb_lower"]:
            notes.append("Price below lower Bollinger Band: stretched to the downside")
    return out
