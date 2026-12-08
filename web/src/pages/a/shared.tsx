import clsx from "clsx";
import type { ReactNode } from "react";
import { DOMAIN_LABEL } from "../../lib/format";

/** "product:xyz" -> "xyz" */
export const slugOf = (id?: string | null) => (id ?? "").replace(/^product:/, "");

export const SIGNAL_COLOR: Record<string, string> = {
  commoditising: "#16a34a",
  contested: "#d97706",
  differentiating: "#7c3aed",
};

export const POLARITY_COLOR = { negative: "#ef4444", mixed: "#f59e0b", positive: "#22c55e" };

/** Small labelled form control wrapper. */
export function Field({ label, children, hint, className }: { label: ReactNode; children: ReactNode; hint?: ReactNode; className?: string }) {
  return (
    <label className={clsx("flex flex-col gap-1 text-[11.5px] text-faint", className)}>
      <span className="uppercase tracking-wide">{label}</span>
      {children}
      {hint && <span className="text-[11px] text-faint normal-case">{hint}</span>}
    </label>
  );
}

/** Dense table wrapper with horizontal scrolling on small screens. */
export function Table({ head, children, className }: { head: ReactNode[]; children: ReactNode; className?: string }) {
  return (
    <div className={clsx("overflow-x-auto scroll-thin", className)}>
      <table className="w-full text-[12.5px] border-collapse">
        <thead>
          <tr className="text-left text-faint text-[11px] uppercase tracking-wide border-b border-line">
            {head.map((h, i) => <th key={i} className="py-1.5 px-2 font-medium whitespace-nowrap">{h}</th>)}
          </tr>
        </thead>
        <tbody className="[&>tr]:border-b [&>tr]:border-line [&>tr:last-child]:border-0 [&_td]:py-1.5 [&_td]:px-2 [&_td]:align-top">{children}</tbody>
      </table>
    </div>
  );
}

/** ECharts option: products × weeks heatmap. */
export function heatmapOption(hm: { weeks: string[]; rows: { product: string; counts: number[] }[] }) {
  const rows = [...hm.rows].reverse();
  const data: [number, number, number][] = [];
  let max = 1;
  rows.forEach((r, y) => r.counts.forEach((c, x) => { data.push([x, y, c || 0]); max = Math.max(max, c || 0); }));
  return {
    tooltip: { formatter: (p: any) => `${rows[p.value[1]].product}<br/>week of ${hm.weeks[p.value[0]]}: <b>${p.value[2]}</b> events` },
    grid: { left: 8, right: 16, top: 8, bottom: 48, containLabel: true },
    xAxis: { type: "category", data: hm.weeks.map((w) => w.slice(5)), splitArea: { show: false }, axisLabel: { fontSize: 10 } },
    yAxis: { type: "category", data: rows.map((r) => r.product), axisLabel: { fontSize: 10, width: 120, overflow: "truncate" } },
    visualMap: { min: 0, max, calculable: false, orient: "horizontal", left: "center", bottom: 0, itemHeight: 120, itemWidth: 10,
      inRange: { color: ["rgba(56,189,248,0.05)", "#38bdf8", "#a78bfa"] }, textStyle: { fontSize: 10 } },
    series: [{ type: "heatmap", data, itemStyle: { borderColor: "rgba(0,0,0,0.15)", borderWidth: 1 }, emphasis: { itemStyle: { borderColor: "#fff" } } }],
  };
}

/** ECharts option: capability convergence (share of profiled products supporting a domain). */
export function convergenceOption(conv: { domain: string; share: number; supported: number; partial_or_limited: number; profiled: number; signal: string }[]) {
  const rows = [...conv].sort((a, b) => a.share - b.share);
  return {
    tooltip: {
      trigger: "axis", axisPointer: { type: "shadow" },
      formatter: (ps: any) => {
        const r = rows[ps[0].dataIndex];
        return `<b>${DOMAIN_LABEL[r.domain] ?? r.domain}</b><br/>${r.supported}/${r.profiled} supported (${(r.share * 100).toFixed(0)}%)<br/>${r.partial_or_limited} partial/limited<br/>signal: <b>${r.signal}</b>`;
      },
    },
    grid: { left: 8, right: 40, top: 8, bottom: 8, containLabel: true },
    xAxis: { type: "value", max: 1, axisLabel: { formatter: (v: number) => `${Math.round(v * 100)}%` } },
    yAxis: { type: "category", data: rows.map((r) => DOMAIN_LABEL[r.domain] ?? r.domain), axisLabel: { fontSize: 10.5 } },
    series: [{
      type: "bar", barMaxWidth: 14,
      data: rows.map((r) => ({ value: r.share, itemStyle: { color: SIGNAL_COLOR[r.signal] ?? "#64748b", borderRadius: [0, 3, 3, 0] } })),
      label: { show: true, position: "right", fontSize: 10, textBorderWidth: 0, formatter: (p: any) => rows[p.dataIndex].signal.slice(0, 5) + "." },
      markLine: { silent: true, symbol: "none", lineStyle: { type: "dashed", color: "#94a3b8" }, label: { fontSize: 9, formatter: "{b}" },
        data: [{ xAxis: 0.25, name: "≤25% differentiating" }, { xAxis: 0.6, name: "≥60% commoditising" }] },
    }],
  };
}

export function SignalLegend() {
  return (
    <div className="flex flex-wrap gap-3 text-[11px] text-dim">
      {Object.entries(SIGNAL_COLOR).map(([k, c]) => (
        <span key={k} className="inline-flex items-center gap-1"><span className="w-2.5 h-2.5 rounded-sm" style={{ background: c }} />{k}</span>
      ))}
      <span className="text-faint">share = products documenting/verifying support ÷ profiled products</span>
    </div>
  );
}

/** Horizontal bar list for small categorical distributions. */
export function DistList({ data, onPick, active, color = "var(--accent)" }: {
  data: Record<string, number>; onPick?: (k: string) => void; active?: string; color?: string;
}) {
  const entries = Object.entries(data).sort((a, b) => b[1] - a[1]);
  const max = Math.max(1, ...entries.map((e) => e[1]));
  return (
    <ul className="space-y-1">
      {entries.map(([k, v]) => (
        <li key={k}>
          <button type="button" onClick={() => onPick?.(k)} disabled={!onPick}
            className={clsx("w-full grid grid-cols-[minmax(0,1fr)_3rem] items-center gap-2 text-left rounded px-1 py-0.5",
              onPick && "hover:bg-panel2", active === k && "bg-accent-soft")}
            aria-pressed={active === k}>
            <span className="min-w-0">
              <span className="block truncate text-[12px]" title={k}>{k}</span>
              <span className="block h-1.5 bg-panel2 rounded-full overflow-hidden mt-0.5">
                <span className="block h-full rounded-full" style={{ width: `${(v / max) * 100}%`, background: color }} />
              </span>
            </span>
            <span className="num text-right text-[12px]">{v}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}
