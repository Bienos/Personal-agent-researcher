import clsx from "clsx";
import { Check, Copy, X } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Tag, type Tone } from "../../components/ui";

/** Shared helpers for the B-set of workspace pages (architecture, memory lab, library, ops...). */

/** Severity is ordinal and bad, so it is one red in four strengths (the word is always written); low and info are gray. */
export const SEVERITY_MARK: Record<string, string> = {
  critical: "var(--viz-neg)",
  high: "color-mix(in srgb, var(--viz-neg) 70%, transparent)",
  medium: "color-mix(in srgb, var(--viz-neg) 40%, transparent)",
  low: "var(--viz-gray)",
  info: "var(--viz-gray)",
};

export function SeverityBadge({ level, prefix }: { level?: string | null; prefix?: string }) {
  const l = (level ?? "unknown").toLowerCase();
  return <Tag mark={SEVERITY_MARK[l]} tone={SEVERITY_MARK[l] ? undefined : "gap"}>{prefix ? `${prefix} ` : ""}{l}</Tag>;
}

export const JOB_STATUS_TONE: Record<string, Tone> = { queued: "mid", running: "gap", succeeded: "pos", failed: "neg", cancelled: "mid", partial: "soft" };

export function JobStatus({ status }: { status?: string | null }) {
  return <Tag tone={JOB_STATUS_TONE[status ?? ""] ?? "mid"}>{status ?? "—"}</Tag>;
}

/** Side drawer (right) with backdrop, Escape-to-close and an accessible label. */
export function Drawer({ open, onClose, title, children, width = "max-w-2xl", actions }: {
  open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; width?: string; actions?: ReactNode;
}) {
  useEsc(open, onClose);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-40 flex justify-end" role="dialog" aria-modal="true" aria-label={typeof title === "string" ? title : "Details"}>
      <div className="absolute inset-0 bg-black/40" onClick={onClose} />
      <aside className={clsx("relative w-full h-full bg-panel border-l border-line overflow-y-auto scroll-thin p-5", width)}>
        <div className="flex items-start justify-between gap-3 mb-4">
          <h2 className="font-semibold leading-snug">{title}</h2>
          <div className="flex items-center gap-1.5 shrink-0">
            {actions}
            <button aria-label="Close" onClick={onClose} className="p-1 rounded hover:bg-panel2"><X size={16} /></button>
          </div>
        </div>
        {children}
      </aside>
    </div>
  );
}

/** Centered modal. */
export function Modal({ open, onClose, title, children, actions }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; actions?: ReactNode }) {
  useEsc(open, onClose);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-label={typeof title === "string" ? title : "Dialog"}>
      <div className="absolute inset-0 bg-black/50" onClick={onClose} />
      <div className="relative w-full max-w-3xl max-h-[88vh] flex flex-col bg-panel border border-line rounded-xl shadow-xl">
        <div className="flex items-center justify-between gap-3 px-4 py-3 border-b border-line">
          <h2 className="font-semibold">{title}</h2>
          <div className="flex items-center gap-1.5">
            {actions}
            <button aria-label="Close" onClick={onClose} className="p-1 rounded hover:bg-panel2"><X size={16} /></button>
          </div>
        </div>
        <div className="overflow-y-auto scroll-thin p-4">{children}</div>
      </div>
    </div>
  );
}

function useEsc(open: boolean, onClose: () => void) {
  useEffect(() => {
    if (!open) return;
    const h = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [open, onClose]);
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState<"ok" | "err" | null>(null);
  return (
    <button type="button" aria-label={label}
      onClick={async () => {
        try { await navigator.clipboard.writeText(text); setDone("ok"); } catch { setDone("err"); }
        setTimeout(() => setDone(null), 1800);
      }}
      className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-panel hover:bg-panel2 px-2 py-1 text-[12px]">
      {done === "ok" ? <Check size={12} className="text-emerald-500" /> : <Copy size={12} />}
      {done === "ok" ? "Copied" : done === "err" ? "Copy failed — select text manually" : label}
    </button>
  );
}

/** Scrollable data table container. */
export function TableWrap({ children, maxH = "max-h-[560px]" }: { children: ReactNode; maxH?: string }) {
  return <div className={clsx("overflow-auto scroll-thin", maxH)}>{children}</div>;
}

export function SectionTitle({ children }: { children: ReactNode }) {
  return <h3 className="text-[11.5px] uppercase tracking-wide text-faint mb-1.5">{children}</h3>;
}

export function KV({ k, children }: { k: ReactNode; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[120px_1fr] gap-2 text-[12.5px] py-0.5">
      <div className="text-faint">{k}</div>
      <div className="min-w-0 break-words">{children}</div>
    </div>
  );
}

export function MutationError({ error }: { error?: { message: string; status?: number } | null }) {
  if (!error) return null;
  const st = (error as any).status;
  return (
    <div role="alert" className="text-[12px] text-red-500 border border-red-500/30 bg-red-500/5 rounded-lg px-2.5 py-1.5">
      {st ? `HTTP ${st}: ` : ""}{error.message}
      {(st === 401 || st === 403) && <span className="text-dim"> — writes require a local (loopback) session or a valid token.</span>}
    </div>
  );
}

export function Json({ value }: { value: unknown }) {
  return (
    <pre className="num text-[11.5px] bg-panel2 border border-line rounded-lg p-2.5 overflow-auto scroll-thin max-h-80 whitespace-pre-wrap break-all">
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

export function parseJsonList(v: unknown): string[] {
  if (Array.isArray(v)) return v.map(String);
  if (typeof v === "string" && v.trim().startsWith("[")) {
    try { const j = JSON.parse(v); return Array.isArray(j) ? j.map(String) : []; } catch { return []; }
  }
  return [];
}

export const isUrl = (s: string) => /^https?:\/\//i.test(s);

export const fmtNum = (n?: number | null) => (n === null || n === undefined ? "—" : n.toLocaleString());

export function fmtInterval(s?: number | null) {
  if (!s && s !== 0) return "—";
  if (s < 3600) return `${Math.round(s / 60)}m`;
  if (s < 86400 * 2) return `${+(s / 3600).toFixed(1)}h`;
  return `${+(s / 86400).toFixed(1)}d`;
}

/** Group an array by key. */
export function groupBy<T>(xs: T[], f: (x: T) => string): Record<string, T[]> {
  const o: Record<string, T[]> = {};
  for (const x of xs) (o[f(x)] ??= []).push(x);
  return o;
}
