"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { Scale, ShieldAlert, TrendingDown, TrendingUp, Users } from "lucide-react";
import { DocSelect, Disclaimer } from "@/components/common";
import { PageHeader } from "@/components/shell";
import { Badge, type BadgeTone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, EmptyState, Skeleton, Spinner } from "@/components/ui/feedback";
import { api } from "@/lib/api";
import { useDocuments } from "@/lib/hooks";
import type { CaseMemo, CommitteeResult, RiskItem } from "@/lib/types";
import { errorMessage } from "@/lib/utils";

const REC_TONE: Record<string, BadgeTone> = {
  "Strong Buy": "good",
  Buy: "good",
  Neutral: "neutral",
  Sell: "bad",
  "Strong Sell": "bad",
};
const LEVEL_TONE: Record<string, BadgeTone> = { low: "good", medium: "warn", high: "bad" };

function Meter({ value, label }: { value: number; label: string }) {
  const v = Math.max(0, Math.min(100, value));
  return (
    <div>
      <div className="mb-1 flex justify-between text-xs text-fg-2">
        <span>{label}</span>
        <span className="tnum font-medium text-fg">{v}/100</span>
      </div>
      <div role="meter" aria-label={label} aria-valuenow={v} aria-valuemin={0} aria-valuemax={100} className="h-2 rounded-full bg-surface-2">
        <div className="h-2 rounded-full bg-primary" style={{ width: `${v}%` }} />
      </div>
    </div>
  );
}

function MemoCard({ title, Icon, memo }: { title: string; Icon: typeof TrendingUp; memo: CaseMemo }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Icon aria-hidden className="h-4 w-4 text-fg-2" /> {title}
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <p className="text-sm text-fg">{memo.thesis}</p>
        {memo.key_points.length > 0 && (
          <ul className="list-disc space-y-1 pl-5 text-sm text-fg-2">
            {memo.key_points.map((p, i) => (
              <li key={i}>{p}</li>
            ))}
          </ul>
        )}
        <Meter value={memo.confidence} label="Confidence" />
      </CardContent>
    </Card>
  );
}

function RiskRow({ name, item }: { name: string; item: RiskItem }) {
  return (
    <li className="flex flex-col gap-1 py-2 sm:flex-row sm:items-start sm:gap-3">
      <span className="w-32 shrink-0 text-sm font-medium text-fg">{name}</span>
      <Badge tone={LEVEL_TONE[item.level] ?? "neutral"} className="self-start capitalize">
        {item.level}
      </Badge>
      <span className="min-w-0 flex-1 text-sm text-fg-2">{item.evidence}</span>
    </li>
  );
}

