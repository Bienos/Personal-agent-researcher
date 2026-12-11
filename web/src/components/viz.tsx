/**
 * Small, dependency-free data-viz pieces for the Today and Trends screens ("Quiet instrument").
 * Rules they follow: one blue for magnitude, direction as red / gray / blue, a gap is shown as a gap (hatched),
 * every chart has a text equivalent, and motion is a single entrance that ends in the final state (see index.css).
 */
import clsx from "clsx";
import { useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode, type RefObject } from "react";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** "2026-11-30" -> "30 Nov" (no time zone maths: the string is already a calendar date). */
export function fmtDay(iso: string): string {
  const [, m, d] = iso.slice(0, 10).split("-").map(Number);
  return `${d} ${MONTHS[(m || 1) - 1]}`;
}
/** Product names often carry a bracketed alias or note: keep the part people say. */
export const shortName = (n: string) => n.split("(")[0].trim() || n;

const css = (o: Record<string, string | number>) => o as unknown as CSSProperties;
const FILL = { ink: { fill: "var(--ink)" }, dim: { fill: "var(--dim)" }, faint: { fill: "var(--faint)" }, line: { stroke: "var(--line)" } };
const pathLen = (pts: number[][]) => pts.slice(1).reduce((a, p, i) => a + Math.hypot(p[0] - pts[i][0], p[1] - pts[i][1]), 0);
const poly = (pts: number[][]) => "M" + pts.map((p) => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(" L");

/** Three equal intervals with a round step, in whole numbers (these are counts). */
export function niceScale(max: number): { ymax: number; ticks: number[] } {
  if (!(max > 0)) return { ymax: 3, ticks: [0, 1, 2, 3] };
  const raw = Math.max(1, max / 3), e = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 4, 5, 10].map((m) => m * e).find((s) => s >= raw) ?? raw;
  return { ymax: step * 3, ticks: [0, step, step * 2, step * 3] };
}

/** Width of an element in real pixels, so charts can keep their type size on a phone instead of shrinking with a viewBox. */
function useWidth<T extends HTMLElement>(): [RefObject<T>, number] {
  const ref = useRef<T>(null);
  const [w, setW] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setW(Math.round(el.getBoundingClientRect().width));
    const ro = new ResizeObserver(([e]) => setW(Math.round(e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

export function Hero({ value, children }: { value: ReactNode; children?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end gap-x-5 gap-y-2">
      <div className="text-[64px] md:text-[76px] leading-[.95] font-semibold tracking-[-0.045em] viz-rise">{value}</div>
      {children && <div className="pb-1.5 text-[15px] leading-snug text-dim">{children}</div>}
    </div>
  );
}

/** A table the chart can be read as, for people who do not use the picture. */
function TableView({ head, rows }: { head: string[]; rows: (string | number)[][] }) {
  return (
    <details className="mt-2 text-[12px]">
      <summary className="cursor-pointer text-faint select-none">View as table</summary>
      <div className="overflow-x-auto mt-1.5">
        <table className="data"><thead><tr>{head.map((h) => <th key={h}>{h}</th>)}</tr></thead>
          <tbody>{rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j} className={j ? "num" : ""}>{c}</td>)}</tr>)}</tbody></table>
      </div>
    </details>
  );
}

