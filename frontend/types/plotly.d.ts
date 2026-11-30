declare module "plotly.js-dist-min" {
  const Plotly: unknown;
  export default Plotly;
}

declare module "react-plotly.js/factory" {
  import type { ComponentType, CSSProperties } from "react";
  import type { PlotFigure } from "@/lib/types";

  export interface PlotProps {
    data: PlotFigure["data"];
    layout: PlotFigure["layout"];
    config?: Record<string, unknown>;
    style?: CSSProperties;
    className?: string;
    useResizeHandler?: boolean;
  }

  const createPlotlyComponent: (plotly: unknown) => ComponentType<PlotProps>;
  export default createPlotlyComponent;
}
