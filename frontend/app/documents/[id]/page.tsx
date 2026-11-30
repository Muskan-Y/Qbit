"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { ArrowLeft, Calculator, FileText, MessageSquare, Sparkles, Users } from "lucide-react";
import { CheckIcon, Disclaimer, Kpi, StatusBadge } from "@/components/common";
import { Markdown } from "@/components/markdown";
import { ChartGrid } from "@/components/plotly-chart";
import { PageHeader } from "@/components/shell";
import { Badge } from "@/components/ui/badge";
import { Button, buttonClass } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, EmptyState, Skeleton, Spinner } from "@/components/ui/feedback";
import { Table, Td, Th } from "@/components/ui/table";
import { ApiError, api } from "@/lib/api";
import { fmtCompact, fmtDate, fmtMetric, fmtPct, label } from "@/lib/format";
import type { DocumentDetail, MetricKey, Report } from "@/lib/types";
import { errorMessage } from "@/lib/utils";

const TABLE_METRICS: MetricKey[] = [
  "revenue",
  "gross_profit",
  "operating_income",
  "ebitda",
  "net_income",
  "eps",
  "shares_outstanding",
  "operating_cash_flow",
  "capex",
  "free_cash_flow",
  "cash",
  "debt",
  "assets",
  "liabilities",
  "equity",
];

