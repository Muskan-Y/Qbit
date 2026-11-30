export const METRIC_LABELS: Record<string, string> = {
  revenue: "Revenue",
  gross_profit: "Gross Profit",
  operating_income: "Operating Income",
  ebitda: "EBITDA",
  net_income: "Net Income",
  eps: "EPS (Diluted)",
  shares_outstanding: "Diluted Shares",
  cash: "Cash & Equivalents",
  debt: "Total Debt",
  assets: "Total Assets",
  liabilities: "Total Liabilities",
  equity: "Shareholders' Equity",
  operating_cash_flow: "Operating Cash Flow",
  capex: "Capital Expenditures",
  free_cash_flow: "Free Cash Flow",
  gross_margin: "Gross Margin",
  operating_margin: "Operating Margin",
  ebitda_margin: "EBITDA Margin",
  net_margin: "Net Margin",
  fcf_margin: "FCF Margin",
};

export const RATIO_METRICS = new Set(["gross_margin", "operating_margin", "ebitda_margin", "net_margin", "fcf_margin"]);

export function label(metric: string): string {
  return METRIC_LABELS[metric] ?? metric.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export function fmtCompact(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  const sign = v < 0 ? "-" : "";
  const a = Math.abs(v);
  const units: [number, string][] = [
    [1e12, "T"],
    [1e9, "B"],
    [1e6, "M"],
    [1e3, "K"],
  ];
  for (const [f, s] of units) if (a >= f) return `${sign}${(a / f).toFixed(digits)}${s}`;
  return `${sign}${a.toFixed(digits)}`;
}

export function fmtMetric(metric: string, v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  if (metric === "eps") return v.toFixed(2);
  if (RATIO_METRICS.has(metric)) return `${v.toFixed(1)}%`;
  return fmtCompact(v);
}

export function fmtPct(v: number | null | undefined, digits = 1, signed = false): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return `${signed && v > 0 ? "+" : ""}${v.toFixed(digits)}%`;
}

/** Decimal ratio (0.083) to percent string. */
export function fmtRate(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return `${(v * 100).toFixed(digits)}%`;
}

export function fmtNum(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return v.toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function fmtDate(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