/** Weekly totals as one line with a faint area; the last week can be marked open (dashed, hollow marker). */
export function AreaTrend({ weeks, values, partialLast, note, ariaLabel, unit = "event" }: {
  weeks: string[]; values: number[]; partialLast?: boolean; note?: string; ariaLabel: string; unit?: string;
}) {
  const [hv, setHv] = useState<number | null>(null);
  const [ref, mw] = useWidth<HTMLDivElement>();
  const n = weeks.length;
  const W = Math.max(300, mw || 760), narrow = W < 520;
  const H = narrow ? 210 : 250, pl = narrow ? 30 : 40, pr = narrow ? 14 : 28, pt = 18, pb = 30, pw = W - pl - pr, ph = H - pt - pb, base = pt + ph;
  const { ymax, ticks } = niceScale(Math.max(0, ...values));
  const X = (i: number) => (n > 1 ? pl + (i * pw) / (n - 1) : pl + pw / 2);
  const Y = (v: number) => pt + ph * (1 - v / ymax);
  const pts = values.map((v, i) => [X(i), Y(v)]);
  const solid = partialLast ? pts.slice(0, -1) : pts;
  const L = useMemo(() => pathLen(solid), [solid.length, ymax, n]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!n) return null;
  const peak = values.reduce((b, v, i) => (v >= values[b] ? i : b), 0);
  const word = (v: number) => `${v} ${unit}${v === 1 ? "" : "s"}`;
  const step = Math.max(1, Math.ceil(80 / (pw / Math.max(1, n - 1))));
  const xl = weeks.map((_, i) => i).filter((i) => (n - 1 - i) % step === 0); // counted from the newest week, so it is always labelled
  const hp = hv !== null ? pts[hv] : null;
  const bx = hp ? (hp[0] > W * 0.55 ? hp[0] - 146 : hp[0] + 12) : 0;
  return (
    <div ref={ref}>
      {mw > 0 && <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} className="block max-w-full" role="img" aria-label={ariaLabel}>
        {ticks.map((t) => (
          <g key={t}><line x1={pl} x2={W - pr} y1={Y(t)} y2={Y(t)} style={FILL.line} strokeWidth={1} />
            <text x={pl - 10} y={Y(t) + 4} textAnchor="end" fontSize={11} style={FILL.faint}>{t}</text></g>
        ))}
        {xl.map((i) => <text key={i} x={X(i)} y={H - 6} textAnchor="middle" fontSize={11} style={FILL.faint}>{fmtDay(weeks[i])}</text>)}
        {solid.length > 1 && <>
          <path d={`${poly(solid)} L${solid[solid.length - 1][0]} ${base} L${solid[0][0]} ${base} Z`} fill="var(--viz)" fillOpacity={0.1} className="viz-fade" style={css({ "--d": ".5s" })} />
          <path d={poly(solid)} fill="none" stroke="var(--viz)" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" className="viz-draw" style={css({ "--L": L.toFixed(1), "--d": ".15s" })} />
        </>}
        {partialLast && n > 1 && <path d={poly(pts.slice(-2))} fill="none" stroke="var(--viz)" strokeWidth={2} strokeDasharray="3 5" strokeLinecap="round" className="viz-fade" style={css({ "--d": "1.3s" })} />}
        {partialLast && <circle cx={pts[n - 1][0]} cy={pts[n - 1][1]} r={4} style={{ fill: "var(--panel)", stroke: "var(--viz)" }} strokeWidth={2} />}
        {partialLast && !narrow && <text x={pts[n - 1][0] - 12} y={pts[n - 1][1] - 16} textAnchor="end" fontSize={11} style={FILL.faint}>partial week</text>}
        {values[peak] > 0 && <>
          <circle cx={pts[peak][0]} cy={pts[peak][1]} r={4} fill="var(--viz)" style={{ stroke: "var(--panel)" }} strokeWidth={2} className="viz-pop" />
          {note && <text x={pts[peak][0] + (pts[peak][0] > W * 0.5 ? -10 : 10)} y={pts[peak][1] - 8} textAnchor={pts[peak][0] > W * 0.5 ? "end" : "start"} fontSize={12} style={FILL.dim}>{note}</text>}
        </>}
        {hp && hv !== null && (
          <g pointerEvents="none">
            <line x1={hp[0]} x2={hp[0]} y1={pt} y2={base} style={{ stroke: "var(--faint)" }} strokeWidth={1} />
            <circle cx={hp[0]} cy={hp[1]} r={4} fill="var(--viz)" style={{ stroke: "var(--panel)" }} strokeWidth={2} />
            <rect x={bx} y={22} width={134} height={46} rx={8} style={{ fill: "var(--panel2)", stroke: "var(--line)" }} />
            <text x={bx + 12} y={42} fontSize={11} style={FILL.dim}>{`Week of ${fmtDay(weeks[hv])}${partialLast && hv === n - 1 ? " (partial)" : ""}`}</text>
            <text x={bx + 12} y={60} fontSize={14} fontWeight={600} style={FILL.ink}>{word(values[hv])}</text>
          </g>
        )}
        {weeks.map((w, i) => (
          <rect key={w} x={X(i) - pw / (n - 1 || 1) / 2} y={pt} width={pw / (n - 1 || 1)} height={ph} fill="transparent" tabIndex={0}
            aria-label={`Week of ${fmtDay(w)}: ${word(values[i])}`} onMouseEnter={() => setHv(i)} onMouseLeave={() => setHv(null)} onFocus={() => setHv(i)} onBlur={() => setHv(null)} />
        ))}
      </svg>}
      <TableView head={["Week of", unit + "s"]} rows={weeks.map((w, i) => [fmtDay(w) + (partialLast && i === n - 1 ? " (partial)" : ""), values[i]])} />
    </div>
  );
}

