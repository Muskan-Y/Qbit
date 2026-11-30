"""Visualization Agent: Plotly figure builders returned as JSON specs (rendered by the frontend).

Colors use the validated categorical order (light-mode steps); the frontend swaps to the
dark-mode steps and theme surfaces. One y-axis per panel; indicators get their own panels.
"""

from __future__ import annotations

from typing import Any

import plotly.graph_objects as go
from plotly.subplots import make_subplots

from app.finance.metrics import METRIC_LABELS

SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
POSITIVE, NEGATIVE = "#1baf7a", "#e34948"
PER_SHARE = {"eps"}
RATIO_METRICS = {"gross_margin", "operating_margin", "ebitda_margin", "net_margin", "fcf_margin"}


def _scale(values: list[float]) -> tuple[float, str]:
    peak = max((abs(v) for v in values if v is not None), default=0)
    if peak >= 1e9:
        return 1e9, "B"
    if peak >= 1e6:
        return 1e6, "M"
    if peak >= 1e3:
        return 1e3, "K"
    return 1.0, ""


def _layout(fig: go.Figure, title: str, y_title: str = "", **extra: Any) -> dict:
    fig.update_layout(
        title={"text": title, "x": 0, "xanchor": "left", "font": {"size": 15}},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"family": "Inter, system-ui, sans-serif", "size": 12, "color": "#52514e"},
        margin={"l": 56, "r": 24, "t": 56, "b": 48},
        hovermode="x unified",
        legend={"orientation": "h", "y": -0.18, "x": 0},
        bargap=0.35,
        bargroupgap=0.08,
        **extra,
    )
    fig.update_xaxes(showgrid=False, linecolor="#d4d3cf", type="category", ticks="")
    fig.update_yaxes(gridcolor="rgba(128,128,128,0.15)", zeroline=True, zerolinecolor="#d4d3cf",
                     title_text=y_title, rangemode="tozero")
    return fig.to_plotly_json()


def _series(years: dict[int, dict], metric: str) -> tuple[list[str], list[float | None]]:
    ordered = sorted(years)
    return [str(y) for y in ordered], [years[y].get(metric) for y in ordered]


def metric_trend(years: dict[int, dict], metrics: list[str], kind: str = "line", title: str | None = None) -> dict:
    """Line or bar chart of one or more absolute metrics (same unit only: one axis)."""
    fig = go.Figure()
    all_values = [v for m in metrics for v in _series(years, m)[1] if v is not None]
    per_share = all(m in PER_SHARE for m in metrics)
    factor, suffix = (1.0, "") if per_share else _scale(all_values)
    for i, metric in enumerate(metrics):
        x, y = _series(years, metric)
        y_scaled = [v / factor if v is not None else None for v in y]
        name = METRIC_LABELS.get(metric, metric)
        color = SERIES[i % len(SERIES)]
        hover = f"{name}: %{{y:,.2f}}{suffix}<extra></extra>"
        if kind == "bar":
            fig.add_bar(x=x, y=y_scaled, name=name, marker={"color": color, "cornerradius": 4,
                                                             "line": {"width": 0}}, hovertemplate=hover)
        else:
            fig.add_scatter(x=x, y=y_scaled, name=name, mode="lines+markers", line={"width": 2, "color": color},
                            marker={"size": 8, "color": color, "line": {"width": 2, "color": "#fcfcfb"}},
                            hovertemplate=hover, connectgaps=True)
    unit = "per share" if per_share else (f"{suffix}" if suffix else "")
    label = title or (" vs ".join(METRIC_LABELS.get(m, m) for m in metrics) + (" trend" if kind == "line" else ""))
    return _layout(fig, label, unit, showlegend=len(metrics) > 1)


