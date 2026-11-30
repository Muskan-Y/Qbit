"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, type FormEvent } from "react";
import { Calculator } from "lucide-react";
import { DocSelect, Disclaimer, Kpi } from "@/components/common";
import { Markdown } from "@/components/markdown";
import { ChartGrid } from "@/components/plotly-chart";
import { PageHeader } from "@/components/shell";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, EmptyState, Skeleton, Spinner } from "@/components/ui/feedback";
import { Input, Label } from "@/components/ui/input";
import { Table, Td, Th } from "@/components/ui/table";
import { api } from "@/lib/api";
import { fmtCompact, fmtNum, fmtPct, fmtRate } from "@/lib/format";
import { useDocuments } from "@/lib/hooks";
import type { DCFResult } from "@/lib/types";
import { cn, errorMessage } from "@/lib/utils";

type FieldKind = "pct" | "num";
const FIELDS: { key: string; label: string; kind: FieldKind; placeholder: string; hint?: string }[] = [
  { key: "revenue_growth", label: "Revenue growth (%/yr)", kind: "pct", placeholder: "auto: fade from CAGR", hint: "Flat rate for all 5 years" },
  { key: "fcf_margin", label: "FCF margin (%)", kind: "pct", placeholder: "auto: 3-yr average" },
  { key: "terminal_growth", label: "Terminal growth (%)", kind: "pct", placeholder: "2.5" },
  { key: "beta", label: "Beta", kind: "num", placeholder: "auto: market data or 1.0" },
  { key: "risk_free_rate", label: "Risk-free rate (%)", kind: "pct", placeholder: "4.3" },
  { key: "equity_risk_premium", label: "Equity risk premium (%)", kind: "pct", placeholder: "5.5" },
  { key: "pre_tax_cost_of_debt", label: "Pre-tax cost of debt (%)", kind: "pct", placeholder: "5.0" },
  { key: "tax_rate", label: "Tax rate (%)", kind: "pct", placeholder: "21" },
  { key: "shares_outstanding", label: "Shares outstanding", kind: "num", placeholder: "auto" },
  { key: "current_price", label: "Current price", kind: "num", placeholder: "auto: market data" },
];