/** Ranked single-series bars: one colour, square at the baseline, rounded at the data end. */
export function RankBars({ items }: {
  items: { key: string; label: ReactNode; title?: string; sub?: ReactNode; value: number }[];
}) {
  const max = Math.max(1, ...items.map((i) => i.value));
  return (
    <ul className="space-y-3.5">
      {items.map((it, i) => (
        <li key={it.key} className="grid gap-3 items-center grid-cols-[minmax(0,6.75rem)_minmax(0,1fr)_2rem] sm:grid-cols-[minmax(0,9.5rem)_minmax(0,1fr)_2.25rem]">
          <div className="min-w-0">
            <div className="truncate text-[13px]" title={it.title}>{it.label}</div>
            {it.sub !== undefined && <div className="text-[11px] text-faint min-h-[14px]">{it.sub}</div>}
          </div>
          <div className="border-l border-line">
            <div className="h-3 viz-growx" style={css({ width: `${(100 * it.value) / max}%`, background: "var(--viz)", borderRadius: "0 4px 4px 0", "--d": `${0.1 + i * 0.06}s`, transition: "width .6s cubic-bezier(.2,.8,.2,1)" })} />
          </div>
          <div className="num text-right text-[13px] font-semibold">{it.value}</div>
        </li>
      ))}
    </ul>
  );
}

/** Parts of a whole as touching segments with a 2px gap; segments of 0 are not drawn. */
export function SegBar({ segs, height = 8, label, delay = "0s" }: {
  segs: { key: string; value: number; color: string; title?: string }[]; height?: number; label: string; delay?: string;
}) {
  return (
    <div role="img" aria-label={label} className="flex gap-0.5" style={{ height }}>
      {segs.filter((s) => s.value > 0).map((s) => (
        <div key={s.key} title={s.title} className="viz-growx min-w-[2px]" style={css({ flex: `${s.value} 1 0`, background: s.color, borderRadius: 4, "--d": delay })} />
      ))}
    </div>
  );
}

/** Same bar with the data end rounded only on the outside, for stacks that start at the baseline. */
export function Dot({ color }: { color: string }) {
  return <span className="inline-block w-2.5 h-2.5 rounded-full shrink-0" style={{ background: color }} />;
}

const binOf = (v: number) => (v <= 0 ? -1 : Math.min(5, Math.floor(Math.log2(v))));
const binRange = (b: number) => (b >= 5 ? "32+" : b === 0 ? "1" : `${2 ** b}-${2 ** (b + 1) - 1}`);

/** Products × weeks. Cells are coloured by a power-of-two bin so the legend only lists bins that occur.
 *  On a narrow screen only the newest weeks that fit are drawn (the table view always has all of them). */
