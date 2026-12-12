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

const TOP_BIN = 4; // five bins (the ramp has five steps): 1, 2-3, 4-7, 8-15, 16+
const binOf = (v: number) => (v <= 0 ? -1 : Math.min(TOP_BIN, Math.floor(Math.log2(v))));
const binRange = (b: number) => (b >= TOP_BIN ? `${2 ** TOP_BIN}+` : b === 0 ? "1" : `${2 ** b}-${2 ** (b + 1) - 1}`);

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

/** One measure against one input, drawn small so that several can sit side by side (never two scales on one chart).
 *  `now` marks the value the visitor currently has; `refs` are labelled reference lines (e.g. break-even). */
export function MiniLine({ title, nowText, xs, ys, now, refs = [], xFmt, yFmt, xName, ariaLabel, delay = "0s" }: {
  title: string; nowText?: string; xs: number[]; ys: (number | null)[]; now: { x: number; y: number | null };
  refs?: { y: number; label: string }[]; xFmt: (x: number) => string; yFmt: (y: number) => string; xName: string; ariaLabel: string; delay?: string;
}) {
  const [hv, setHv] = useState<number | null>(null);
  const [ref, mw] = useWidth<HTMLDivElement>();
  const n = xs.length;
  const W = Math.max(260, mw || 560), H = 150, pl = 54, pr = 12, pt = 14, pb = 26, pw = W - pl - pr, ph = H - pt - pb, base = pt + ph;
  const fin = ys.filter((y): y is number => y !== null && isFinite(y));
  const x0 = xs[0], x1 = xs[n - 1];
  if (n < 2 || !fin.length || !(x1 > x0)) return null;
  const dmin = Math.min(...fin), dmax = Math.max(...fin);
  let lo = Math.min(dmin, ...refs.map((r) => r.y)), hi = Math.max(dmax, ...refs.map((r) => r.y));
  if (hi - lo < 1e-9) { lo -= 1; hi += 1; }
  const padY = (hi - lo) * 0.08; lo -= padY; hi += padY;
  const X = (x: number) => pl + ((x - x0) / (x1 - x0)) * pw;
  const Y = (y: number) => pt + ph * (1 - (y - lo) / (hi - lo));
  const segs: number[][][] = [];
  ys.forEach((y, i) => {
    if (y === null || !isFinite(y)) { segs.push([]); return; }
    if (!segs.length) segs.push([]);
    segs[segs.length - 1].push([X(xs[i]), Y(y)]);
  });
  const lines = segs.filter((sg) => sg.length > 1);
  const L = lines.reduce((a, sg) => a + pathLen(sg), 0);
  const inRange = now.x >= x0 && now.x <= x1;
  const hp = hv !== null && ys[hv] !== null && isFinite(ys[hv] as number) ? [X(xs[hv]), Y(ys[hv] as number)] : null;
  const bx = hp ? (hp[0] > W * 0.55 ? hp[0] - 158 : hp[0] + 12) : 0;
  const tick = (v: number) => <text key={v} x={pl - 8} y={Y(v) + 4} textAnchor="end" fontSize={11} style={FILL.faint}>{yFmt(v)}</text>;
  return (
    <div ref={ref}>
      <div className="flex items-baseline justify-between gap-3 mb-1">
        <div className="text-[13px] font-medium">{title}</div>
        {nowText && <div className="text-[12px] text-dim num">{nowText}</div>}
      </div>
      {mw > 0 && <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} className="block max-w-full" role="img" aria-label={ariaLabel}>
        <line x1={pl} x2={W - pr} y1={base} y2={base} style={FILL.line} strokeWidth={1} />
        {tick(dmin)}{dmax - dmin > 1e-9 && tick(dmax)}
        {refs.map((r) => (
          <g key={r.label}><line x1={pl} x2={W - pr} y1={Y(r.y)} y2={Y(r.y)} style={{ stroke: "var(--faint)" }} strokeWidth={1} strokeDasharray="4 4" />
            <text x={W - pr} y={Y(r.y) - 5} textAnchor="end" fontSize={11} style={FILL.dim}>{r.label}</text></g>
        ))}
        <text x={pl} y={H - 7} fontSize={11} style={FILL.faint}>{xFmt(x0)}</text>
        <text x={W - pr} y={H - 7} textAnchor="end" fontSize={11} style={FILL.faint}>{xFmt(x1)}</text>
        {inRange && <line x1={X(now.x)} x2={X(now.x)} y1={pt} y2={base} style={{ stroke: "var(--faint)" }} strokeWidth={1} strokeDasharray="1 4" strokeLinecap="round" />}
        {lines.map((sg, i) => <path key={i} d={poly(sg)} fill="none" stroke="var(--viz)" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" className="viz-draw" style={css({ "--L": L.toFixed(1), "--d": delay })} />)}
        {inRange && now.y !== null && isFinite(now.y) && <>
          <circle cx={X(now.x)} cy={Y(now.y)} r={4.5} fill="var(--viz)" style={{ stroke: "var(--panel)" }} strokeWidth={2} className="viz-pop" />
          <text x={X(now.x)} y={pt - 3} textAnchor={X(now.x) > W * 0.8 ? "end" : "middle"} fontSize={11} style={FILL.dim}>{xFmt(now.x)} now</text>
        </>}
        {hp && hv !== null && (
          <g pointerEvents="none">
            <line x1={hp[0]} x2={hp[0]} y1={pt} y2={base} style={{ stroke: "var(--faint)" }} strokeWidth={1} />
            <circle cx={hp[0]} cy={hp[1]} r={4} fill="var(--viz)" style={{ stroke: "var(--panel)" }} strokeWidth={2} />
            <rect x={bx} y={pt + 8} width={146} height={44} rx={8} style={{ fill: "var(--panel2)", stroke: "var(--line)" }} />
            <text x={bx + 10} y={pt + 26} fontSize={11} style={FILL.dim}>{`${xName} ${xFmt(xs[hv!])}`}</text>
            <text x={bx + 10} y={pt + 44} fontSize={14} fontWeight={600} style={FILL.ink}>{yFmt(ys[hv!] as number)}</text>
          </g>
        )}
        {xs.map((x, i) => (
          <rect key={i} x={X(x) - pw / (n - 1) / 2} y={pt} width={pw / (n - 1)} height={ph} fill="transparent" tabIndex={0}
            aria-label={`${xName} ${xFmt(x)}: ${ys[i] === null || !isFinite(ys[i] as number) ? "not defined" : yFmt(ys[i] as number)}`}
            onMouseEnter={() => setHv(i)} onMouseLeave={() => setHv(null)} onFocus={() => setHv(i)} onBlur={() => setHv(null)} />
        ))}
      </svg>}
      <TableView head={[xName, title]} rows={xs.map((x, i) => [xFmt(x), ys[i] === null || !isFinite(ys[i] as number) ? "not defined" : yFmt(ys[i] as number)])} />
    </div>
  );
}

/** Pill buttons for a single choice (e.g. 30 or 90 days). */
export function Segmented<T extends string>({ options, value, onChange, label }: { options: { id: T; label: string }[]; value: T; onChange: (v: T) => void; label: string }) {
  return (
    <div role="group" aria-label={label} className="inline-flex gap-0.5 p-0.5 rounded-lg border border-line bg-bg">
      {options.map((o) => (
        <button key={o.id} type="button" aria-pressed={o.id === value} onClick={() => onChange(o.id)}
          className={clsx("px-3 py-1 rounded-md text-[12px] font-semibold whitespace-nowrap transition-colors", o.id === value ? "bg-panel2 text-ink" : "text-dim hover:text-ink")}>{o.label}</button>
      ))}
    </div>
  );
}

/** A gap is drawn as a hatch, never as a flat fill that reads as a measured zero. */
export const HATCH = "repeating-linear-gradient(135deg, var(--faint) 0 1.5px, transparent 1.5px 5px)";
/** Part of a score that rests on an assumption rather than on collected evidence. */
export const STRIPE = "repeating-linear-gradient(45deg, var(--viz) 0 3px, transparent 3px 6px)";

/** Clickable single-colour bars that act as a filter; a row can be a hatched gap ("not recorded").
 *  `wide` gives the label a column of that CSS width (from the sm breakpoint up) and lets long labels wrap instead of being cut;
 *  on a phone the label sits above its bar. */
export function PickBars({ items, active, onPick, stacked, wide, valueW, fmt }: {
  items: { key: string; label: string; value: number; gap?: boolean; hatch?: boolean; color?: string }[]; active?: string; onPick?: (k: string) => void; stacked?: boolean; wide?: string;
  /** width of the number column (default 1.75rem) and how the number is written, for values with thousands */
  valueW?: string; fmt?: (n: number) => string;
}) {
  const max = Math.max(1, ...items.map((i) => i.value));
  const lay = stacked ? "grid-cols-[minmax(0,1fr)_auto] gap-x-3 gap-y-1"
    : wide ? "grid-cols-[minmax(0,1fr)_auto] sm:grid-cols-[minmax(0,var(--lw))_minmax(0,1fr)_var(--vw)] gap-x-3 gap-y-1 sm:gap-y-0"
      : "gap-3 grid-cols-[minmax(0,7.5rem)_minmax(0,1fr)_var(--vw)] sm:grid-cols-[minmax(0,8.5rem)_minmax(0,1fr)_var(--vw)]";
  const write = fmt ?? String;
  return (
    <ul className="space-y-1">
      {items.map((it, i) => (
        <li key={it.key} className={clsx(it.gap && "mt-3 pt-3 border-t border-dashed border-line")}>
          <button type="button" disabled={!onPick} onClick={() => onPick?.(it.key)} aria-pressed={active === it.key}
            style={css({ "--lw": wide ?? "8.5rem", "--vw": valueW ?? "1.75rem" })}
            className={clsx("w-full grid items-center text-left rounded-md px-1.5 py-1", lay,
              onPick && "hover:bg-panel2", active === it.key && "bg-accent-soft")}>
            <span className={clsx("text-[13px]", !stacked && !wide && "truncate", wide && "min-w-0 break-words", (it.gap || it.hatch) && "text-dim")} title={it.label}>{it.label}</span>
            {(stacked || wide) && <span className={clsx("num text-right text-[13px] font-semibold", wide && "order-2 sm:order-3")}>{write(it.value)}</span>}
            <span className={clsx("block border-l border-line h-3", stacked && "col-span-2", wide && "col-span-2 order-3 sm:col-span-1 sm:order-2")}>
              {it.value === 0 ? (
                // nothing recorded under this label: a dashed stub says "empty", a missing bar would read as "not drawn"
                <span className="block h-3 viz-growx" title="none" style={css({ width: "1.5rem", border: "1px dashed var(--faint)", borderLeft: 0, borderRadius: "0 4px 4px 0", "--d": `${0.1 + i * 0.05}s` })} />
              ) : (
                <span className="block h-3 viz-growx" style={css({ width: `${(100 * it.value) / max}%`, background: it.gap || it.hatch ? HATCH : it.color ?? "var(--viz)", borderRadius: "0 4px 4px 0", "--d": `${0.1 + i * 0.05}s` })} />
              )}
            </span>
            {!stacked && !wide && <span className="num text-right text-[13px] font-semibold">{write(it.value)}</span>}
          </button>
        </li>
      ))}
    </ul>
  );
}

/** Share bars against two reference lines (e.g. 25% and 60%). The bar is one colour; the classification is written, not coloured. */
export function ThresholdBars({ rows, lo, hi, loLabel, hiLabel, onRow }: {
  rows: { key: string; label: string; share: number; tag: string; title?: string }[]; lo: number; hi: number; loLabel: string; hiLabel: string; onRow?: (k: string) => void;
}) {
  const wide = "sm:grid-cols-[minmax(0,12rem)_minmax(0,1fr)_2.75rem]";
  const Lines = () => <>
    <span className="absolute top-0 bottom-0 border-l border-dashed" style={{ left: `${lo * 100}%`, borderColor: "var(--faint)" }} />
    <span className="absolute top-0 bottom-0 border-l border-dashed" style={{ left: `${hi * 100}%`, borderColor: "var(--faint)" }} />
  </>;
  return (
    <div>
      <div className={clsx("sm:grid gap-3 text-[11px] text-faint mb-1 px-1.5", wide)}>
        <span className="hidden sm:block" />
        <span className="relative block h-7"><span className="absolute -translate-x-full pr-1.5 text-right leading-tight w-24" style={{ left: `${lo * 100}%` }}>{loLabel}</span><span className="absolute pl-1.5 leading-tight w-28" style={{ left: `${hi * 100}%` }}>{hiLabel}</span></span>
        <span className="hidden sm:block" />
      </div>
      <ul className="space-y-1">
        {rows.map((r, i) => (
          <li key={r.key}>
            <button type="button" disabled={!onRow} onClick={() => onRow?.(r.key)} aria-label={`${r.label}: ${Math.round(r.share * 100)}%, ${r.tag}`} title={`${r.title ?? r.label}: ${r.tag}`}
              className={clsx("w-full text-left rounded-md px-1.5 py-2 grid items-center gap-x-3 gap-y-1.5 grid-cols-[minmax(0,1fr)_auto]", wide, onRow && "hover:bg-panel2")}>
              <span className="min-w-0 truncate text-[13px]">{r.label}</span>
              <span className="num text-right text-[13px] font-semibold sm:order-3">{Math.round(r.share * 100)}%</span>
              <span className="relative block h-3 border-l border-line col-span-2 sm:col-span-1 sm:order-2"><Lines />
                <span className="block h-3 viz-growx relative" style={css({ width: `${Math.max(0, r.share) * 100}%`, background: "var(--viz)", borderRadius: "0 4px 4px 0", "--d": `${0.05 + i * 0.04}s` })} /></span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

export type ScatterPt = { id: string; name: string; group: string; region: string; breadth: number; evidence: number; events: number };
type Dot = ScatterPt & { x: number; y: number; r: number };

/** Breadth (columns) against evidence (log y). Dots with equal values are nudged apart inside their column, so every product stays visible;
 *  the column itself is the exact breadth. Products outside the current filter stay in place and turn gray, so positions do not jump. */
export function BreadthScatter({ pts, on, onPick, domains, ariaLabel }: {
  pts: ScatterPt[]; on: (p: ScatterPt) => boolean; onPick?: (id: string) => void; domains: number; ariaLabel: string;
}) {
  const [ref, mw] = useWidth<HTMLDivElement>();
  const [hv, setHv] = useState<string | null>(null);
  const W = Math.max(300, mw || 800), narrow = W < 520, H = narrow ? 340 : 480;
  const pl = narrow ? 40 : 52, pr = 16, pt = 18, pb = 50, pw = W - pl - pr, ph = H - pt - pb;
  const lay = useMemo(() => {
    if (!pts.length) return null;
    const maxB = Math.max(...pts.map((p) => p.breadth)), nb = maxB + 1;
    const cnt = Array.from({ length: nb }, (_, b) => pts.filter((p) => p.breadth === b).length);
    const raw = cnt.map((c) => 44 + 20 * Math.sqrt(c)), k = pw / raw.reduce((a, b) => a + b, 0);
    const cw = raw.map((r) => r * k), starts = cw.map((_, b) => pl + cw.slice(0, b).reduce((a, c) => a + c, 0));
    const maxEv = Math.max(1, ...pts.map((p) => p.evidence)), ymax = Math.log1p(maxEv * 1.08), ypad = 0.1;
    const Y = (e: number) => pt + ph * (1 - (Math.log1p(e) / ymax) * (1 - ypad) - ypad);
    const R = (ev: number) => 3.2 + Math.sqrt(ev) * 1.5;
    const placed: [number, number, number][] = [], dots: Dot[] = [];
    for (const p of [...pts].sort((a, b) => a.breadth - b.breadth || a.evidence - b.evidence || a.name.localeCompare(b.name))) {
      const r = R(p.events), cy0 = Y(p.evidence), cx0 = starts[p.breadth] + cw[p.breadth] / 2, lim = cw[p.breadth] * 0.47;
      let best: [number, number] | null = null;
      for (const dy of [0, -1.6, 1.6, -3.2, 3.2, -4.8, 4.8, -6.4, 6.4, -8, 8, -9.6, 9.6]) {
        const cy = dy ? cy0 + (dy * r) / 3.2 : cy0;
        if (cy > pt + ph) continue;
        for (let j = 0; j < 80; j++) {
          const off = j ? Math.floor((j + 1) / 2) * (r * 0.9) * (j % 2 ? 1 : -1) : 0;
          if (Math.abs(off) > lim) break;
          if (placed.every(([qx, qy, qr]) => Math.hypot(cx0 + off - qx, cy - qy) >= r + qr + 0.8)) { best = [off, cy]; break; }
        }
        if (best) break;
      }
      const [off, cy] = best ?? [0, cy0];
      placed.push([cx0 + off, cy, r]);
      dots.push({ ...p, x: cx0 + off, y: cy, r });
    }
    const ticks = [0, 1, 3, 10, 30, 100, 300, 1000].filter((v) => v <= maxEv * 1.08).map((v) => ({ v, y: Y(v) }));
    return { dots, ticks, cols: cw.map((w, b) => ({ b, x: starts[b] + w / 2, n: cnt[b], w })) };
  }, [pts, W, H]); // eslint-disable-line react-hooks/exhaustive-deps
  const labels = useMemo(() => {
    if (!lay) return [];
    const onDots = lay.dots.filter((d) => on(d)), filtered = onDots.length < lay.dots.length;
    const pool = [...onDots].sort((a, b) => b.events - a.events || b.evidence - a.evidence).slice(0, filtered ? 6 : 5);
    const boxes: number[][] = [], out: { x: number; y: number; t: string; a: "start" | "end" }[] = [];
    for (const d of pool) {
      const t = shortName(d.name.split(" / ")[0]), tt = t.length > 24 ? t.slice(0, 23) + "…" : t, w = 6.4 * tt.length + 8;
      for (const side of ["r", "l"] as const) {
        const x = side === "r" ? d.x + d.r + 6 : d.x - d.r - 6, x0 = side === "r" ? x : x - w, x1 = side === "r" ? x + w : x, y0 = d.y - 8, y1 = d.y + 8;
        if (x0 < pl - 4 || x1 > W - 4) continue;
        if (boxes.some((b) => !(x1 < b[0] || x0 > b[1] || y1 < b[2] || y0 > b[3]))) continue;
        boxes.push([x0, x1, y0, y1]); out.push({ x, y: d.y + 4, t: tt, a: side === "r" ? "start" : "end" }); break;
      }
    }
    return out;
  }, [lay, on, W]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!pts.length) return null;
  const h = hv ? pts.find((p) => p.id === hv) : null;
  const read = h ? `${h.name} · ${h.group} · ${h.region === "UNK" ? "region not recorded" : h.region} · breadth ${h.breadth} of ${domains} · ${h.evidence} evidence records · ${h.events} dated events` : "Hover a dot to read it";
  return (
    <div ref={ref}>
      <div className="text-[13px] font-medium min-h-[20px] mb-1" aria-live="polite">{read}</div>
      {mw > 0 && lay && (
        <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} className="block max-w-full" role="img" aria-label={ariaLabel}>
          {lay.ticks.map((t) => <g key={t.v}><line x1={pl} x2={W - pr} y1={t.y} y2={t.y} style={FILL.line} strokeWidth={1} /><text x={pl - 8} y={t.y + 4} textAnchor="end" fontSize={11} style={FILL.faint}>{t.v}</text></g>)}
          {lay.cols.map((c) => <text key={c.b} x={c.x} y={pt + ph + 16} textAnchor="middle" fontSize={11} style={FILL.faint}>{c.b}</text>)}
          <text x={pl + pw / 2} y={H - 8} textAnchor="middle" fontSize={12} style={FILL.dim}>{narrow ? "Breadth (domains supported)" : `Breadth: domains with documented or independently observed support (${domains} exist)`}</text>
          <text x={12} y={pt + ph / 2} textAnchor="middle" fontSize={12} style={FILL.dim} transform={`rotate(-90 12 ${pt + ph / 2})`}>Evidence records (log)</text>
          {[...lay.dots].sort((a, b) => Number(on(a)) - Number(on(b))).map((d, i) => {
            const hit = on(d), hovered = hv === d.id;
            return (
              <circle key={d.id} cx={d.x} cy={d.y} r={d.r} className="viz-pop" style={css({ "--d": `${Math.min(0.9, 0.05 + d.breadth * 0.06 + (i % 7) * 0.02).toFixed(2)}s`, fill: hit ? "var(--viz)" : "var(--viz-gray)", fillOpacity: hit ? 0.9 : 0.5, stroke: hovered ? "var(--ink)" : "var(--panel)", strokeWidth: hovered ? 2.5 : 2, cursor: onPick ? "pointer" : "default" })}
                onMouseEnter={() => setHv(d.id)} onMouseLeave={() => setHv(null)} onClick={() => { setHv(d.id); onPick?.(d.id); }}><title>{`${d.name}: breadth ${d.breadth}, ${d.evidence} evidence records, ${d.events} dated events`}</title></circle>
            );
          })}
          {labels.map((l) => <text key={l.t} x={l.x} y={l.y} textAnchor={l.a} fontSize={12} fontWeight={500} pointerEvents="none" style={{ fill: "var(--ink)", paintOrder: "stroke", stroke: "var(--panel)", strokeWidth: 3 }}>{l.t}</text>)}
        </svg>
      )}
      <TableView head={["Product", "Group", "Region", "Breadth", "Evidence", "Events"]} rows={[...pts].sort((a, b) => b.evidence - a.evidence).map((p) => [p.name, p.group, p.region, p.breadth, p.evidence, p.events])} />
    </div>
  );
}

/** A count with a bar behind it, scaled to the largest value in the whole list so rows keep their length when filters change. */
export function CountBar({ v, max, label }: { v: number; max: number; label: string }) {
  return (
    <div className="flex items-center justify-end gap-1.5" title={`${v} ${label}`}>
      <span className="hidden md:block w-8 border-r border-line h-2.5" aria-hidden>
        {v > 0 && <span className="block h-2.5 viz-growx" style={{ width: `${(100 * v) / Math.max(1, max)}%`, minWidth: 2, background: "var(--viz)", borderRadius: "4px 0 0 4px", marginLeft: "auto" }} />}
      </span>
      <span className="num w-8 text-right">{v}</span>
    </div>
  );
}

/** One figure under a hero number: a large count, what it counts, and an optional note on how. */
export function Fig({ n, label, hint }: { n: ReactNode; label: string; hint?: ReactNode }) {
  return (
    <div>
      <div className="text-[34px] leading-none font-semibold tracking-[-0.03em] num">{n}</div>
      <div className="mt-1.5 text-[13px] text-dim">{label}</div>
      {hint && <div className="text-[11.5px] text-faint">{hint}</div>}
    </div>
  );
}

export type PolarityRow = { key: string; label: string; negative: number; mixed: number; positive: number };
/** Direction, not identity: negative is red, positive is blue, mixed is gray; the words are in the legend and in each row's label. */
export const POLARITY_TOKEN = { negative: "var(--viz-neg)", mixed: "var(--viz-gray)", positive: "var(--viz)" } as const;

export function PolarityLegend() {
  return (
    <div className="flex flex-wrap gap-x-5 gap-y-1 text-[11.5px] text-dim">
      {(["negative", "mixed", "positive"] as const).map((k) => <span key={k} className="flex items-center gap-1.5"><Dot color={POLARITY_TOKEN[k]} />{k}</span>)}
    </div>
  );
}

/** One row per item: a bar as long as its total (scaled to the largest total) split by polarity. Rows can act as filters. */
export function PolarityBars({ rows, active, onPick, what = "reports" }: { rows: PolarityRow[]; active?: string; onPick?: (k: string) => void; what?: string }) {
  const tot = (r: PolarityRow) => r.negative + r.mixed + r.positive;
  const max = Math.max(1, ...rows.map(tot));
  return (
    <ul className="space-y-1">
      {rows.map((r, i) => (
        <li key={r.key}>
          <button type="button" disabled={!onPick} onClick={() => onPick?.(r.key)} aria-pressed={active === r.key}
            aria-label={`${r.label}: ${tot(r)} ${what} (${r.negative} negative, ${r.mixed} mixed, ${r.positive} positive)`}
            className={clsx("w-full text-left rounded-md px-1.5 py-1.5 grid items-center gap-x-3 gap-y-1 grid-cols-[minmax(0,1fr)_auto] sm:grid-cols-[minmax(0,12rem)_minmax(0,1fr)_2rem]", onPick && "hover:bg-panel2", active === r.key && "bg-accent-soft")}>
            <span className="min-w-0 truncate text-[13px]" title={r.label}>{r.label}</span>
            <span className="num text-right text-[13px] font-semibold sm:order-3">{tot(r)}</span>
            <span className="block col-span-2 sm:col-span-1 sm:order-2" style={{ width: `${(100 * tot(r)) / max}%`, minWidth: 8 }}>
              <SegBar height={10} delay={`${0.05 + i * 0.03}s`} label={`${r.negative} negative, ${r.mixed} mixed, ${r.positive} positive`}
                segs={(["negative", "mixed", "positive"] as const).map((k) => ({ key: k, value: r[k], color: POLARITY_TOKEN[k], title: `${k}: ${r[k]}` }))} />
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}
