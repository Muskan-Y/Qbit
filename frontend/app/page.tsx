"use client";

import Link from "next/link";
import { useRef, useState, type DragEvent, type FormEvent } from "react";
import { FileText, RefreshCw, Trash2, UploadCloud } from "lucide-react";
import { DocSummaryRow } from "./dashboard-row";
import { PageHeader } from "@/components/shell";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, EmptyState, Skeleton, Spinner } from "@/components/ui/feedback";
import { Input, Label } from "@/components/ui/input";
import { Table, Th } from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import { api, uploadDocument } from "@/lib/api";
import { useDocuments, useSystemStatus } from "@/lib/hooks";
import { cn, errorMessage } from "@/lib/utils";

const ACCEPT = ".pdf,.html,.htm,.docx";

function UploadCard({ onUploaded }: { onUploaded: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [company, setCompany] = useState("");
  const [ticker, setTicker] = useState("");
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const pick = (f: File | undefined | null) => {
    setError(null);
    setNotice(null);
    if (!f) return;
    if (!/\.(pdf|html?|docx)$/i.test(f.name)) {
      setError("Unsupported file type. Upload a PDF, HTML or DOCX file.");
      return;
    }
    if (f.size > 50 * 1024 * 1024) {
      setError("File exceeds the 50 MB limit.");
      return;
    }
    setFile(f);
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    pick(e.dataTransfer.files?.[0]);
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      await uploadDocument(file, company.trim() || undefined, ticker.trim() || undefined);
      setNotice(`Uploaded ${file.name}. Processing has started.`);
      setFile(null);
      setCompany("");
      setTicker("");
      if (inputRef.current) inputRef.current.value = "";
      onUploaded();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Upload a financial report</CardTitle>
        <CardDescription>Annual reports, 10-K/10-Q filings, earnings releases or investor presentations.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={submit} className="flex flex-col gap-4">
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
            className={cn(
              "flex flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed px-4 py-8 text-center transition-colors",
              dragging ? "border-primary bg-primary-soft" : "border-border",
            )}
          >
            <UploadCloud aria-hidden className="h-8 w-8 text-muted" />
            {file ? (
              <p className="flex items-center gap-2 text-sm font-medium text-fg [overflow-wrap:anywhere]">
                <FileText aria-hidden className="h-4 w-4 shrink-0" /> {file.name}
                <span className="text-fg-2">({(file.size / 1024 / 1024).toFixed(1)} MB)</span>
              </p>
            ) : (
              <p className="text-sm text-fg-2">Drag and drop a PDF, HTML or DOCX file here</p>
            )}
            <label
              htmlFor="file-input"
              className="cursor-pointer rounded-lg border border-border bg-surface px-3 py-1.5 text-sm font-medium text-fg hover:bg-surface-2 focus-within:ring-2 focus-within:ring-primary"
            >
              Browse files
              <input
                id="file-input"
                ref={inputRef}
                type="file"
                accept={ACCEPT}
                className="sr-only"
                onChange={(e) => pick(e.target.files?.[0])}
              />
            </label>
            <p className="text-xs text-muted">Max 50 MB · scanned PDFs are OCR’d automatically</p>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="company">Company name (optional)</Label>
              <Input id="company" value={company} onChange={(e) => setCompany(e.target.value)} placeholder="e.g. Microsoft" />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="ticker">Ticker (optional)</Label>
              <Input
                id="ticker"
                value={ticker}
                onChange={(e) => setTicker(e.target.value.toUpperCase())}
                placeholder="e.g. MSFT"
                maxLength={15}
              />
            </div>
          </div>
          {error && <Alert tone="bad">{error}</Alert>}
          {notice && <Alert tone="info" title="Upload complete">{notice}</Alert>}
          <Button type="submit" disabled={!file || busy} className="self-start">
            {busy ? <Spinner label="Uploading" /> : <UploadCloud aria-hidden className="h-4 w-4" />}
            {busy ? "Uploading…" : "Upload & analyze"}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

function SystemCard() {
  const { status, error } = useSystemStatus();
  return (
    <Card>
      <CardHeader>
        <CardTitle>System status</CardTitle>
        <CardDescription>Agents and services available to this workspace.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {error && <Alert tone="bad" title="Backend unreachable">{error}</Alert>}
        {!status && !error && <Skeleton className="h-28 w-full" />}
        {status && (
          <>
            {!status.llm_enabled && (
              <Alert tone="warn" title="LLM disabled">
                Set <code>ANTHROPIC_API_KEY</code> on the backend to enable Claude-powered extraction, chat, reports and the
                investment committee. Deterministic extraction, analytics, DCF and technicals still work.
              </Alert>
            )}
            <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
              <dt className="text-fg-2">LLM</dt>
              <dd>
                {status.llm_enabled ? <Badge tone="good">On · {status.llm_model}</Badge> : <Badge tone="warn">Off</Badge>}
              </dd>
              <dt className="text-fg-2">Vector store</dt>
              <dd className="text-fg">{status.vector_backend}</dd>
              <dt className="text-fg-2">Storage</dt>
              <dd className="text-fg">{status.storage_backend}</dd>
              <dt className="text-fg-2">OCR engines</dt>
              <dd className="text-fg">{status.ocr_engines.length ? status.ocr_engines.join(", ") : "none"}</dd>
              <dt className="text-fg-2">Market data</dt>
              <dd className="text-fg">{status.market_provider}</dd>
              <dt className="text-fg-2">Signed in</dt>
              <dd className="text-fg [overflow-wrap:anywhere]">
                {status.user.email} <Badge>{status.user.plan}</Badge>
              </dd>
            </dl>
          </>
        )}
      </CardContent>
    </Card>
  );
}

export default function DashboardPage() {
  const { docs, error, refresh } = useDocuments();
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const act = async (id: string, kind: "delete" | "reprocess") => {
    if (kind === "delete" && !window.confirm("Delete this document and all its extracted data?")) return;
    setBusyId(id);
    setActionError(null);
    try {
      if (kind === "delete") await api(`/documents/${id}`, { method: "DELETE" });
      else await api(`/documents/${id}/reprocess`, { method: "POST" });
      await refresh();
    } catch (e) {
      setActionError(errorMessage(e));
    } finally {
      setBusyId(null);
    }
  };

  return (
    <>
      <PageHeader
        title="Dashboard"
        description="Upload reports, track processing and jump into analysis."
        actions={
          <Button variant="outline" size="sm" onClick={() => refresh()}>
            <RefreshCw aria-hidden className="h-4 w-4" /> Refresh
          </Button>
        }
      />
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <UploadCard onUploaded={refresh} />
        </div>
        <SystemCard />
      </div>

      <Card className="mt-6">
        <CardHeader>
          <CardTitle>Documents</CardTitle>
          <CardDescription>Status updates automatically while documents are processing.</CardDescription>
        </CardHeader>
        <CardContent>
          {error && <Alert tone="bad" className="mb-3">{error}</Alert>}
          {actionError && <Alert tone="bad" className="mb-3">{actionError}</Alert>}
          {!docs && !error && (
            <div className="flex flex-col gap-2">
              <Skeleton className="h-10" />
              <Skeleton className="h-10" />
              <Skeleton className="h-10" />
            </div>
          )}
          {docs && docs.length === 0 && (
            <EmptyState icon={<FileText className="h-8 w-8" />} title="No documents yet">
              Upload an annual report or filing above to extract financials and start asking questions.
            </EmptyState>
          )}
          {docs && docs.length > 0 && (
            <Table>
              <thead>
                <tr>
                  <Th>Document</Th>
                  <Th>Status</Th>
                  <Th className="hidden md:table-cell">Fiscal years</Th>
                  <Th className="hidden md:table-cell">Validation</Th>
                  <Th className="hidden lg:table-cell">Uploaded</Th>
                  <Th className="text-right">Actions</Th>
                </tr>
              </thead>
              <tbody>
                {docs.map((d) => (
                  <DocSummaryRow
                    key={d.id}
                    doc={d}
                    busy={busyId === d.id}
                    onDelete={() => act(d.id, "delete")}
                    onReprocess={() => act(d.id, "reprocess")}
                  />
                ))}
              </tbody>
            </Table>
          )}
        </CardContent>
      </Card>
      <p className="mt-4 text-xs text-muted">
        Tip: open a completed document for KPIs, charts and reports, or go to{" "}
        <Link href="/chat" className="text-primary underline">
          Analyst Chat
        </Link>{" "}
        to ask questions across documents. <Trash2 aria-hidden className="inline h-3 w-3" /> deletes a document and its index.
      </p>
    </>
  );
}
