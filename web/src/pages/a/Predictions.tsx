import { Plus, RefreshCw } from "lucide-react";
import { useState } from "react";
import { Badge, Bar, Button, Card, CategoryPill, Empty, Input, Note, Q, Tag, Textarea, type Tone } from "../../components/ui";
import { Fig, Hero } from "../../components/viz";
import { useApi, useApiMutation } from "../../lib/api";
import { fmtDate, pct } from "../../lib/format";
import { useProducts } from "./ProductPicker";
import { Field } from "./shared";

/** Outcome as a marker plus its word: correct blue, incorrect red, partial light blue, void gray. */
const OUTCOME_TONE: Record<string, Tone> = { correct: "pos", incorrect: "neg", partial: "soft", void: "mid" };

export function Predictions() {
  const q = useApi<any>("/api/forecasts");
  const { data: products } = useProducts();
  const inv = ["/api/predictions", "/api/forecasts", "/api/evolution"];
  const add = useApiMutation("POST", () => "/api/predictions", inv);
  const resolve = useApiMutation("POST", (b: any) => `/api/predictions/${b.id}/resolve`, inv);
  const run = useApiMutation("POST", () => "/api/forecasts/run", inv);
  const [method, setMethod] = useState("");
  const blank = { statement: "", probability: "0.6", resolve_by: "", basis: "", entity_id: "", evidence: "" };
  const [f, setF] = useState(blank);
  const p = Number(f.probability);
  const valid = f.statement.trim().length >= 5 && f.probability !== "" && p >= 0 && p <= 1;

  return (
    <div className="grid xl:grid-cols-3 gap-4">
      <div className="xl:col-span-2 space-y-4">
        <Q q={q} rows={6}>
          {(d) => (
            <>
              <div className="space-y-5" data-testid="pred-kpis">
                <Hero value={d.items.length}>predictions<div className="text-[12px] text-faint">{d.open} open · forecasts, never facts</div></Hero>
                <div className="grid grid-cols-2 md:grid-cols-4 gap-x-8 gap-y-5">
                  <Fig n={d.resolved} label="resolved and scored" hint="correct or incorrect only" />
                  {Object.entries(d.accuracy_by_method).slice(0, 2).map(([m, a]: any) => (
                    <Fig key={m} n={a.brier} label={`Brier score · ${m}`} hint={`n=${a.n} · hit rate ${pct(a.hit_rate)}${a.small_sample ? " · small sample" : ""}`} />))}
                  {!Object.keys(d.accuracy_by_method).length && <Fig n="—" label="Brier score" hint="appears once predictions resolve · 0.25 = coin-flip" />}
                </div>
              </div>
              <Card title="How these forecasts are made" actions={<Button size="sm" disabled={run.isPending} onClick={() => run.mutate({} as any)}><RefreshCw size={12} className={run.isPending ? "animate-spin" : ""} />Generate & resolve now</Button>}>
                <pre className="text-[11.5px] text-dim whitespace-pre-wrap">{(d.methods ?? "").trim()}</pre>
                {run.data && <div className="text-[12px] mt-2">Generated {JSON.stringify((run.data as any).generated)} · resolved {JSON.stringify((run.data as any).resolved)}</div>}
                {run.error && <div className="text-neg text-[12px] mt-2">{run.error.message}</div>}
              </Card>
              {d.resolved > 0 && (
                <Card title="Calibration" subtitle="Predicted probability vs observed frequency, per probability bin (resolved predictions only)">
                  <div className="flex flex-wrap gap-x-5 gap-y-1 text-[11.5px] text-dim mb-3">
                    <span className="flex items-center gap-1.5"><span className="inline-block h-1.5 w-4 rounded-full" style={{ background: "var(--viz-gray)" }} />predicted</span>
                    <span className="flex items-center gap-1.5"><span className="inline-block h-1.5 w-4 rounded-full" style={{ background: "var(--viz)" }} />observed</span>
                    <span className="text-faint">a bin is well calibrated when the two bars are the same length</span>
                  </div>
                  <ul className="space-y-3" data-testid="pred-calibration">
                    {d.calibration.map((b: any) => (
                      <li key={b.bin} className="grid grid-cols-[7rem_minmax(0,1fr)_7rem] items-center gap-3 text-[12.5px]">
                        <span className="num">{b.bin} <span className="text-faint">n={b.n}</span></span>
                        <div className="space-y-1">
                          <Bar value={b.predicted} color="var(--viz-gray)" />
                          <Bar value={b.observed} color="var(--viz)" />
                        </div>
                        <span className="num text-dim text-right">{pct(b.predicted)} → {pct(b.observed)}</span>
                      </li>
                    ))}
                  </ul>
                </Card>
              )}
              <Card title="Prediction log" subtitle="Forecasts are labelled predictions, never facts. Model forecasts carry a method, a basis and a machine-checkable resolution rule and resolve automatically; analyst forecasts are resolved by hand."
                actions={<select aria-label="Filter by method" value={method} onChange={(e) => setMethod(e.target.value)} className="bg-panel border border-line rounded-lg px-2 py-1 text-[12px] text-ink">
                  <option value="">All methods</option>
                  {[...new Set(d.items.map((x: any) => x.method ?? "analyst"))].map((m: any) => <option key={m} value={m}>{m}</option>)}
                </select>}>
                {!d.items.length ? <Empty title="No predictions yet">Record a forecast with a probability and resolve-by date; accuracy and Brier score appear once resolved.</Empty> : (
                  <ul className="space-y-2">
                    {d.items.filter((x: any) => !method || (x.method ?? "analyst") === method).slice(0, 200).map((x: any) => {
                      const overdue = !x.outcome && x.resolve_by && x.resolve_by < new Date().toISOString().slice(0, 10);
                      return (
                        <li key={x.id} className="border border-dashed border-line rounded-lg p-3">
                          <div className="flex flex-wrap items-center gap-1.5 mb-1">
                            <CategoryPill category="prediction" />
                            <span className="num font-semibold">{Math.round(x.probability * 100)}%</span>
                            {x.entity_id && <Badge>{x.entity_name ?? x.entity_id.replace(/^product:/, "")}</Badge>}
                            <Badge>{x.method ?? "analyst"}</Badge>
                            <span className="text-[11.5px] text-faint">made {fmtDate(x.made_at)} · resolve by {fmtDate(x.resolve_by)}</span>
                            {overdue && <Tag tone="neg">overdue</Tag>}
                            {x.outcome && <Tag tone={OUTCOME_TONE[x.outcome] ?? "mid"}>{x.outcome} · {fmtDate(x.resolved_at)}</Tag>}
                          </div>
                          <div className="text-[13px]">{x.statement}</div>
                          {x.basis && <div className="text-[12px] text-dim mt-0.5">Basis: {x.basis}</div>}
                          {x.resolution_rule && <div className="text-[11.5px] text-faint mt-0.5">Auto-resolves: {x.resolution_rule.type?.replace(/_/g, " ")} between {x.resolution_rule.after ?? "now"} and {x.resolution_rule.by}</div>}
                          {x.evidence?.length > 0 && <div className="flex flex-wrap gap-2 mt-1">{x.evidence.map((u: string) => /^https?:/.test(u) ?
                            <a key={u} href={u} target="_blank" rel="noopener noreferrer" className="text-[12px] hover:underline break-all">{u} ↗</a> : <Badge key={u}>{u}</Badge>)}</div>}
                          {!x.outcome && !x.resolution_rule && (
                            <div className="flex flex-wrap gap-1.5 mt-2" role="group" aria-label="Resolve prediction">
                              {(["correct", "incorrect", "partial", "void"] as const).map((o) => (
                                <Button key={o} size="sm" disabled={resolve.isPending} onClick={() => resolve.mutate({ id: x.id, body: { outcome: o } })}>{o}</Button>
                              ))}
                            </div>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                )}
                {resolve.error && <div className="text-neg text-[12px] mt-2">{resolve.error.message}</div>}
              </Card>
            </>
          )}
        </Q>
      </div>
      <Card title={<span className="flex items-center gap-1.5"><Plus size={13} />Add prediction</span>} subtitle="Clearly labelled as a forecast — never shown as a fact.">
        <form className="space-y-3" onSubmit={(e) => {
          e.preventDefault();
          if (!valid) return;
          add.mutate({
            statement: f.statement.trim(), probability: p, resolve_by: f.resolve_by || null, basis: f.basis || null,
            entity_id: f.entity_id ? `product:${f.entity_id}` : null, evidence: f.evidence.split(/\s+/).filter(Boolean),
          } as any, { onSuccess: () => setF(blank) });
        }}>
          <Field label="Statement"><Textarea rows={3} required minLength={5} value={f.statement} onChange={(e) => setF({ ...f, statement: e.target.value })} placeholder="e.g. Product X will launch phone-call agents in the EU before 2027-06-30" /></Field>
          <div className="grid grid-cols-2 gap-2">
            <Field label="Probability (0–1)"><Input type="number" min={0} max={1} step={0.05} required value={f.probability} onChange={(e) => setF({ ...f, probability: e.target.value })} /></Field>
            <Field label="Resolve by"><Input type="date" value={f.resolve_by} onChange={(e) => setF({ ...f, resolve_by: e.target.value })} /></Field>
          </div>
          <Field label="Product (optional)">
            <select value={f.entity_id} onChange={(e) => setF({ ...f, entity_id: e.target.value })} className="bg-panel border border-line rounded-lg px-2 py-1.5 text-[13px] text-ink">
              <option value="">— none —</option>
              {(products ?? []).map((x) => <option key={x.slug} value={x.slug}>{x.name}</option>)}
            </select>
          </Field>
          <Field label="Basis"><Textarea rows={2} value={f.basis} onChange={(e) => setF({ ...f, basis: e.target.value })} placeholder="Why — which signals support this forecast" /></Field>
          <Field label="Evidence URLs (space-separated)"><Input value={f.evidence} onChange={(e) => setF({ ...f, evidence: e.target.value })} placeholder="https://…" /></Field>
          {!valid && f.probability !== "" && (p < 0 || p > 1) && <Note>Probability must be between 0 and 1.</Note>}
          {add.error && <div className="text-neg text-[12px]">{add.error.message}</div>}
          <Button type="submit" variant="primary" disabled={!valid || add.isPending}>Record prediction</Button>
        </form>
      </Card>
    </div>
  );
}