function CommitteeView() {
  const params = useSearchParams();
  const { docs } = useDocuments();
  const [docId, setDocId] = useState("");
  const [result, setResult] = useState<CommitteeResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    const d = params.get("doc");
    if (d) setDocId(d);
  }, [params]);

  useEffect(() => () => {
    if (timer.current) clearInterval(timer.current);
  }, []);

  const run = async () => {
    setBusy(true);
    setError(null);
    setResult(null);
    setElapsed(0);
    const start = Date.now();
    timer.current = setInterval(() => setElapsed(Math.round((Date.now() - start) / 1000)), 1000);
    try {
      setResult(await api<CommitteeResult>("/committee", { method: "POST", json: { document_id: docId } }));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      if (timer.current) clearInterval(timer.current);
      setBusy(false);
    }
  };

  const stage = elapsed < 5 ? 0 : elapsed < 45 ? 1 : 2;
  const stages = ["Assembling evidence pack", "Bull, bear, neutral and risk agents deliberating in parallel", "Committee chair weighing the arguments"];

  return (
    <>
      <PageHeader
        title="Investment Committee"
        description="Bull, bear, neutral and risk agents debate the evidence; a judge agent issues the committee view."
      />
      <Card>
        <CardContent className="flex flex-col gap-4 pt-5 sm:flex-row sm:items-end">
          <div className="min-w-0 flex-1 sm:max-w-md">
            {docs ? <DocSelect id="committee-doc" docs={docs} value={docId} onChange={setDocId} /> : <Skeleton className="h-16" />}
          </div>
          <Button onClick={run} disabled={!docId || busy}>
            {busy ? <Spinner /> : <Users aria-hidden className="h-4 w-4" />}
            {busy ? "Committee in session…" : "Convene committee"}
          </Button>
        </CardContent>
      </Card>

      {error && (
        <Alert tone="bad" className="mt-6">
          {error}
        </Alert>
      )}

      {busy && (
        <Card className="mt-6">
          <CardContent className="pt-5">
            <p className="mb-3 text-sm text-fg-2">This usually takes 30–90 seconds. Elapsed: {elapsed}s</p>
            <ol className="flex flex-col gap-2">
              {stages.map((s, i) => (
                <li key={s} className="flex items-center gap-2 text-sm">
                  {i < stage ? (
                    <Badge tone="good">Done</Badge>
                  ) : i === stage ? (
                    <Badge tone="info">
                      <Spinner className="h-3 w-3" /> Running
                    </Badge>
                  ) : (
                    <Badge>Pending</Badge>
                  )}
                  <span className={i <= stage ? "text-fg" : "text-muted"}>{s}</span>
                </li>
              ))}
            </ol>
          </CardContent>
        </Card>
      )}

      {!result && !busy && !error && (
        <div className="mt-6">
          <EmptyState icon={<Users className="h-8 w-8" />} title="No committee review yet">
            Select a processed document and convene the committee.
          </EmptyState>
        </div>
      )}

      {result && (
        <div className="mt-6 flex flex-col gap-6">
          {result.mode === "rule-based" && (
            <Alert tone="warn" title="Rule-based mode">
              Claude is not configured, so this verdict comes from a heuristic on extracted financials only. Set ANTHROPIC_API_KEY for
              the full multi-agent debate.
            </Alert>
          )}
          <Card className="border-primary">
            <CardHeader>
              <CardDescription>Committee verdict · {result.company}</CardDescription>
              <div className="flex flex-wrap items-center gap-3">
                <Scale aria-hidden className="h-6 w-6 text-primary" />
                <span className="text-2xl font-semibold text-fg">{result.verdict.recommendation}</span>
                <Badge tone={REC_TONE[result.verdict.recommendation] ?? "neutral"}>{result.mode === "llm" ? "Multi-agent" : "Rule-based"}</Badge>
              </div>
            </CardHeader>
            <CardContent className="flex flex-col gap-4">
              <Meter value={result.verdict.confidence} label="Committee confidence" />
              <p className="text-sm text-fg">{result.verdict.rationale}</p>
              {result.verdict.decisive_factors.length > 0 && (
                <div>
                  <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">Decisive factors</p>
                  <ul className="list-disc space-y-1 pl-5 text-sm text-fg-2">
                    {result.verdict.decisive_factors.map((f, i) => (
                      <li key={i}>{f}</li>
                    ))}
                  </ul>
                </div>
              )}
              {result.verdict.key_dissent && (
                <p className="text-sm text-fg-2">
                  <span className="font-medium text-fg">Key dissent: </span>
                  {result.verdict.key_dissent}
                </p>
              )}
            </CardContent>
          </Card>

          <div className="grid gap-4 lg:grid-cols-3">
            <MemoCard title="Bull case" Icon={TrendingUp} memo={result.bull} />
            <MemoCard title="Bear case" Icon={TrendingDown} memo={result.bear} />
            <MemoCard title="Neutral view" Icon={Scale} memo={result.neutral} />
          </div>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <ShieldAlert aria-hidden className="h-4 w-4 text-fg-2" /> Risk assessment
                <Badge tone={LEVEL_TONE[result.risk.overall_risk] ?? "neutral"} className="capitalize">
                  Overall: {result.risk.overall_risk}
                </Badge>
              </CardTitle>
            </CardHeader>
            <CardContent>
              <ul className="divide-y divide-border">
                <RiskRow name="Debt" item={result.risk.debt_risk} />
                <RiskRow name="Regulatory" item={result.risk.regulatory_risk} />
                <RiskRow name="Litigation" item={result.risk.litigation_risk} />
              </ul>
              {result.risk.other_risks.length > 0 && (
                <>
                  <p className="mb-1 mt-4 text-xs font-semibold uppercase tracking-wide text-muted">Other risks</p>
                  <ul className="list-disc space-y-1 pl-5 text-sm text-fg-2">
                    {result.risk.other_risks.map((r, i) => (
                      <li key={i}>{r}</li>
                    ))}
                  </ul>
                </>
              )}
            </CardContent>
          </Card>
          <Disclaimer />
        </div>
      )}
    </>
  );
}

export default function CommitteePage() {
  return (
    <Suspense fallback={<Skeleton className="h-96" />}>
      <CommitteeView />
    </Suspense>
  );
}