function ValuationView() {
  const params = useSearchParams();
  const { docs } = useDocuments();
  const [docId, setDocId] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [useMarket, setUseMarket] = useState(true);
  const [result, setResult] = useState<DCFResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const d = params.get("doc");
    if (d) setDocId(d);
  }, [params]);

  const run = async (e: FormEvent) => {
    e.preventDefault();
    const body: Record<string, unknown> = { document_id: docId, use_market_data: useMarket };
    for (const f of FIELDS) {
      const raw = values[f.key]?.trim();
      if (!raw) continue;
      const n = Number(raw.replace(/,/g, ""));
      if (!Number.isFinite(n)) {
        setError(`${f.label} must be a number.`);
        return;
      }
      body[f.key] = f.kind === "pct" ? n / 100 : n;
    }
    setBusy(true);
    setError(null);
    try {
      setResult(await api<DCFResult>("/valuation/dcf", { method: "POST", json: body }));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const upside = result?.upside ?? null;

  return (
    <>
      <PageHeader title="DCF Valuation" description="Automated discounted-cash-flow model built from extracted financials and market data." />
      <Card>
        <CardHeader>
          <CardTitle>Assumptions</CardTitle>
          <CardDescription>Leave a field blank to let the DCF agent derive it from history and market data.</CardDescription>
        </CardHeader>
        <CardContent>
          {!docs ? (
            <Skeleton className="h-40" />
          ) : (
            <form onSubmit={run} className="flex flex-col gap-4">
              <div className="max-w-md">
                <DocSelect id="dcf-doc" docs={docs} value={docId} onChange={setDocId} />
              </div>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
                {FIELDS.map((f) => (
                  <div key={f.key} className="flex flex-col gap-1.5">
                    <Label htmlFor={`f-${f.key}`}>{f.label}</Label>
                    <Input
                      id={`f-${f.key}`}
                      inputMode="decimal"
                      value={values[f.key] ?? ""}
                      onChange={(e) => setValues((v) => ({ ...v, [f.key]: e.target.value }))}
                      placeholder={f.placeholder}
                      aria-describedby={f.hint ? `h-${f.key}` : undefined}
                    />
                    {f.hint && (
                      <span id={`h-${f.key}`} className="text-xs text-muted">
                        {f.hint}
                      </span>
                    )}
                  </div>
                ))}
              </div>
              <label className="flex items-center gap-2 text-sm text-fg-2">
                <input type="checkbox" className="h-4 w-4 accent-[var(--primary)]" checked={useMarket} onChange={(e) => setUseMarket(e.target.checked)} />
                Use live market data (price, beta, shares, market cap) when the document has a ticker
              </label>
              <div className="flex flex-wrap gap-2">
                <Button type="submit" disabled={!docId || busy}>
                  {busy ? <Spinner /> : <Calculator aria-hidden className="h-4 w-4" />}
                  {busy ? "Valuing…" : "Run valuation"}
                </Button>
                <Button variant="ghost" onClick={() => setValues({})} disabled={busy}>
                  Reset assumptions
                </Button>
              </div>
              {error && <Alert tone="bad">{error}</Alert>}
            </form>
          )}
        </CardContent>
      </Card>

      {!result && !busy && (
        <div className="mt-6">
          <EmptyState icon={<Calculator className="h-8 w-8" />} title="No valuation yet">
            Pick a processed document and run the model.
          </EmptyState>
        </div>
      )}

      {result && (
        <div className="mt-6 flex flex-col gap-6">
          {result.market_error && (
            <Alert tone="warn" title="Market data unavailable">
              {result.market_error}. Provide the current price and beta manually for an upside estimate.
            </Alert>
          )}
          <section aria-label="Valuation summary" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Kpi label="Intrinsic value / share" value={fmtNum(result.intrinsic_value)} sub={result.company} />
            <Kpi label="Current price" value={fmtNum(result.current_price)} sub={result.current_price ? "Market" : "Not available"} />
            <Kpi
              label="Upside / downside"
              value={fmtPct(upside, 1, true)}
              sub={upside == null ? "Needs current price" : upside >= 0 ? "Undervalued vs model" : "Overvalued vs model"}
              tone={upside == null ? undefined : upside >= 0 ? "good" : "bad"}
            />
            <Kpi label="WACC" value={fmtRate(result.wacc.used_discount_rate)} sub={`Terminal value ${fmtRate(result.terminal_value_share, 0)} of EV`} />
          </section>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle>Capital structure & WACC</CardTitle>
              </CardHeader>
              <CardContent>
                <dl className="grid grid-cols-2 gap-y-2 text-sm">
                  <dt className="text-fg-2">Cost of equity</dt>
                  <dd className="tnum text-right">{fmtRate(result.wacc.cost_of_equity)}</dd>
                  <dt className="text-fg-2">After-tax cost of debt</dt>
                  <dd className="tnum text-right">{fmtRate(result.wacc.after_tax_cost_of_debt)}</dd>
                  <dt className="text-fg-2">Equity weight</dt>
                  <dd className="tnum text-right">{fmtRate(result.wacc.equity_weight, 1)}</dd>
                  <dt className="text-fg-2">Debt weight</dt>
                  <dd className="tnum text-right">{fmtRate(result.wacc.debt_weight, 1)}</dd>
                  <dt className="text-fg-2">Enterprise value</dt>
                  <dd className="tnum text-right">{fmtCompact(result.enterprise_value)}</dd>
                  <dt className="text-fg-2">Equity value</dt>
                  <dd className="tnum text-right">{fmtCompact(result.equity_value)}</dd>
                  <dt className="text-fg-2">PV of explicit FCF</dt>
                  <dd className="tnum text-right">{fmtCompact(result.pv_fcf_sum)}</dd>
                  <dt className="text-fg-2">PV of terminal value</dt>
                  <dd className="tnum text-right">{fmtCompact(result.pv_terminal_value)}</dd>
                </dl>
                {result.assumptions.notes && result.assumptions.notes.length > 0 && (
                  <ul className="mt-4 list-disc pl-5 text-xs text-fg-2">
                    {result.assumptions.notes.map((n) => (
                      <li key={n}>{n}</li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Projections</CardTitle>
              </CardHeader>
              <CardContent>
                <Table>
                  <thead>
                    <tr>
                      <Th>Year</Th>
                      <Th className="text-right">Revenue</Th>
                      <Th className="text-right">Growth</Th>
                      <Th className="text-right">FCF</Th>
                      <Th className="text-right">PV of FCF</Th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.projections.map((p) => (
                      <tr key={p.year}>
                        <Td>Y{p.year}</Td>
                        <Td className="tnum text-right">{fmtCompact(p.revenue)}</Td>
                        <Td className="tnum text-right">{fmtRate(p.growth, 1)}</Td>
                        <Td className="tnum text-right">{fmtCompact(p.fcf)}</Td>
                        <Td className="tnum text-right">{fmtCompact(p.pv_fcf)}</Td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Sensitivity: value per share</CardTitle>
              <CardDescription>Rows: discount rate. Columns: terminal growth. Base case outlined.</CardDescription>
            </CardHeader>
            <CardContent>
              <Table>
                <thead>
                  <tr>
                    <Th>WACC \ g</Th>
                    {result.sensitivity.terminal_growth_rates.map((g) => (
                      <Th key={g} className="text-right">
                        {fmtRate(g, 1)}
                      </Th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {result.sensitivity.discount_rates.map((r, i) => (
                    <tr key={r}>
                      <Td className="font-medium">{fmtRate(r, 1)}</Td>
                      {result.sensitivity.intrinsic_values[i].map((v, j) => {
                        const base = i === 2 && j === 2;
                        const vsPrice = v != null && result.current_price ? v - result.current_price : null;
                        return (
                          <Td
                            key={j}
                            className={cn("tnum text-right", base && "font-semibold outline outline-2 -outline-offset-2 outline-primary")}
                          >
                            {fmtNum(v)}
                            {vsPrice != null && (
                              <span className={cn("ml-1 text-xs", vsPrice >= 0 ? "text-good" : "text-bad")}>{vsPrice >= 0 ? "▲" : "▼"}</span>
                            )}
                          </Td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </Table>
              {result.current_price != null && (
                <p className="mt-2 text-xs text-muted">▲ above / ▼ below the current price of {fmtNum(result.current_price)}.</p>
              )}
            </CardContent>
          </Card>

          <ChartGrid charts={result.charts} />

          {result.narrative && (
            <Card>
              <CardHeader>
                <CardTitle>Valuation commentary</CardTitle>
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

export default function ValuationPage() {
  return (
    <Suspense fallback={<Skeleton className="h-96" />}>
      <ValuationView />
    </Suspense>
  );
}
