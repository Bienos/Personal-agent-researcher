import clsx from "clsx";
import { Check, Copy } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Button, Tag, type Tone } from "../../components/ui";

/** Shared pieces for the Evaluation Lab and Engineering Proposals workspaces. */

export const SUITE_LABEL: Record<string, string> = {
  doddy_core: "DODDY core",
  memory: "Memory",
  proactivity: "Proactivity",
  reliability: "Reliability",
  safety_permissions: "Safety & permissions",
  cost_latency: "Cost & latency",
};

export const METRIC_LABEL: Record<string, string> = {
  completion: "Completion",
  trusted_execution: "Trusted execution",
  false_completion: "False completion",
  memory_accuracy: "Memory accuracy",
  proactivity_precision: "Proactivity precision",
  proactivity_recall: "Proactivity recall",
  pass_k: "pass^k",
  consistency: "Consistency",
  latency: "Latency",
  recovery: "Recovery",
  cost_per_success: "Cost per successful task",
};

/** Metrics where a lower value is better (used only to colour the value, never to rank products). */
export const LOWER_IS_BETTER = new Set(["false_completion"]);

/** Blue is for what to add or keep, red for what to take out, gray for neutral, striped for "not settled yet". */
export const VERDICT_TONE: Record<string, Tone> = { build: "pos", improve: "soft", simplify: "mid", remove: "neg", investigate: "gap" };
export const STATUS_TONE: Record<string, Tone> = { proposed: "mid", accepted: "soft", in_progress: "gap", done: "pos", rejected: "neg" };

export const label = (s?: string | null) => (s ?? "").replace(/_/g, " ");

export function VerdictPill({ verdict }: { verdict: string }) {
  return <Tag tone={VERDICT_TONE[verdict] ?? "mid"}>{verdict}</Tag>;
}

export function ProposalStatusPill({ status }: { status: string }) {
  return <Tag tone={STATUS_TONE[status] ?? "mid"}>{label(status)}</Tag>;
}

export const fmtRate = (v?: number | null) => (v === null || v === undefined ? "—" : `${(v * 100).toFixed(1)}%`);

export type Rate = { value: number | null; k?: number; n: number; ci_low?: number | null; ci_high?: number | null; small_sample: boolean; formula?: string };

/** A rate with its Wilson 95% interval, the k/n it came from, and a small-sample flag. Never shows a value without n. */
export function RateValue({ r, metric, compact }: { r?: Rate | null; metric?: string; compact?: boolean }) {
  if (!r || r.value === null || r.value === undefined) {
    return <span className="text-faint" title={r?.formula}>no data{r && r.n === 0 ? " (n = 0)" : ""}</span>;
  }
  const lowerBetter = metric ? LOWER_IS_BETTER.has(metric) : false;
  return (
    <div className={clsx("min-w-[9rem]", compact && "min-w-[7rem]")} title={r.formula}>
      <div className="flex items-baseline gap-1.5 flex-wrap">
        <span className={clsx("num font-semibold", compact ? "text-[13px]" : "text-[15px]",
          lowerBetter && r.value > 0 && "text-neg")}>{fmtRate(r.value)}</span>
        {r.k !== undefined && <span className="num text-[11px] text-faint">{r.k}/{r.n}</span>}
        {r.small_sample && <SmallSample n={r.n} />}
      </div>
      {r.ci_low !== null && r.ci_low !== undefined && r.ci_high !== null && r.ci_high !== undefined && (
        <IntervalBar low={r.ci_low} high={r.ci_high} value={r.value} />
      )}
    </div>
  );
}

export function SmallSample({ n }: { n: number }) {
  return <Tag tone="gap" title={`Fewer than 20 observations (n = ${n}): the interval is wide and the value can move a lot with more runs.`}>small sample</Tag>;
}

/** Horizontal 0–100% track showing the Wilson 95% interval and the point estimate. */
export function IntervalBar({ low, high, value }: { low: number; high: number; value: number }) {
  return (
    <div className="mt-1">
      <div className="relative h-1.5 rounded-full" style={{ background: "var(--line)" }} aria-hidden>
        <div className="absolute h-full rounded-full" style={{ left: `${low * 100}%`, width: `${Math.max(0.5, (high - low) * 100)}%`, background: "color-mix(in srgb, var(--viz) 38%, transparent)" }} />
        <div className="absolute -top-0.5 h-2.5 w-0.5" style={{ left: `calc(${value * 100}% - 1px)`, background: "var(--viz)" }} />
      </div>
      <div className="num text-[10.5px] text-faint mt-0.5">95% CI {fmtRate(low)} – {fmtRate(high)}</div>
    </div>
  );
}

export function CopyButton({ text, label: lbl = "Copy", disabled }: { text: string | (() => Promise<string>); label?: string; disabled?: boolean }) {
  const [done, setDone] = useState<"ok" | "err" | null>(null);
  const run = async () => {
    try {
      const t = typeof text === "string" ? text : await text();
      await navigator.clipboard.writeText(t);
      setDone("ok");
    } catch {
      setDone("err");
    }
    setTimeout(() => setDone(null), 1800);
  };
  return (
    <Button size="sm" onClick={run} disabled={disabled} title="Copy to clipboard">
      {done === "ok" ? <Check size={12} /> : <Copy size={12} />}
      {done === "ok" ? "Copied" : done === "err" ? "Copy failed: select the text" : lbl}
    </Button>
  );
}

/** Collapsible section used for evidence drill-down. */
export function Section({ title, count, children, defaultOpen = false }: { title: ReactNode; count?: number; children: ReactNode; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="border border-line rounded-lg">
      <button className="w-full flex items-center justify-between px-3 py-2 text-left text-[13px] font-medium hover:bg-panel2 rounded-lg"
        aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <span>{title}{count !== undefined && <span className="num text-faint font-normal ml-1.5">({count})</span>}</span>
        <span className="text-faint text-[11px]">{open ? "hide" : "show"}</span>
      </button>
      {open && <div className="px-3 pb-3 pt-1 text-[12.5px] space-y-1.5">{children}</div>}
    </div>
  );
}

export function KV({ k, children }: { k: ReactNode; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[9rem_1fr] gap-2 text-[12.5px]">
      <div className="text-faint">{k}</div>
      <div className="min-w-0 break-words">{children}</div>
    </div>
  );
}

export function Json({ value, max = 420 }: { value: unknown; max?: number }) {
  return (
    <pre className="text-[11.5px] font-mono bg-panel2 border border-line rounded-lg p-2.5 overflow-auto scroll-thin whitespace-pre-wrap break-words" style={{ maxHeight: max }}>
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

export function List({ items, empty = "none recorded" }: { items?: ReactNode[] | null; empty?: string }) {
  if (!items?.length) return <span className="text-faint">{empty}</span>;
  return <ul className="list-disc pl-4 space-y-0.5">{items.map((x, i) => <li key={i}>{x}</li>)}</ul>;
}

export function Path({ p }: { p: string }) {
  return <code className="font-mono text-[11.5px] bg-panel2 rounded px-1 py-0.5 break-all">{p}</code>;
}
