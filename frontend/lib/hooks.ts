"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import type { DocumentSummary, SystemStatus } from "@/lib/types";
import { errorMessage } from "@/lib/utils";

const TERMINAL = new Set(["completed", "failed"]);

export function isProcessing(d: DocumentSummary) {
  return !TERMINAL.has(d.status);
}

/** Document list; polls every 2s while any document is still processing. */
export function useDocuments() {
  const [docs, setDocs] = useState<DocumentSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const refresh = useCallback(async () => {
    try {
      const list = await api<DocumentSummary[]>("/documents");
      setDocs(list);
      setError(null);
      return list;
    } catch (e) {
      setError(errorMessage(e));
      return null;
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    const tick = async () => {
      const list = await refresh();
      if (cancelled) return;
      if (list?.some(isProcessing)) timer.current = setTimeout(tick, 2000);
    };
    tick();
    return () => {
      cancelled = true;
      if (timer.current) clearTimeout(timer.current);
    };
  }, [refresh]);

  const refreshAndPoll = useCallback(async () => {
    if (timer.current) clearTimeout(timer.current);
    const poll = async () => {
      const list = await refresh();
      if (list?.some(isProcessing)) timer.current = setTimeout(poll, 2000);
    };
    await poll();
  }, [refresh]);

  return { docs, error, refresh: refreshAndPoll };
}

export function useSystemStatus() {
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api<SystemStatus>("/system/status")
      .then(setStatus)
      .catch((e) => setError(errorMessage(e)));
  }, []);
  return { status, error };
}