export function HeatGrid({ weeks, rows, partialWeek, onRow, ariaLabel, unit = "event" }: {
  weeks: string[]; rows: { id: string; label: string; counts: number[] }[]; partialWeek?: string | null; onRow?: (id: string) => void; ariaLabel: string; unit?: string;
}) {
  const [hv, setHv] = useState<[number, number] | null>(null);
  const [ref, mw] = useWidth<HTMLDivElement>();
  const W = Math.max(300, mw || 1000), narrow = W < 640;
  const L = narrow ? 104 : 200, R = narrow ? 34 : 70, T = 30, rp = 31, ch = 28;
  const n = weeks.length, vis = Math.max(1, Math.min(n, Math.floor((W - L - R) / (narrow ? 30 : 36))));
  const first = n - vis, cp = (W - L - R) / vis, cw = cp - 3, H = T + rows.length * rp + 6;
  const maxBin = Math.max(-1, ...rows.flatMap((r) => r.counts.slice(first).map(binOf)));
  const legend = Array.from({ length: maxBin + 1 }, (_, b) => b);
  const word = (v: number) => `${v} ${unit}${v === 1 ? "" : "s"}`;
  const wk = (c: number) => weeks[first + c];
  const read = hv ? `${rows[hv[0]].label} · week of ${fmtDay(wk(hv[1]))}${wk(hv[1]) === partialWeek ? " (partial)" : ""} · ${word(rows[hv[0]].counts[first + hv[1]])}` : "Hover or tap a cell to read it";
  const pc = partialWeek ? weeks.indexOf(partialWeek) - first : -1;
  const lblStep = Math.max(1, Math.ceil(60 / cp));
  const nm = (l: string) => { const t = shortName(l); return narrow && t.length > 13 ? t.slice(0, 12) + "…" : t; };
  return (
    <div ref={ref}>
      <div className="flex flex-wrap items-center justify-between gap-3 mb-1">
        <div className="text-[13px] font-medium min-h-[20px]" aria-live="polite">{read}</div>
        <div className="flex items-center gap-1.5 text-[11.5px] text-dim">
          <span>Fewer</span><span className="inline-block w-6 h-3.5 rounded-[3px] border border-line" style={{ background: "var(--viz-empty)" }} />
          {legend.map((b) => <span key={b} className="min-w-[30px] px-1 h-3.5 rounded-[3px] text-[10px] leading-[14px] text-center font-semibold" style={{ background: `var(--h${b + 1})`, color: `var(--h${b + 1}-ink)` }}>{binRange(b)}</span>)}
          <span>More</span>
        </div>
      </div>
      {mw > 0 && (
        <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} className="block max-w-full" role="img" aria-label={ariaLabel}>
          {Array.from({ length: vis }, (_, c) => c).filter((c) => (vis - 1 - c) % lblStep === 0).map((c) => <text key={c} x={L + c * cp + cw / 2} y={18} textAnchor="middle" fontSize={11} style={FILL.faint}>{fmtDay(wk(c))}</text>)}
          <text x={W - 4} y={18} textAnchor="end" fontSize={11} style={FILL.faint}>Total</text>
          {rows.map((r, i) => (
            <g key={r.id} style={{ opacity: hv === null || hv[0] === i ? 1 : 0.4, transition: "opacity .15s" }}>
              <text x={L - 10} y={T + i * rp + 19} textAnchor="end" fontSize={narrow ? 12 : 13} style={FILL.ink} className={onRow ? "cursor-pointer" : ""} onClick={() => onRow?.(r.id)}><title>{r.label}</title>{nm(r.label)}</text>
              <text x={W - 4} y={T + i * rp + 19} textAnchor="end" fontSize={13} fontWeight={600} style={FILL.ink}>{r.counts.reduce((a, b) => a + b, 0)}</text>
            </g>
          ))}
          {rows.map((r, i) => r.counts.slice(first).map((v, c) => {
            const b = binOf(v), x = L + c * cp, y = T + i * rp, dim = hv !== null && hv[0] !== i && hv[1] !== c;
            return (
              <g key={`${r.id}-${c}`} className="viz-fade" style={css({ "--d": `${(0.05 + c * 0.045 + i * 0.012).toFixed(3)}s` })}>
                <g style={{ opacity: dim ? 0.28 : 1, transition: "opacity .15s" }}>
                  <rect x={x} y={y} width={cw} height={ch} rx={4} style={{ fill: b < 0 ? "var(--viz-empty)" : `var(--h${b + 1})` }} />
                  {v > 0 && <text x={x + cw / 2} y={y + 19} textAnchor="middle" fontSize={12} fontWeight={600} style={{ fill: `var(--h${b + 1}-ink)` }} pointerEvents="none">{v}</text>}
                  <rect x={x} y={y} width={cw} height={ch} fill="transparent" onMouseEnter={() => setHv([i, c])} onMouseLeave={() => setHv(null)} onClick={() => setHv([i, c])}><title>{`${r.label}, week of ${fmtDay(wk(c))}: ${v}`}</title></rect>
                </g>
              </g>
            );
          }))}
          {pc >= 0 && <rect x={L + pc * cp - 2} y={T - 3} width={cw + 4} height={rows.length * rp + 2} rx={6} fill="none" style={{ stroke: "var(--faint)" }} strokeDasharray="3 4" strokeWidth={1} pointerEvents="none" />}
        </svg>
      )}
      {vis < n && <div className="text-[11.5px] text-faint mt-1">Showing the newest {vis} of {n} weeks; Total counts all {n}. The table has every week.</div>}
      <TableView head={["Product", ...weeks.map(fmtDay), "Total"]} rows={rows.map((r) => [r.label, ...r.counts, r.counts.reduce((a, b) => a + b, 0)])} />
    </div>
  );
}

