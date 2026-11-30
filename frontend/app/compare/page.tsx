"use client";

import { useState } from "react";
import { GitCompareArrows } from "lucide-react";
import { docLabel } from "@/components/common";
import { ChartGrid } from "@/components/plotly-chart";
import { PageHeader } from "@/components/shell";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, EmptyState, Skeleton, Spinner } from "@/components/ui/feedback";
import { Table, Td, Th } from "@/components/ui/table";
import { api } from "@/lib/api";
import { fmtMetric, fmtPct, label } from "@/lib/format";
import { useDocuments } from "@/lib/hooks";
import type { CompareResult } from "@/lib/types";
import { errorMessage } from "@/lib/utils";

const METRICS = ["revenue", "net_income", "ebitda", "free_cash_flow", "eps", "gross_margin", "operating_margin", "net_margin"];

export default function ComparePage() {
  const { docs } = useDocuments();
  const [selected, setSelected] = useState<string[]>([]);
  const [metrics, setMetrics] = useState<string[]>(["revenue", "net_income", "net_margin"]);
  const [result, setResult] = useState<CompareResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ready = (docs ?? []).filter((d) => d.status === "completed");
  const toggle = (list: string[], set: (v: string[]) => void, v: string) =>
    set(list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);

  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      setResult(await api<CompareResult>("/compare", { method: "POST", json: { document_ids: selected, metrics } }));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader title="Company Comparison" description="Benchmark growth, profitability and cash generation side by side." />
      <Card>
        <CardHeader>
          <CardTitle>Select companies and metrics</CardTitle>
          <CardDescription>Choose at least two processed documents (up to eight).</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-5">
          {!docs && <Skeleton className="h-16" />}
          {docs && ready.length < 2 && (
            <Alert tone="info" title="Need more documents">
              Upload and process at least two reports (for example, two companies or two years of filings) to compare.
            </Alert>
          )}
          {ready.length > 0 && (
            <fieldset>
              <legend className="mb-2 text-sm font-medium text-fg-2">Documents</legend>
              <div className="flex flex-wrap gap-2">
                {ready.map((d) => (
                  <label
                    key={d.id}
                    className="flex cursor-pointer items-center gap-2 rounded-lg border border-border px-3 py-1.5 text-sm has-[:checked]:border-primary has-[:checked]:bg-primary-soft"
                  >
                    <input
                      type="checkbox"
                      className="h-4 w-4 accent-[var(--primary)]"
                      checked={selected.includes(d.id)}
                      onChange={() => toggle(selected, setSelected, d.id)}
                      disabled={!selected.includes(d.id) && selected.length >= 8}
                    />
                    <span className="[overflow-wrap:anywhere]">{docLabel(d)}</span>
                  </label>
                ))}
              </div>
            </fieldset>
          )}
          <fieldset>
            <legend className="mb-2 text-sm font-medium text-fg-2">Metrics</legend>
            <div className="flex flex-wrap gap-2">
              {METRICS.map((m) => (
                <label
                  key={m}
                  className="flex cursor-pointer items-center gap-2 rounded-lg border border-border px-3 py-1.5 text-sm has-[:checked]:border-primary has-[:checked]:bg-primary-soft"
                >
                  <input
                    type="checkbox"
                    className="h-4 w-4 accent-[var(--primary)]"
                    checked={metrics.includes(m)}
                    onChange={() => toggle(metrics, setMetrics, m)}
                  />
                  {label(m)}
                </label>
              ))}
            </div>
          </fieldset>
          <Button onClick={run} disabled={busy || selected.length < 2 || !metrics.length} className="self-start">
            {busy ? <Spinner /> : <GitCompareArrows aria-hidden className="h-4 w-4" />}
            Compare
          </Button>
          {error && <Alert tone="bad">{error}</Alert>}
        </CardContent>
      </Card>

      {!result && !busy && (
        <div className="mt-6">
          <EmptyState icon={<GitCompareArrows className="h-8 w-8" />} title="No comparison yet">
            Pick documents and metrics above, then run the comparison.
          </EmptyState>
        </div>
      )}

      {result && (
        <div className="mt-6 flex flex-col gap-6">
          {result.warnings.map((w) => (
            <Alert key={w} tone="warn">
              {w}
            </Alert>
          ))}
          <Card>
            <CardHeader>
              <CardTitle>Latest fiscal year</CardTitle>
              <CardDescription>Most recent extracted year per company, with CAGR across available years.</CardDescription>
            </CardHeader>
            <CardContent>
              <Table>
                <thead>
                  <tr>
                    <Th>Company</Th>
                    <Th className="text-right">FY</Th>
                    {metrics.map((m) => (
                      <Th key={m} className="text-right">
                        {label(m)}
                      </Th>
                    ))}
                    <Th className="text-right">Health</Th>
                  </tr>
                </thead>
                <tbody>
                  {result.companies.map((c) => (
                    <tr key={c.document_id}>
                      <Td className="font-medium">
                        {c.name}
                        {c.currency && <span className="ml-1 text-xs text-muted">{c.currency}</span>}
                      </Td>
                      <Td className="tnum text-right">{c.latest_year ?? "—"}</Td>
                      {metrics.map((m) => (
                        <Td key={m} className="tnum whitespace-nowrap text-right">
                          {fmtMetric(m, c.latest[m] ?? null)}
                          {c.cagr[m] != null && <span className="block text-xs text-fg-2">CAGR {fmtPct(c.cagr[m], 1, true)}</span>}
                        </Td>
                      ))}
                      <Td className="tnum text-right">{c.health_score != null ? `${c.health_score}/100` : "—"}</Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </CardContent>
          </Card>
          <ChartGrid charts={result.charts} />
        </div>
      )}
    </>
  );
}
