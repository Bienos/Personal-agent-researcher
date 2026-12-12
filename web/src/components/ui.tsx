import clsx from "clsx";
import { AlertTriangle, Inbox, Loader2, RefreshCw } from "lucide-react";
import type { ReactNode } from "react";
import { CATEGORY_META, STATUS_META } from "../lib/format";
import { safeHref } from "../lib/format";
import { bucketOf, CAP_BUCKETS } from "./CapStatus";
import { Dot, HATCH, STRIPE } from "./viz";

export function PageHeader({ title, subtitle, actions, icon }: { title: string; subtitle?: ReactNode; actions?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-3 mb-5">
      <div>
        <h1 className="text-xl font-semibold tracking-tight flex items-center gap-2">
          {icon}
          {title}
        </h1>
        {subtitle && <p className="text-dim mt-1 max-w-3xl">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2 items-center">{actions}</div>}
    </div>
  );
}

export function Card({ title, actions, children, className, pad = true, subtitle }: {
  title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; pad?: boolean; subtitle?: ReactNode;
}) {
  return (
    <section className={clsx("bg-panel border border-line rounded-xl overflow-hidden", className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-2 px-4 py-2.5 border-b border-line">
          <div>
            <h2 className="text-[13px] font-semibold">{title}</h2>
            {subtitle && <div className="text-[11.5px] text-faint">{subtitle}</div>}
          </div>
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={clsx(pad && "p-4")}>{children}</div>
    </section>
  );
}

export function Badge({ children, color, className, title }: { children: ReactNode; color?: string; className?: string; title?: string }) {
  return (
    <span title={title} className={clsx("inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-medium border whitespace-nowrap", className)}
      style={color ? { color, borderColor: color + "55", background: color + "14" } : { borderColor: "var(--line)" }}>
      {children}
    </span>
  );
}

/** A neutral outline with a marker: the words carry the meaning, the marker says how firm it is (never colour alone). */
function Pill({ marker, children, title }: { marker: string | null; children: ReactNode; title?: string }) {
  return (
    <span title={title} className="inline-flex items-center gap-1.5 rounded-md border border-line px-1.5 py-0.5 text-[11px] font-medium whitespace-nowrap">
      {marker ? <Dot color={marker} /> : <span className="inline-block w-2.5 h-2.5 rounded-full shrink-0 border border-dashed border-faint" />}{children}
    </span>
  );
}

export type Tone = "pos" | "soft" | "mid" | "neg" | "gap";
const TONE_MARK: Record<Tone, string> = { pos: "var(--viz)", soft: "var(--viz-soft)", mid: "var(--viz-gray)", neg: "var(--viz-neg)", gap: STRIPE };
/** A neutral outline. The words carry the meaning; the optional marker adds direction (blue, red, gray) or firmness (striped = open or assumed). */
export function Tag({ tone, mark, children, title, className }: { tone?: Tone; mark?: string; children: ReactNode; title?: string; className?: string }) {
  return (
    <span title={title} className={clsx("inline-flex items-center gap-1.5 rounded-md border border-line px-1.5 py-0.5 text-[11px] font-medium whitespace-nowrap", className)}>
      {(mark || tone) && <Dot color={mark ?? TONE_MARK[tone!]} />}{children}
    </span>
  );
}

/** Capability status. Same four groups as the matrix: documented or observed is solid blue, partial or planned is light blue,
 *  stated as unsupported is gray, not stated is hatched. DODDY's own inventory statuses map the same way (missing is red: it is absent). */
export function StatusPill({ status }: { status?: string | null }) {
  const m = STATUS_META[status ?? "unknown"] ?? STATUS_META.unknown;
  const own: Record<string, string> = { implemented: "var(--viz)", experimental: "var(--viz-soft)", missing: "var(--viz-neg)" };
  const b = bucketOf(status ?? "unknown");
  const marker = own[status ?? ""] ?? (b ? CAP_BUCKETS.find((x) => x.id === b)!.color : null);
  return <Pill marker={marker} title={m.label}>{m.label}</Pill>;
}

/** Evidence category, marked by how firm the evidence is: measured or confirmed is solid blue, reported by someone is gray,
 *  inferred or predicted is striped (assumed), unknown is an empty ring. The category's own name is always written. */
const CATEGORY_MARK: Record<string, string> = {
  confirmed_fact: "var(--viz)", independent_observation: "var(--viz)", scientific_finding: "var(--viz)",
  vendor_claim: "var(--viz-gray)", third_party_report: "var(--viz-gray)", user_experience: "var(--viz-gray)",
  inference: STRIPE, prediction: STRIPE, hypothesis: STRIPE,
};
/** How an evidence category is drawn in a chart: by how firm it is, not by a hue of its own (the same encoding as CategoryPill).
 *  Solid blue = measured or confirmed, gray = somebody's claim, striped = inference or forecast, hatched = unknown. */
export const categoryFill = (category?: string | null): string => CATEGORY_MARK[category ?? ""] ?? HATCH;
/** Stacked category bars list the measured ones first, then claims, then assumed, then unknown, so equal fills sit together. */
export const categoryRank = (category?: string | null): number => {
  const f = categoryFill(category);
  return f === "var(--viz)" ? 0 : f === "var(--viz-gray)" ? 1 : f === STRIPE ? 2 : 3;
};
export const byFirmness = <T,>(items: T[], key: (t: T) => string): T[] => [...items].sort((a, b) => categoryRank(key(a)) - categoryRank(key(b)));
export const CATEGORY_KEY = "solid blue = measured or confirmed · gray = someone's claim · striped = inference or forecast · hatched = unknown";

export function CategoryPill({ category }: { category?: string | null }) {
  const m = CATEGORY_META[category ?? "unknown"] ?? CATEGORY_META.unknown;
  return <Pill marker={CATEGORY_MARK[category ?? ""] ?? null} title={m.label}>{m.label}</Pill>;
}

export function Button({ children, onClick, variant = "default", disabled, type = "button", title, className, size = "md", "aria-label": ariaLabel }: {
  children: ReactNode; onClick?: () => void; variant?: "default" | "primary" | "ghost" | "danger"; disabled?: boolean;
  type?: "button" | "submit"; title?: string; className?: string; size?: "sm" | "md"; "aria-label"?: string;
}) {
  return (
    <button type={type} title={title} aria-label={ariaLabel} onClick={onClick} disabled={disabled}
      className={clsx("inline-flex items-center gap-1.5 rounded-lg border font-medium transition disabled:opacity-50 disabled:cursor-not-allowed",
        size === "sm" ? "px-2 py-1 text-[12px]" : "px-3 py-1.5 text-[13px]",
        variant === "primary" && "bg-accent text-white border-accent hover:opacity-90",
        variant === "default" && "bg-panel border-line hover:bg-panel2",
        variant === "ghost" && "border-transparent hover:bg-panel2 text-dim",
        variant === "danger" && "border-neg/40 text-neg hover:bg-neg/10", className)}>
      {children}
    </button>
  );
}

export function Loading({ rows = 4, label }: { rows?: number; label?: string }) {
  return (
    <div className="space-y-2" role="status" aria-live="polite" aria-label={label ?? "Loading"}>
      {Array.from({ length: rows }).map((_, i) => <div key={i} className="skeleton h-5" style={{ width: `${90 - i * 9}%` }} />)}
    </div>
  );
}

export function Spinner() {
  return <Loader2 className="animate-spin" size={14} />;
}

export function Empty({ title = "Nothing here yet", children }: { title?: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center text-center py-10 text-dim">
      <Inbox size={22} className="mb-2 text-faint" />
      <div className="font-medium">{title}</div>
      {children && <div className="text-[12.5px] mt-1 max-w-md">{children}</div>}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex items-start gap-3 rounded-lg border border-neg/30 bg-neg/5 p-3 text-[12.5px]">
      <AlertTriangle size={16} className="text-neg mt-0.5" />
      <div className="flex-1">
        <div className="font-medium text-neg">Could not load data</div>
        <div className="text-dim">{String((error as any)?.message ?? error)}</div>
      </div>
      {onRetry && <Button size="sm" onClick={onRetry}><RefreshCw size={12} />Retry</Button>}
    </div>
  );
}

/** Wraps a react-query result with consistent loading / error / empty states. */
export function Q<T>({ q, children, empty, isEmpty, rows }: {
  q: { data?: T; isLoading: boolean; error: unknown; refetch: () => any };
  children: (d: T) => ReactNode; empty?: ReactNode; isEmpty?: (d: T) => boolean; rows?: number;
}) {
  if (q.isLoading) return <Loading rows={rows} />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  if (q.data === undefined) return null;
  if (isEmpty?.(q.data)) return <>{empty ?? <Empty />}</>;
  return <>{children(q.data)}</>;
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: ReactNode }[]; value: T; onChange: (t: T) => void }) {
  return (
    <div role="tablist" className="flex gap-1 border-b border-line mb-4 overflow-x-auto">
      {tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={value === t.id} onClick={() => onChange(t.id)}
          className={clsx("px-3 py-2 text-[13px] -mb-px border-b-2 whitespace-nowrap",
            value === t.id ? "border-accent text-ink font-medium" : "border-transparent text-dim hover:text-ink")}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function Input(props: React.InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={clsx("bg-panel border border-line rounded-lg px-2.5 py-1.5 text-[13px] outline-none focus:border-accent", props.className)} />;
}

export function Select({ value, onChange, options, label, className }: {
  value: string; onChange: (v: string) => void; options: { value: string; label: string }[]; label?: ReactNode; className?: string;
}) {
  return (
    <label className={clsx("inline-flex items-center gap-1.5 text-[12.5px] text-dim", className)}>
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)}
        className="bg-panel border border-line rounded-lg px-2 py-1.5 text-[13px] text-ink outline-none focus:border-accent">
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    </label>
  );
}

export function Textarea(props: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...props} className={clsx("w-full bg-panel border border-line rounded-lg px-2.5 py-1.5 text-[13px] outline-none focus:border-accent", props.className)} />;
}

export function SourceLink({ url, label }: { url?: string | null; label?: string }) {
  if (!url) return null;
  const href = safeHref(url);
  if (!href) return <span className="text-[12px] break-all text-faint" title="not an http(s) link">{label ?? url}</span>;
  let h = url;
  try { h = new URL(url).hostname.replace(/^www\./, ""); } catch { /* keep */ }
  return <a href={href} target="_blank" rel="noopener noreferrer" className="hover:underline text-[12px] break-all">{label ?? h} ↗</a>;
}

export function Bar({ value, max = 1, color = "var(--viz)" }: { value: number; max?: number; color?: string }) {
  const w = Math.max(0, Math.min(100, (value / (max || 1)) * 100));
  return (
    <div className="h-1.5 rounded-full overflow-hidden w-full" style={{ background: "var(--line)" }} aria-hidden>
      <div className="h-full rounded-full" style={{ width: `${w}%`, background: color }} />
    </div>
  );
}

export function Note({ children }: { children: ReactNode }) {
  return <div className="text-[12px] text-dim bg-panel2 border border-line rounded-lg px-3 py-2">{children}</div>;
}
