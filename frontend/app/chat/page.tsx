"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Bot, ChevronDown, FileText, Send, Square, User } from "lucide-react";
import { docLabel } from "@/components/common";
import { Markdown } from "@/components/markdown";
import { PlotlyChart } from "@/components/plotly-chart";
import { PageHeader } from "@/components/shell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Alert, Skeleton, Spinner } from "@/components/ui/feedback";
import { Label, Textarea } from "@/components/ui/input";
import { postSSE } from "@/lib/api";
import { useDocuments } from "@/lib/hooks";
import type { ChartSpec, ChatFinal, ChatMeta, Citation } from "@/lib/types";
import { cn, errorMessage, uid } from "@/lib/utils";

interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  streaming?: boolean;
  error?: string;
  intent?: string | null;
  trace?: string[];
  charts?: ChartSpec[];
  citations?: Citation[];
  latency?: number;
}

const SUGGESTIONS = [
  "How did revenue grow over the last five years?",
  "Compare profitability across my uploaded companies.",
  "What risks were highlighted in the latest filing?",
  "Generate a DCF valuation.",
  "Show the margin trends as a chart.",
  "Is the balance sheet healthy? Explain leverage and liquidity.",
];

function sessionId(): string {
  try {
    const existing = window.sessionStorage.getItem("afa_chat_session");
    if (existing) return existing;
    const id = uid();
    window.sessionStorage.setItem("afa_chat_session", id);
    return id;
  } catch {
    return uid();
  }
}

