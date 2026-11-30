export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");
const BASE = `${API_URL}/api/v1`;

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function token(): string | null {
  try {
    return window.localStorage.getItem("afa_token");
  } catch {
    return null;
  }
}

function headers(extra?: HeadersInit): Headers {
  const h = new Headers(extra);
  const t = typeof window !== "undefined" ? token() : null;
  if (t) h.set("Authorization", `Bearer ${t}`);
  return h;
}

async function errorFrom(res: Response): Promise<ApiError> {
  let message = `${res.status} ${res.statusText}`;
  try {
    const body = await res.json();
    const detail = body?.detail;
    if (typeof detail === "string") message = detail;
    else if (Array.isArray(detail))
      message = detail
        .map((d: { loc?: unknown[]; msg?: string }) => `${(d.loc ?? []).slice(1).join(".")}: ${d.msg}`)
        .join("; ");
  } catch {
    /* non-JSON error body */
  }
  return new ApiError(res.status, message);
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, ...rest } = init;
  const h = headers(rest.headers);
  if (json !== undefined) h.set("Content-Type", "application/json");
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { ...rest, headers: h, body: json !== undefined ? JSON.stringify(json) : rest.body });
  } catch {
    throw new ApiError(0, `Cannot reach the API at ${API_URL}. Is the backend running?`);
  }
  if (!res.ok) throw await errorFrom(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export async function uploadDocument(file: File, companyName?: string, ticker?: string) {
  const form = new FormData();
  form.append("file", file);
  if (companyName) form.append("company_name", companyName);
  if (ticker) form.append("ticker", ticker);
  return api<{ document_id: string; status: string }>("/documents/upload", { method: "POST", body: form });
}

export interface SSEMessage {
  event: string;
  data: unknown;
}

/** POST a JSON body and yield parsed server-sent events. */
export async function* postSSE(path: string, body: unknown, signal?: AbortSignal): AsyncGenerator<SSEMessage> {
  const h = headers({ "Content-Type": "application/json", Accept: "text/event-stream" });
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { method: "POST", headers: h, body: JSON.stringify(body), signal });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(0, `Cannot reach the API at ${API_URL}. Is the backend running?`);
  }
  if (!res.ok || !res.body) throw await errorFrom(res);

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    let idx: number;
    while ((idx = buffer.indexOf("\n\n")) !== -1) {
      const raw = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      let event = "message";
      const dataLines: string[] = [];
      for (const line of raw.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
      }
      if (!dataLines.length) continue;
      const text = dataLines.join("\n");
      let data: unknown = text;
      try {
        data = JSON.parse(text);
      } catch {
        /* plain text payload */
      }
      yield { event, data };
    }
  }
}
