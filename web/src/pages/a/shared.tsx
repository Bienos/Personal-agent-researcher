import clsx from "clsx";
import type { ReactNode } from "react";

/** "product:xyz" -> "xyz" */
export const slugOf = (id?: string | null) => (id ?? "").replace(/^product:/, "");

/** Convergence signal as a tag tone: differentiating is blue (few products have it), contested light blue, commoditising gray (most do). */
export const SIGNAL_TONE: Record<string, "pos" | "soft" | "mid"> = { differentiating: "pos", contested: "soft", commoditising: "mid" };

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
