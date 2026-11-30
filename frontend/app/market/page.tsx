"use client";

import { useState, type FormEvent } from "react";
import { LineChart, Search } from "lucide-react";
import { Disclaimer, Kpi } from "@/components/common";
import { Markdown } from "@/components/markdown";
import { PlotlyChart } from "@/components/plotly-chart";
import { PageHeader } from "@/components/shell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, EmptyState, Skeleton, Spinner } from "@/components/ui/feedback";
import { Input, Label, Select } from "@/components/ui/input";
import { api } from "@/lib/api";
import { fmtCompact, fmtNum, fmtPct } from "@/lib/format";
import type { MarketResult } from "@/lib/types";
import { errorMessage } from "@/lib/utils";

const PERIODS = [
  ["1mo", "1 month"],
  ["3mo", "3 months"],
  ["6mo", "6 months"],
  ["1y", "1 year"],
  ["2y", "2 years"],
  ["5y", "5 years"],
] as const;

const PERF: [string, string][] = [
  ["return_1m", "1M return"],
  ["return_3m", "3M return"],
  ["return_6m", "6M return"],
  ["return_1y", "1Y return"],
  ["volatility_annualized", "Volatility (ann.)"],
  ["max_drawdown", "Max drawdown"],
];

export default function MarketPage() {
  const [ticker, setTicker] = useState("");
  const [period, setPeriod] = useState("1y");
  const [result, setResult] = useState<MarketResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async (e: FormEvent) => {
    e.preventDefault();
    const t = ticker.trim().toUpperCase();
    if (!t) return;
    setBusy(true);
    setError(null);
    try {
      setResult(await api<MarketResult>(`/market/${encodeURIComponent(t)}?period=${period}`));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const s = result?.snapshot;
  const ccy = s?.currency ? ` ${s.currency}` : "";

  return (
    <>
      <PageHeader title="Market & Technicals" description="Live quote, analyst consensus and technical indicators (SMA, EMA, RSI, MACD, Bollinger Bands)." />
      <Card>
        <CardContent className="pt-5">
          <form onSubmit={run} className="flex flex-col gap-3 sm:flex-row sm:items-end">
            <div className="flex flex-col gap-1.5 sm:w-48">
              <Label htmlFor="ticker">Ticker</Label>
              <Input id="ticker" value={ticker} onChange={(e) => setTicker(e.target.value.toUpperCase())} placeholder="e.g. NVDA" maxLength={15} />
            </div>
            <div className="flex flex-col gap-1.5 sm:w-40">
              <Label htmlFor="period">Period</Label>
              <Select id="period" value={period} onChange={(e) => setPeriod(e.target.value)}>
                {PERIODS.map(([v, l]) => (
                  <option key={v} value={v}>
                    {l}
                  </option>
                ))}
              </Select>
            </div>
            <Button type="submit" disabled={!ticker.trim() || busy}>
              {busy ? <Spinner /> : <Search aria-hidden className="h-4 w-4" />}
              Analyze
            </Button>
          </form>
          {error && (
            <Alert tone="bad" className="mt-4">
              {error}
            </Alert>
          )}
        </CardContent>
      </Card>

      {busy && !result && <Skeleton className="mt-6 h-96" />}
      {!result && !busy && (
        <div className="mt-6">
          <EmptyState icon={<LineChart className="h-8 w-8" />} title="Look up a ticker">
            Enter a stock symbol to fetch market data and compute technical indicators.
          </EmptyState>
        </div>
      )}

      {result && s && (
        <div className="mt-6 flex flex-col gap-6">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-lg font-semibold text-fg">{s.name ?? result.ticker}</h2>
            <Badge tone="info">{result.ticker}</Badge>
            {s.sector && <Badge>{s.sector}</Badge>}
            {s.industry && <Badge>{s.industry}</Badge>}
            <span className="text-xs text-muted">Source: {s.source}</span>
          </div>
          <section aria-label="Snapshot" className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            <Kpi
              label="Price"
              value={fmtNum(s.price)}
              sub={
                s.price != null && s.previous_close
                  ? `${fmtPct(((s.price - s.previous_close) / s.previous_close) * 100, 2, true)} today${ccy}`
                  : ccy.trim() || undefined
              }
              tone={s.price != null && s.previous_close ? (s.price >= s.previous_close ? "good" : "bad") : undefined}
            />
            <Kpi label="Market cap" value={fmtCompact(s.market_cap)} />
            <Kpi label="P/E (TTM / fwd)" value={`${fmtNum(s.trailing_pe, 1)} / ${fmtNum(s.forward_pe, 1)}`} />
            <Kpi label="Beta" value={fmtNum(s.beta)} />
            <Kpi label="52-week range" value={<span className="text-lg">{`${fmtNum(s.fifty_two_week_low)} – ${fmtNum(s.fifty_two_week_high)}`}</span>} />
            <Kpi
              label="Analyst target"
              value={fmtNum(s.target_mean_price)}
              sub={[s.analyst_recommendation?.replace(/_/g, " "), s.analyst_count ? `${s.analyst_count} analysts` : null].filter(Boolean).join(" · ") || undefined}
            />
          </section>

          <section aria-label="Performance" className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            {PERF.map(([k, l]) => {
              const v = result.performance[k] ?? null;
              const signed = k.startsWith("return");
              return (
                <Kpi
                  key={k}
                  label={l}
                  value={fmtPct(v, 1, signed)}
                  tone={signed && v != null ? (v >= 0 ? "good" : "bad") : undefined}
                  sub={signed && v != null ? (v >= 0 ? "Gain" : "Loss") : undefined}
                />
              );
            })}
          </section>

          <div className="grid gap-4 lg:grid-cols-3">
            <Card className="min-w-0 lg:col-span-2">
              <CardContent className="p-2">
                <PlotlyChart figure={result.chart} />
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Technical signals</CardTitle>
              </CardHeader>
              <CardContent className="flex flex-col gap-3">
                <ul className="list-disc space-y-1.5 pl-5 text-sm text-fg">
                  {result.indicators.interpretation.map((t) => (
                    <li key={t}>{t}</li>
                  ))}
                </ul>
                <dl className="grid grid-cols-2 gap-y-1.5 border-t border-border pt-3 text-sm">
                  {(
                    [
                      ["rsi_14", "RSI (14)"],
                      ["sma_20", "SMA 20"],
                      ["sma_50", "SMA 50"],
                      ["sma_200", "SMA 200"],
                      ["ema_12", "EMA 12"],
                      ["ema_26", "EMA 26"],
                      ["macd", "MACD"],
                      ["macd_signal", "Signal"],
                      ["bb_upper", "Bollinger upper"],
                      ["bb_lower", "Bollinger lower"],
                    ] as const
                  ).map(([k, l]) => (
                    <div key={k} className="contents">
                      <dt className="text-fg-2">{l}</dt>
                      <dd className="tnum text-right text-fg">{fmtNum(result.indicators[k] as number | null)}</dd>
                    </div>
                  ))}
                </dl>
              </CardContent>
            </Card>
          </div>

          {result.narrative && (
            <Card>
              <CardHeader>
                <CardTitle>Market intelligence summary</CardTitle>
              </CardHeader>
              <CardContent>
                <Markdown>{result.narrative}</Markdown>
              </CardContent>
            </Card>
          )}
          <Disclaimer />
        </div>
      )}
    </>
  );
}
