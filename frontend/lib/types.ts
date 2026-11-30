export type JsonRecord = Record<string, unknown>;

export interface PlotFigure {
  data: JsonRecord[];
  layout: JsonRecord;
}

export interface ChartSpec {
  id: string;
  figure: PlotFigure;
}

export type DocStatus = "uploaded" | "parsing" | "ocr" | "extracting" | "completed" | "failed" | string;

export interface DocumentSummary {
  id: string;
  file_name: string;
  file_type: string;
  upload_time: string;
  status: DocStatus;
  status_detail: string | null;
  company_name: string | null;
  ticker: string | null;
  currency: string | null;
  page_count: number | null;
  ocr_pages: number;
  years: number[];
  validation_score: number | null;
}

export interface Provenance {
  source: string;
  page: number | null;
  confidence: number;
}

export const METRIC_KEYS = [
  "revenue",
  "gross_profit",
  "operating_income",
  "ebitda",
  "net_income",
  "eps",
  "shares_outstanding",
  "cash",
  "debt",
  "assets",
  "liabilities",
  "equity",
  "operating_cash_flow",
  "capex",
  "free_cash_flow",
] as const;

export type MetricKey = (typeof METRIC_KEYS)[number];

export type FinancialRow = { year: number; provenance: Record<string, Provenance> } & {
  [K in MetricKey]: number | null;
};

export interface ValidationCheck {
  name: string;
  status: "pass" | "warn" | "fail";
  message: string;
  year: number | null;
  metric: string | null;
}

export interface Validation {
  score: number | null;
  summary: { pass: number; warn: number; fail: number };
  checks: ValidationCheck[];
}

export interface GrowthEntry {
  values: Record<string, number>;
  yoy: Record<string, number>;
  cagr: number | null;
  trend: string;
}

export interface Analysis {
  years: number[];
  growth: Record<string, GrowthEntry>;
  margins: Record<string, Record<string, number>>;
  ratios: Record<string, Record<string, number>>;
  margin_trends: Record<string, string>;
  headline: { growth_rate: number | null; trend: string; latest_year: number | null };
  health: { score: number | null; flags: string[] };
}

export interface ReportRef {
  id: string;
  generated_at: string;
  kind: string;
}

export interface DocumentDetail extends DocumentSummary {
  financials: FinancialRow[];
  validation: Validation | null;
  analysis: Analysis | null;
  charts: ChartSpec[];
  reports: ReportRef[];
}

export interface Report {
  id: string;
  document_id: string;
  kind: string;
  generated_at: string;
  report_text: string;
}

export interface Citation {
  n: number;
  document_id: string | null;
  file_name: string | null;
  page: number | null;
  cited_text: string;
  snippet: string;
}

export interface ChatMeta {
  intent: string | null;
  trace: string[];
  charts: ChartSpec[];
  sources: number;
}

export interface ChatFinal {
  answer: string;
  citations: Citation[];
  latency_ms: number;
}

export interface CompareCompany {
  document_id: string;
  name: string;
  currency: string | null;
  latest_year: number | null;
  latest: Record<string, number | null>;
  cagr: Record<string, number | null>;
  health_score: number | null;
}

export interface CompareResult {
  companies: CompareCompany[];
  charts: ChartSpec[];
  warnings: string[];
}

export interface Projection {
  year: number;
  revenue: number;
  growth: number;
  fcf: number;
  discount_factor: number;
  pv_fcf: number;
}

export interface DCFResult {
  company: string;
  intrinsic_value: number | null;
  current_price: number | null;
  upside: number | null;
  enterprise_value: number;
  equity_value: number;
  terminal_value: number;
  pv_terminal_value: number;
  pv_fcf_sum: number;
  terminal_value_share: number | null;
  wacc: {
    cost_of_equity: number;
    after_tax_cost_of_debt: number;
    equity_weight: number;
    debt_weight: number;
    wacc: number;
    used_discount_rate: number;
  };
  projections: Projection[];
  assumptions: Record<string, unknown> & { notes?: string[] };
  sensitivity: { discount_rates: number[]; terminal_growth_rates: number[]; intrinsic_values: (number | null)[][] };
  charts: ChartSpec[];
  narrative: string | null;
  market_error: string | null;
}

export interface CaseMemo {
  thesis: string;
  key_points: string[];
  confidence: number;
}

export interface RiskItem {
  level: "low" | "medium" | "high";
  evidence: string;
}

export interface RiskMemo {
  overall_risk: "low" | "medium" | "high";
  debt_risk: RiskItem;
  regulatory_risk: RiskItem;
  litigation_risk: RiskItem;
  other_risks: string[];
}

export interface Verdict {
  recommendation: "Strong Buy" | "Buy" | "Neutral" | "Sell" | "Strong Sell";
  confidence: number;
  rationale: string;
  decisive_factors: string[];
  key_dissent: string;
}

export interface CommitteeResult {
  document_id: string;
  company: string;
  mode: "llm" | "rule-based";
  bull: CaseMemo;
  bear: CaseMemo;
  neutral: CaseMemo;
  risk: RiskMemo;
  verdict: Verdict;
}

export interface MarketSnapshot {
  ticker: string;
  name: string | null;
  currency: string | null;
  sector: string | null;
  industry: string | null;
  price: number | null;
  previous_close: number | null;
  market_cap: number | null;
  beta: number | null;
  shares_outstanding: number | null;
  trailing_pe: number | null;
  forward_pe: number | null;
  price_to_book: number | null;
  ev_to_ebitda: number | null;
  dividend_yield: number | null;
  fifty_two_week_high: number | null;
  fifty_two_week_low: number | null;
  analyst_recommendation: string | null;
  analyst_mean_score: number | null;
  analyst_count: number | null;
  target_mean_price: number | null;
  target_high_price: number | null;
  target_low_price: number | null;
  source: string;
}

export interface MarketResult {
  ticker: string;
  snapshot: MarketSnapshot;
  performance: Record<string, number | null>;
  indicators: Record<string, number | null | string[]> & { interpretation: string[] };
  chart: PlotFigure;
  narrative: string | null;
}

export interface SystemStatus {
  llm_enabled: boolean;
  llm_model: string | null;
  vector_backend: string;
  storage_backend: string;
  ocr_engines: string[];
  market_provider: string;
  auth_mode: string;
  user: { email: string; plan: string };
}
