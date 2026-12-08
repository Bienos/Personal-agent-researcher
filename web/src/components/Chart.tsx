import ReactECharts from "echarts-for-react";
import { useEffect, useState } from "react";
import { PALETTE } from "../lib/format";

function useThemeName() {
  const [t, setT] = useState(document.documentElement.dataset.theme || "dark");
  useEffect(() => {
    const o = new MutationObserver(() => setT(document.documentElement.dataset.theme || "dark"));
    o.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => o.disconnect();
  }, []);
  return t;
}

/** ECharts wrapper that applies the app's theme tokens to every chart. */
export function Chart({ option, height = 300, onEvents, ariaLabel }: { option: any; height?: number | string; onEvents?: Record<string, (p: any) => void>; ariaLabel?: string }) {
  const theme = useThemeName();
  const dark = theme === "dark";
  const ink = dark ? "#a3acba" : "#4b5563";
  const line = dark ? "#232a36" : "#e3e6eb";
  const base = {
    color: PALETTE,
    backgroundColor: "transparent",
    textStyle: { color: ink, fontFamily: "Inter, system-ui, sans-serif", fontSize: 11 },
    tooltip: { backgroundColor: dark ? "#161b24" : "#fff", borderColor: line, textStyle: { color: dark ? "#e6e9ef" : "#111827", fontSize: 12 }, confine: true },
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
      <ReactECharts option={merged} style={{ height, width: "100%" }} notMerge lazyUpdate onEvents={onEvents} opts={{ renderer: "canvas" }} />
    </div>
  );
}
