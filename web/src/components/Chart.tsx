import ReactEChartsCore from "echarts-for-react/lib/core";
import { BarChart, GraphChart, HeatmapChart, LineChart, PieChart, RadarChart, ScatterChart } from "echarts/charts";
import {
  AriaComponent, DatasetComponent, GridComponent, LegendComponent, MarkLineComponent, RadarComponent, TitleComponent,
  TooltipComponent, VisualMapComponent,
} from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useMemo, useState } from "react";

// Tree-shaken registry: only the series and components the workspaces use (keeps the chart chunk small).
// Adding a new series type or component to any chart requires registering it here.
echarts.use([BarChart, LineChart, PieChart, ScatterChart, HeatmapChart, GraphChart, RadarChart, GridComponent, TooltipComponent,
  LegendComponent, TitleComponent, VisualMapComponent, DatasetComponent, MarkLineComponent, RadarComponent, AriaComponent, CanvasRenderer]);

export function useThemeName() {
  const [t, setT] = useState(document.documentElement.dataset.theme || "dark");
  useEffect(() => {
    const o = new MutationObserver(() => setT(document.documentElement.dataset.theme || "dark"));
    o.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => o.disconnect();
  }, []);
  return t;
}

/** The app's tokens as real colours: a canvas cannot read CSS variables. Re-read on every theme change. */
function tokens() {
  const cs = getComputedStyle(document.documentElement);
  const v = (n: string) => cs.getPropertyValue(n).trim();
  return { ink: v("--ink"), dim: v("--dim"), faint: v("--faint"), line: v("--line"), panel: v("--panel"), viz: v("--viz"), soft: v("--viz-soft"), neg: v("--viz-neg"), gray: v("--viz-gray") };
}

/** ECharts wrapper that applies the app's theme tokens to every chart. One blue first, then soft blue, gray and red:
 *  a chart that needs more than four series should be split instead. */
export function Chart({ option, height = 300, onEvents, ariaLabel }: { option: any; height?: number | string; onEvents?: Record<string, (p: any) => void>; ariaLabel?: string }) {
  const theme = useThemeName();
  const t = useMemo(() => tokens(), [theme]); // eslint-disable-line react-hooks/exhaustive-deps
  const { dim: ink, line } = t;
  const base = {
    color: [t.viz, t.gray, t.soft, t.neg],
    backgroundColor: "transparent",
    textStyle: { color: ink, fontFamily: "Inter, system-ui, sans-serif", fontSize: 11 },
    tooltip: { backgroundColor: t.panel, borderColor: line, textStyle: { color: t.ink, fontSize: 12 }, confine: true },
    legend: { textStyle: { color: ink }, type: "scroll" },
    grid: { left: 8, right: 16, top: 28, bottom: 8, containLabel: true },
    aria: { enabled: true, label: { description: ariaLabel } },
  };
  const axisStyle = { axisLine: { lineStyle: { color: line } }, splitLine: { lineStyle: { color: line } }, axisLabel: { color: ink } };
  const merged = { ...base, ...option };
  for (const k of ["xAxis", "yAxis"]) {
    if (merged[k]) merged[k] = Array.isArray(merged[k]) ? merged[k].map((a: any) => ({ ...axisStyle, ...a })) : { ...axisStyle, ...merged[k] };
  }
  if (option.tooltip) merged.tooltip = { ...base.tooltip, ...option.tooltip };
  if (option.grid) merged.grid = { ...base.grid, ...option.grid };
  const withInk = (o: any) => ({ ...o, textStyle: { color: ink, ...(o?.textStyle ?? {}) } });
  if (option.legend) merged.legend = Array.isArray(option.legend) ? option.legend.map((l: any) => withInk({ ...base.legend, ...l })) : withInk({ ...base.legend, ...option.legend });
  if (option.visualMap) merged.visualMap = Array.isArray(option.visualMap) ? option.visualMap.map(withInk) : withInk(option.visualMap);
  return (
    <div role="img" aria-label={ariaLabel}>
      <ReactEChartsCore echarts={echarts} option={merged} style={{ height, width: "100%" }} notMerge lazyUpdate onEvents={onEvents} opts={{ renderer: "canvas" }} />
    </div>
  );
}

/** Colours a chart option can use for graph nodes and the like (a canvas needs the resolved value). */
export const chartTokens = tokens;
