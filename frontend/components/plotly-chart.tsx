"use client";

import dynamic from "next/dynamic";
import { useMemo } from "react";
import type { PlotFigure } from "@/lib/types";
import { useTheme } from "@/components/theme";
import { Skeleton } from "@/components/ui/feedback";

const Plot = dynamic(
  async () => {
    const Plotly = (await import("plotly.js-dist-min")).default;
    const createPlotlyComponent = (await import("react-plotly.js/factory")).default;
    return createPlotlyComponent(Plotly);
  },
  { ssr: false, loading: () => <Skeleton className="h-[340px] w-full" /> },
);

const LIGHT_SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"];
const DARK_SERIES = ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#008300", "#9085e9", "#e66767"];
const COLOR_MAP = new Map<string, string>(LIGHT_SERIES.map((c, i) => [c, DARK_SERIES[i]]));
COLOR_MAP.set("#fcfcfb", "#1a1a19"); // marker ring = chart surface
COLOR_MAP.set("#d4d3cf", "#3a3a38"); // axis lines

const THEME = {
  light: { font: "#52514e", grid: "rgba(128,128,128,0.15)", line: "#d4d3cf", hoverBg: "#ffffff", hoverFg: "#0b0b0b" },
  dark: { font: "#c3c2b7", grid: "rgba(255,255,255,0.08)", line: "#3a3a38", hoverBg: "#232322", hoverFg: "#f0efec" },
};

function remap(value: unknown): unknown {
  if (typeof value === "string") {
    const lower = value.toLowerCase();
    if (COLOR_MAP.has(lower)) return COLOR_MAP.get(lower);
    // translucent fills derived from the first series color
    if (lower.startsWith("rgba(42,120,214,")) return value.replace(/rgba\(42,120,214,/i, "rgba(57,135,229,");
    return value;
  }
  if (Array.isArray(value)) return value.map(remap);
  if (value && typeof value === "object") {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value)) out[k] = remap(v);
    return out;
  }
  return value;
}

function themed(figure: PlotFigure, mode: "light" | "dark"): PlotFigure {
  const t = THEME[mode];
  const data = (mode === "dark" ? remap(figure.data) : figure.data) as PlotFigure["data"];
  const base = (mode === "dark" ? remap(figure.layout) : structuredClone(figure.layout)) as Record<string, unknown>;
  const layout: Record<string, unknown> = {
    ...base,
    autosize: true,
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: "rgba(0,0,0,0)",
    font: { ...((base.font as object) ?? {}), color: t.font },
    hoverlabel: { bgcolor: t.hoverBg, bordercolor: t.line, font: { color: t.hoverFg } },
  };
  delete layout.width;
  for (const key of Object.keys(layout)) {
    if (/^[xy]axis\d*$/.test(key)) {
      layout[key] = { ...(layout[key] as object), gridcolor: t.grid, linecolor: t.line, zerolinecolor: t.line };
    }
  }
  const title = layout.title as Record<string, unknown> | undefined;
  if (title) layout.title = { ...title, font: { ...((title.font as object) ?? {}), color: mode === "dark" ? "#f0efec" : "#0b0b0b" } };
  return { data, layout };
}

export function PlotlyChart({ figure, height }: { figure: PlotFigure; height?: number }) {
  const { resolved } = useTheme();
  const fig = useMemo(() => themed(figure, resolved), [figure, resolved]);
  const h = height ?? (typeof figure.layout.height === "number" ? (figure.layout.height as number) : 360);
  const title = (figure.layout.title as { text?: string } | undefined)?.text ?? "Chart";
  return (
    <figure aria-label={title} className="w-full">
      <Plot
        data={fig.data}
        layout={{ ...fig.layout, height: h }}
        config={{ displaylogo: false, responsive: true, modeBarButtonsToRemove: ["lasso2d", "select2d", "autoScale2d"] }}
        useResizeHandler
        style={{ width: "100%", height: h }}
      />
    </figure>
  );
}

export function ChartGrid({ charts }: { charts: { id: string; figure: PlotFigure }[] }) {
  if (!charts.length) return null;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {charts.map((c) => (
        <div key={c.id} className="min-w-0 rounded-xl border border-border bg-surface p-2">
          <PlotlyChart figure={c.figure} />
        </div>
      ))}
    </div>
  );
}