def growth_chart(analysis: dict, metric: str = "revenue") -> dict:
    yoy = analysis.get("growth", {}).get(metric, {}).get("yoy", {})
    x = [str(y) for y in sorted(yoy, key=int)]
    y = [yoy[k] if k in yoy else yoy[int(k)] for k in sorted(yoy, key=int)]
    fig = go.Figure()
    fig.add_bar(x=x, y=y, name="YoY growth",
                marker={"color": [POSITIVE if v >= 0 else NEGATIVE for v in y], "cornerradius": 4},
                text=[f"{v:+.1f}%" for v in y], textposition="outside",
                hovertemplate="%{x}: %{y:+.2f}%<extra></extra>")
    out = _layout(fig, f"{METRIC_LABELS.get(metric, metric)} YoY growth", "%", showlegend=False)
    out["layout"]["yaxis"]["rangemode"] = "normal"
    return out


def margin_chart(analysis: dict) -> dict:
    margins = analysis.get("margins", {})
    years = sorted(margins, key=int)
    fig = go.Figure()
    names = ["gross_margin", "operating_margin", "ebitda_margin", "net_margin", "fcf_margin"]
    present = [n for n in names if any(n in margins[y] for y in years)]
    for i, name in enumerate(present):
        fig.add_scatter(x=[str(y) for y in years], y=[margins[y].get(name) for y in years],
                        name=name.replace("_", " ").title(), mode="lines+markers",
                        line={"width": 2, "color": SERIES[i]}, marker={"size": 8, "color": SERIES[i]},
                        hovertemplate="%{y:.1f}%<extra>" + name.replace("_", " ").title() + "</extra>")
    out = _layout(fig, "Margin trends", "% of revenue")
    out["layout"]["yaxis"]["rangemode"] = "normal"
    return out


def comparison_chart(companies: list[dict], metric: str) -> dict:
    """companies: [{"name": str, "years": {year: {metric: value}}}] -> grouped bars by year."""
    fig = go.Figure()
    values = [v.get(metric) for c in companies for v in c["years"].values() if v.get(metric) is not None]
    is_ratio = metric in RATIO_METRICS
    factor, suffix = (1.0, "%") if is_ratio else ((1.0, "") if metric in PER_SHARE else _scale(values))
    all_years = sorted({int(y) for c in companies for y in c["years"]})
    for i, company in enumerate(companies[: len(SERIES)]):
        ys = [company["years"].get(y, company["years"].get(str(y), {})).get(metric) for y in all_years]
        fig.add_bar(x=[str(y) for y in all_years], y=[v / factor if v is not None else None for v in ys],
                    name=company["name"], marker={"color": SERIES[i], "cornerradius": 4},
                    hovertemplate=f"{company['name']}: %{{y:,.2f}}{suffix}<extra></extra>")
    label = metric.replace("_", " ").title() if is_ratio else METRIC_LABELS.get(metric, metric)
    return _layout(fig, f"{label} comparison", suffix, barmode="group")