function CitationList({ citations, open, onToggle }: { citations: Citation[]; open: number | null; onToggle: (n: number) => void }) {
  return (
    <div className="mt-3 border-t border-border pt-3">
      <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Sources</p>
      <ul className="flex flex-col gap-1.5">
        {citations.map((c) => (
          <li key={c.n} id={`cite-${c.n}`}>
            <button
              type="button"
              onClick={() => onToggle(c.n)}
              aria-expanded={open === c.n}
              className="flex w-full items-start gap-2 rounded-lg px-2 py-1 text-left text-sm hover:bg-surface-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
            >
              <span className="mt-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded bg-primary-soft px-1 text-[11px] font-semibold text-primary">
                {c.n}
              </span>
              <span className="min-w-0 flex-1 text-fg-2 [overflow-wrap:anywhere]">
                <FileText aria-hidden className="mr-1 inline h-3.5 w-3.5" />
                {c.file_name ?? "Document"}
                {c.page != null ? ` · page ${c.page}` : ""}
              </span>
              <ChevronDown aria-hidden className={cn("mt-0.5 h-4 w-4 text-muted transition-transform", open === c.n && "rotate-180")} />
            </button>
            {open === c.n && (
              <blockquote className="ml-9 mt-1 border-l-2 border-primary pl-3 text-sm text-fg-2 [overflow-wrap:anywhere]">
                {c.cited_text || c.snippet}
              </blockquote>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

function AssistantMessage({ m }: { m: Message }) {
  const [openCite, setOpenCite] = useState<number | null>(null);
  const showCitation = (n: number) => {
    setOpenCite(n);
    document.getElementById(`cite-${n}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  };
  return (
    <div className="min-w-0 flex-1">
      <div className="mb-1 flex flex-wrap items-center gap-2">
        {m.intent && <Badge tone="info">Intent: {m.intent}</Badge>}
        {m.latency != null && <span className="text-xs text-muted">{(m.latency / 1000).toFixed(1)}s</span>}
      </div>
      {m.trace && m.trace.length > 0 && (
        <details className="mb-2 rounded-lg border border-border bg-surface-2 px-3 py-1.5 text-xs text-fg-2">
          <summary className="cursor-pointer select-none font-medium">Agent steps ({m.trace.length})</summary>
          <ol className="mt-1 list-decimal pl-5">
            {m.trace.map((t, i) => (
              <li key={i} className="py-0.5">
                {t}
              </li>
            ))}
          </ol>
        </details>
      )}
      {m.content ? (
        <Markdown onCitation={m.citations?.length ? showCitation : undefined}>{m.content}</Markdown>
      ) : (
        m.streaming && (
          <p className="flex items-center gap-2 text-sm text-fg-2">
            <Spinner label="Thinking" /> Agents are working…
          </p>
        )
      )}
      {m.error && (
        <Alert tone="bad" className="mt-2">
          {m.error}
        </Alert>
      )}
      {m.charts && m.charts.length > 0 && (
        <div className="mt-3 flex flex-col gap-3">
          {m.charts.map((c) => (
            <div key={c.id} className="rounded-lg border border-border p-1">
              <PlotlyChart figure={c.figure} />
            </div>
          ))}
        </div>
      )}
      {m.citations && m.citations.length > 0 && (
        <CitationList citations={m.citations} open={openCite} onToggle={(n) => setOpenCite((o) => (o === n ? null : n))} />
      )}
    </div>
  );
}

function ChatView() {
  const params = useSearchParams();
  const { docs } = useDocuments();
  const [scope, setScope] = useState<string[]>([]);
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const session = useRef<string>("");

  useEffect(() => {
    session.current = sessionId();
    const d = params.get("doc");
    if (d) setScope([d]);
  }, [params]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  useEffect(() => () => abortRef.current?.abort(), []);

  const ready = (docs ?? []).filter((d) => d.status === "completed");
  const toggle = (id: string) => setScope((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));

  const update = (id: string, patch: Partial<Message> | ((m: Message) => Partial<Message>)) =>
    setMessages((ms) => ms.map((m) => (m.id === id ? { ...m, ...(typeof patch === "function" ? patch(m) : patch) } : m)));

  const send = async (text: string) => {
    const query = text.trim();
    if (!query || busy) return;
    const history = messages
      .filter((m) => !m.error && m.content)
      .slice(-6)
      .map((m) => ({ role: m.role, content: m.content.replace(/\[(\d{1,2})\]/g, "") }));
    const userMsg: Message = { id: uid(), role: "user", content: query };
    const botId = uid();
    setMessages((ms) => [...ms, userMsg, { id: botId, role: "assistant", content: "", streaming: true }]);
    setInput("");
    setBusy(true);
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      for await (const evt of postSSE(
        "/chat/stream",
        { query, document_ids: scope, session_id: session.current, history },
        controller.signal,
      )) {
        if (evt.event === "meta") {
          const meta = evt.data as ChatMeta;
          update(botId, { intent: meta.intent, trace: meta.trace, charts: meta.charts });
        } else if (evt.event === "delta") {
          const t = (evt.data as { text: string }).text;
          update(botId, (m) => ({ content: m.content + t }));
        } else if (evt.event === "final") {
          const f = evt.data as ChatFinal;
          update(botId, { content: f.answer, citations: f.citations, latency: f.latency_ms, streaming: false });
        } else if (evt.event === "error") {
          update(botId, { error: (evt.data as { message: string }).message, streaming: false });
        }
      }
    } catch (e) {
      if ((e as Error).name === "AbortError") update(botId, (m) => ({ error: m.content ? undefined : "Stopped.", streaming: false }));
      else update(botId, { error: errorMessage(e), streaming: false });
    } finally {
      update(botId, { streaming: false });
      setBusy(false);
      abortRef.current = null;
    }
  };

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    send(input);
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send(input);
    }
  };

  return (
    <>
      <PageHeader
        title="Analyst Chat"
        description="Ask questions about your filings. Answers are grounded in your documents with page-level citations."
        actions={
          messages.length > 0 && (
            <Button variant="outline" size="sm" onClick={() => setMessages([])} disabled={busy}>
              New conversation
            </Button>
          )
        }
      />
      <div className="grid gap-4 lg:grid-cols-[260px_1fr]">
        <Card className="h-fit p-4">
          <fieldset>
            <legend className="mb-2 text-sm font-medium text-fg-2">Document scope</legend>
            {!docs && <Skeleton className="h-16" />}
            {docs && !ready.length && <p className="text-sm text-fg-2">No processed documents yet. Upload one on the dashboard.</p>}
            <div className="flex flex-col gap-1.5">
              {ready.map((d) => (
                <label key={d.id} className="flex cursor-pointer items-start gap-2 rounded-lg px-2 py-1.5 text-sm hover:bg-surface-2">
                  <input
                    type="checkbox"
                    className="mt-0.5 h-4 w-4 accent-[var(--primary)]"
                    checked={scope.includes(d.id)}
                    onChange={() => toggle(d.id)}
                  />
                  <span className="min-w-0 [overflow-wrap:anywhere]">{docLabel(d)}</span>
                </label>
              ))}
            </div>
            {ready.length > 0 && (
              <p className="mt-2 text-xs text-muted">{scope.length ? `${scope.length} selected` : "None selected = search all documents"}</p>
            )}
          </fieldset>
        </Card>

        <Card className="flex min-h-[60vh] min-w-0 flex-col">
          <div className="flex-1 space-y-5 overflow-y-auto p-4 sm:p-5" aria-live="polite">
            {messages.length === 0 && (
              <div className="flex flex-col items-center gap-4 py-8 text-center">
                <Bot aria-hidden className="h-10 w-10 text-muted" />
                <div>
                  <p className="font-medium text-fg">Your AI equity research analyst</p>
                  <p className="text-sm text-fg-2">Try one of these to get started:</p>
                </div>
                <div className="flex max-w-2xl flex-wrap justify-center gap-2">
                  {SUGGESTIONS.map((s) => (
                    <button
                      key={s}
                      type="button"
                      onClick={() => send(s)}
                      className="rounded-full border border-border px-3 py-1.5 text-sm text-fg-2 hover:border-primary hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                    >
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {messages.map((m) => (
              <div key={m.id} className="flex gap-3">
                <span
                  aria-hidden
                  className={cn(
                    "flex h-8 w-8 shrink-0 items-center justify-center rounded-full",
                    m.role === "user" ? "bg-surface-2 text-fg-2" : "bg-primary text-primary-fg",
                  )}
                >
                  {m.role === "user" ? <User className="h-4 w-4" /> : <Bot className="h-4 w-4" />}
                </span>
                <span className="sr-only">{m.role === "user" ? "You said:" : "Analyst:"}</span>
                {m.role === "user" ? (
                  <p className="min-w-0 flex-1 whitespace-pre-wrap pt-1 text-sm text-fg [overflow-wrap:anywhere]">{m.content}</p>
                ) : (
                  <AssistantMessage m={m} />
                )}
              </div>
            ))}
            <div ref={bottomRef} />
          </div>
          <form onSubmit={onSubmit} className="border-t border-border p-3 sm:p-4">
            <Label htmlFor="chat-input" className="sr-only">
              Ask a question
            </Label>
            <div className="flex items-end gap-2">
              <Textarea
                id="chat-input"
                rows={2}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={onKey}
                placeholder="Ask about revenue growth, risks, margins, valuation…"
                className="min-h-[44px] resize-none"
                maxLength={4000}
              />
              {busy ? (
                <Button variant="outline" size="icon" onClick={() => abortRef.current?.abort()} aria-label="Stop generating">
                  <Square aria-hidden className="h-4 w-4" />
                </Button>
              ) : (
                <Button type="submit" size="icon" disabled={!input.trim()} aria-label="Send">
                  <Send aria-hidden className="h-4 w-4" />
                </Button>
              )}
            </div>
            <p className="mt-1.5 text-xs text-muted">Enter to send · Shift+Enter for a new line · Not investment advice</p>
          </form>
        </Card>
      </div>
    </>
  );
}

export default function ChatPage() {
  return (
    <Suspense fallback={<Skeleton className="h-96" />}>
      <ChatView />
    </Suspense>
  );
}