/** A tiny trend with its own scale: for comparing shape, never height. */
export function Spark({ values, ariaLabel, delay = "0s" }: { values: number[]; ariaLabel: string; delay?: string }) {
  const W = 300, H = 70, pad = 6, n = values.length, mx = Math.max(1, ...values);
  const pts = values.map((v, i) => [pad + (n > 1 ? (i * (W - 2 * pad)) / (n - 1) : 0), H - pad - ((H - 2 * pad) * v) / mx]);
  const pk = values.indexOf(Math.max(...values));
  if (n < 2) return null;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto block" role="img" aria-label={ariaLabel}>
      <path d={`${poly(pts)} L${pts[n - 1][0]} ${H - pad} L${pts[0][0]} ${H - pad} Z`} fill="var(--viz)" fillOpacity={0.1} className="viz-fade" style={css({ "--d": delay })} />
      <path d={poly(pts)} fill="none" stroke="var(--viz)" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" className="viz-draw" style={css({ "--L": pathLen(pts).toFixed(1), "--d": delay })} />
      <circle cx={pts[pk][0]} cy={pts[pk][1]} r={4} fill="var(--viz)" style={{ stroke: "var(--panel)" }} strokeWidth={2} />
    </svg>
  );
}

/** Pill buttons for a single choice (e.g. 30 or 90 days). */
export function Segmented<T extends string>({ options, value, onChange, label }: { options: { id: T; label: string }[]; value: T; onChange: (v: T) => void; label: string }) {
  return (
    <div role="group" aria-label={label} className="inline-flex gap-0.5 p-0.5 rounded-lg border border-line bg-bg">
      {options.map((o) => (
        <button key={o.id} type="button" aria-pressed={o.id === value} onClick={() => onChange(o.id)}
          className={clsx("px-3 py-1 rounded-md text-[12px] font-semibold transition-colors", o.id === value ? "bg-panel2 text-ink" : "text-dim hover:text-ink")}>{o.label}</button>
      ))}
    </div>
  );
}