def price_chart(df, ticker: str) -> dict:
    """Price + SMA/Bollinger (row 1), RSI (row 2), MACD (row 3). Separate panels, one axis each."""
    fig = make_subplots(rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.05, row_heights=[0.6, 0.2, 0.2])
    x = [d.strftime("%Y-%m-%d") for d in df.index]
    fig.add_scatter(x=x, y=df["bb_upper"], name="Bollinger upper", line={"width": 1, "color": "rgba(42,120,214,0.35)"},
                    showlegend=False, hoverinfo="skip", row=1, col=1)
    fig.add_scatter(x=x, y=df["bb_lower"], name="Bollinger band", line={"width": 1, "color": "rgba(42,120,214,0.35)"},
                    fill="tonexty", fillcolor="rgba(42,120,214,0.08)", hoverinfo="skip", row=1, col=1)
    fig.add_scatter(x=x, y=df["close"], name="Close", line={"width": 2, "color": SERIES[0]}, row=1, col=1)
    fig.add_scatter(x=x, y=df["sma_50"], name="SMA 50", line={"width": 2, "color": SERIES[1]}, row=1, col=1)
    fig.add_scatter(x=x, y=df["sma_200"], name="SMA 200", line={"width": 2, "color": SERIES[6]}, row=1, col=1)
    fig.add_scatter(x=x, y=df["rsi_14"], name="RSI 14", line={"width": 2, "color": SERIES[2]}, row=2, col=1)
    for level in (30, 70):
        fig.add_hline(y=level, line={"width": 1, "dash": "dot", "color": "#8a8984"}, row=2, col=1)
    fig.add_bar(x=x, y=df["histogram"], name="MACD histogram",
                marker={"color": [POSITIVE if (v or 0) >= 0 else NEGATIVE for v in df["histogram"].fillna(0)]},
                row=3, col=1)
    fig.add_scatter(x=x, y=df["macd"], name="MACD", line={"width": 2, "color": SERIES[0]}, row=3, col=1)
    fig.add_scatter(x=x, y=df["signal"], name="Signal", line={"width": 2, "color": SERIES[1]}, row=3, col=1)
    out = _layout(fig, f"{ticker} price & technical indicators", height=720)
    lay = out["layout"]
    for axis in ("xaxis", "xaxis2", "xaxis3"):
        if axis in lay:
            lay[axis]["type"] = "date"
    for axis, title in (("yaxis", "Price"), ("yaxis2", "RSI"), ("yaxis3", "MACD")):
        if axis in lay:
            lay[axis]["title"] = {"text": title}
            lay[axis]["rangemode"] = "normal"
    if "yaxis2" in lay:
        lay["yaxis2"]["range"] = [0, 100]
    return out


def sensitivity_heatmap(sens: dict, current_price: float | None) -> dict:
    z = sens["intrinsic_values"]
    fig = go.Figure(go.Heatmap(
        z=z,
        x=[f"{g:.1%}" for g in sens["terminal_growth_rates"]],
        y=[f"{r:.1%}" for r in sens["discount_rates"]],
        colorscale=[[0, "#cde2fb"], [0.5, "#3987e5"], [1, "#0d366b"]],
        text=[[f"{v:,.0f}" if v is not None else "" for v in row] for row in z],
        texttemplate="%{text}",
        hovertemplate="WACC %{y}, g %{x}: %{z:,.2f}/share<extra></extra>",
        colorbar={"title": {"text": "Value/share"}},
    ))
    title = "DCF sensitivity: discount rate × terminal growth"
    if current_price:
        title += f" (current price {current_price:,.2f})"
    out = _layout(fig, title)
    out["layout"]["xaxis"]["title"] = {"text": "Terminal growth"}
    out["layout"]["yaxis"]["title"] = {"text": "Discount rate"}
    out["layout"]["hovermode"] = "closest"
    return out


def auto_charts(years: dict[int, dict], analysis: dict) -> list[dict]:
    """Default chart set for a document: revenue, EBITDA, EPS trends, growth and margins."""
    charts: list[dict] = []
    if any(years[y].get("revenue") is not None for y in years):
        charts.append({"id": "revenue_trend", "figure": metric_trend(years, ["revenue"], title="Revenue trend")})
    absolute = [m for m in ("ebitda", "net_income", "free_cash_flow") if any(years[y].get(m) is not None for y in years)]
    if absolute:
        charts.append({"id": "profit_trend", "figure": metric_trend(years, absolute, kind="bar",
                                                                   title="Profitability & cash flow")})
    if any(years[y].get("eps") is not None for y in years):
        charts.append({"id": "eps_trend", "figure": metric_trend(years, ["eps"], title="EPS trend")})
    if analysis.get("growth", {}).get("revenue", {}).get("yoy"):
        charts.append({"id": "revenue_growth", "figure": growth_chart(analysis, "revenue")})
    if analysis.get("margins"):
        charts.append({"id": "margins", "figure": margin_chart(analysis)})
    return charts