function FinancialsTable({ doc }: { doc: DocumentDetail }) {
  const rows = [...doc.financials].sort((a, b) => a.year - b.year);
  const metrics = TABLE_METRICS.filter((m) => rows.some((r) => r[m] !== null));
  if (!rows.length) {
    return (
      <EmptyState title="No financial statements extracted">
        The document may not contain statement tables, or the text layer was unreadable. Try reprocessing with the LLM
        enabled.
      </EmptyState>
    );
  }
  return (
    <Table>
      <caption className="sr-only">Extracted financials by fiscal year</caption>
      <thead>
        <tr>
          <Th>Metric</Th>
          {rows.map((r) => (
            <Th key={r.year} className="text-right">
              FY{r.year}
            </Th>
          ))}
        </tr>
      </thead>
      <tbody>
        {metrics.map((m) => (
          <tr key={m} className="hover:bg-surface-2">
            <Td className="whitespace-nowrap font-medium">{label(m)}</Td>
            {rows.map((r) => {
              const p = r.provenance?.[m];
              const title = p
                ? `Source: ${p.source}${p.page ? `, page ${p.page}` : ""} · confidence ${(p.confidence * 100).toFixed(0)}%`
                : undefined;
              return (
                <Td key={r.year} className="tnum whitespace-nowrap text-right" title={title}>
                  {fmtMetric(m, r[m])}
                  {p && p.confidence < 0.7 && (
                    <span className="ml-1 text-warn" aria-label="low confidence">
                      *
                    </span>
                  )}
                </Td>
              );
            })}
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

function ReportsSection({ doc }: { doc: DocumentDetail }) {
  const [reports, setReports] = useState<Report[] | null>(null);
  const [active, setActive] = useState<Report | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ msg: string; quota: boolean } | null>(null);

  const load = useCallback(async () => {
    try {
      const list = await api<Report[]>(`/reports?document_id=${doc.id}`);
      setReports(list);
      setActive((cur) => cur ?? list[0] ?? null);
    } catch (e) {
      setError({ msg: errorMessage(e), quota: false });
    }
  }, [doc.id]);

  useEffect(() => {
    load();
  }, [load]);

  const generate = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ report_id: string; report_text: string; generated_at: string }>("/report", {
        method: "POST",
        json: { document_id: doc.id },
      });
      const rep: Report = { id: r.report_id, document_id: doc.id, kind: "research", generated_at: r.generated_at, report_text: r.report_text };
      setReports((cur) => [rep, ...(cur ?? [])]);
      setActive(rep);
    } catch (e) {
      setError({ msg: errorMessage(e), quota: e instanceof ApiError && e.status === 402 });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card>
      <CardHeader className="sm:flex-row sm:items-start sm:justify-between">
        <div>
          <CardTitle>Research report</CardTitle>
          <CardDescription>Executive summary, financial performance, SWOT and key risks.</CardDescription>
        </div>
        <Button onClick={generate} disabled={busy}>
          {busy ? <Spinner label="Generating report" /> : <Sparkles aria-hidden className="h-4 w-4" />}
          {busy ? "Generating… (up to a minute)" : "Generate report"}
        </Button>
      </CardHeader>
      <CardContent>
        {error && (
          <Alert tone={error.quota ? "warn" : "bad"} title={error.quota ? "Plan limit reached" : "Report failed"} className="mb-4">
            {error.msg}
          </Alert>
        )}
        {reports && reports.length > 1 && (
          <div className="mb-4 flex flex-wrap gap-2" role="tablist" aria-label="Past reports">
            {reports.map((r) => (
              <button
                key={r.id}
                role="tab"
                aria-selected={active?.id === r.id}
                onClick={() => setActive(r)}
                className={`rounded-full border px-3 py-1 text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary ${
                  active?.id === r.id ? "border-primary bg-primary-soft text-primary" : "border-border text-fg-2 hover:text-fg"
                }`}
              >
                {fmtDate(r.generated_at)}
              </button>
            ))}
          </div>
        )}
        {!reports && !error && <Skeleton className="h-24" />}
        {reports && !active && !busy && (
          <EmptyState icon={<FileText className="h-7 w-7" />} title="No reports yet">
            Generate an institutional-style research summary grounded in this document.
          </EmptyState>
        )}
        {active && <Markdown>{active.report_text}</Markdown>}
      </CardContent>
    </Card>
  );
}

export default function DocumentPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const [doc, setDoc] = useState<DocumentDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const load = async () => {
      try {
        const d = await api<DocumentDetail>(`/documents/${id}`);
        if (cancelled) return;
        setDoc(d);
        setError(null);
        if (d.status !== "completed" && d.status !== "failed") timer = setTimeout(load, 2000);
      } catch (e) {
        if (!cancelled) setError(errorMessage(e));
      }
    };
    load();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [id]);

  if (error)
    return (
      <>
        <BackLink />
        <Alert tone="bad" title="Could not load document">
          {error}
        </Alert>
      </>
    );
  if (!doc)
    return (
      <div className="flex flex-col gap-4">
        <Skeleton className="h-10 w-1/2" />
        <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
          {Array.from({ length: 5 }).map((_, i) => (
            <Skeleton key={i} className="h-24" />
          ))}
        </div>
        <Skeleton className="h-72" />
      </div>
    );

  const rows = [...doc.financials].sort((a, b) => a.year - b.year);
  const latest = rows[rows.length - 1];
  const a = doc.analysis;
  const revGrowth = a?.growth?.revenue;
  const latestMargins = latest && a?.margins ? a.margins[String(latest.year)] : undefined;
  const health = a?.health?.score ?? null;
  const v = doc.validation;
  const name = doc.company_name || doc.file_name;

  return (
    <>
      <BackLink />
      <PageHeader
        title={
          <span className="flex flex-wrap items-center gap-2">
            {name}
            {doc.ticker && <Badge tone="info">{doc.ticker}</Badge>}
            <StatusBadge status={doc.status} />
          </span>
        }
        description={[
          doc.file_name,
          doc.currency && `Currency ${doc.currency}`,
          doc.page_count && `${doc.page_count} pages`,
          doc.ocr_pages ? `${doc.ocr_pages} OCR pages` : null,
        ]
          .filter(Boolean)
          .join(" · ")}
        actions={
          doc.status === "completed" && (
            <>
              <Link href={`/chat?doc=${doc.id}`} className={buttonClass("outline", "sm")}>
                <MessageSquare aria-hidden className="h-4 w-4" /> Ask questions
              </Link>
              <Link href={`/valuation?doc=${doc.id}`} className={buttonClass("outline", "sm")}>
                <Calculator aria-hidden className="h-4 w-4" /> DCF
              </Link>
              <Link href={`/committee?doc=${doc.id}`} className={buttonClass("outline", "sm")}>
                <Users aria-hidden className="h-4 w-4" /> Committee
              </Link>
            </>
          )
        }
      />

      {doc.status === "failed" && (
        <Alert tone="bad" title="Processing failed" className="mb-6">
          {doc.status_detail}
        </Alert>
      )}
      {doc.status !== "completed" && doc.status !== "failed" && (
        <Alert tone="info" title="Processing" className="mb-6">
          The agents are parsing and extracting this document. This page refreshes automatically.
        </Alert>
      )}

      {doc.status === "completed" && (
        <div className="flex flex-col gap-6">
          <section aria-label="Key metrics" className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
            <Kpi label={`Revenue${latest ? ` FY${latest.year}` : ""}`} value={fmtCompact(latest?.revenue ?? null)} sub={doc.currency ?? undefined} />
            <Kpi
              label="Revenue CAGR"
              value={fmtPct(revGrowth?.cagr ?? null)}
              sub={revGrowth ? `Trend: ${revGrowth.trend}` : undefined}
              tone={revGrowth?.trend === "positive" ? "good" : revGrowth?.trend === "negative" ? "bad" : undefined}
            />
            <Kpi label="Net margin" value={fmtPct(latestMargins?.net_margin ?? null)} sub={a?.margin_trends?.net_margin ? `Margin ${a.margin_trends.net_margin}` : undefined} />
            <Kpi
              label="Health score"
              value={health != null ? `${health}/100` : "—"}
              sub={a?.health?.flags?.length ? a.health.flags[0] : health != null ? "No major flags" : undefined}
              tone={a?.health?.flags?.length ? "warn" : undefined}
            />
            <Kpi
              label="Validation"
              value={v?.score != null ? `${v.score}/100` : "—"}
              sub={v ? `${v.summary.pass} pass · ${v.summary.warn} warn · ${v.summary.fail} fail` : undefined}
              tone={v && v.summary.fail ? "bad" : v && v.summary.warn ? "warn" : "good"}
            />
          </section>

          <Card>
            <CardHeader>
              <CardTitle>Extracted financials</CardTitle>
              <CardDescription>
                Hover a value to see its source, page and confidence. <span className="text-warn">*</span> marks low-confidence values.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <FinancialsTable doc={doc} />
            </CardContent>
          </Card>

          {doc.charts.length > 0 && (
            <section aria-label="Charts">
              <h2 className="mb-3 text-base font-semibold text-fg">Trends</h2>
              <ChartGrid charts={doc.charts} />
            </section>
          )}

          <Card>
            <CardHeader>
              <CardTitle>Validation checks</CardTitle>
              <CardDescription>Accounting identities, sanity bounds and cross-source agreement.</CardDescription>
            </CardHeader>
            <CardContent>
              {!v || !v.checks.length ? (
                <p className="text-sm text-fg-2">No checks could be run on the extracted data.</p>
              ) : (
                <ul className="flex flex-col divide-y divide-border">
                  {[...v.checks]
                    .sort((x, y) => ["fail", "warn", "pass"].indexOf(x.status) - ["fail", "warn", "pass"].indexOf(y.status))
                    .map((c, i) => (
                      <li key={i} className="flex items-start gap-3 py-2 text-sm">
                        <CheckIcon status={c.status} />
                        <span className="w-12 shrink-0 text-xs font-semibold uppercase text-fg-2">{c.status}</span>
                        <span className="min-w-0 flex-1 text-fg">
                          {c.message}
                          <span className="ml-2 text-xs text-muted">
                            {c.name.replace(/_/g, " ")}
                            {c.year ? ` · FY${c.year}` : ""}
                          </span>
                        </span>
                      </li>
                    ))}
                </ul>
              )}
            </CardContent>
          </Card>

          <ReportsSection doc={doc} />
          <Disclaimer />
        </div>
      )}
    </>
  );
}

function BackLink() {
  return (
    <Link href="/" className="mb-4 inline-flex items-center gap-1 text-sm text-fg-2 hover:text-fg">
      <ArrowLeft aria-hidden className="h-4 w-4" /> Back to dashboard
    </Link>
  );
}
