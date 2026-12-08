import { Plus } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Card, CategoryPill, Empty, Input, Note, Q, Stat, Textarea } from "../../components/ui";
import { useApi, useApiMutation } from "../../lib/api";
import { fmtDate, pct } from "../../lib/format";
import { useProducts } from "./ProductPicker";
import { Field } from "./shared";

const OUTCOME_COLOR: Record<string, string> = { correct: "#16a34a", incorrect: "#dc2626", partial: "#d97706", void: "#64748b" };

export function Predictions() {
  const q = useApi<any>("/api/predictions");
  const { data: products } = useProducts();
  const add = useApiMutation("POST", () => "/api/predictions", ["/api/predictions", "/api/evolution"]);
  const resolve = useApiMutation("POST", (b: any) => `/api/predictions/${b.id}/resolve`, ["/api/predictions", "/api/evolution"]);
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
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                <Stat label="Predictions" value={d.items.length} hint={`${d.items.filter((x: any) => !x.outcome).length} open`} />
                <Stat label="Resolved (scored)" value={d.resolved} hint="correct / incorrect only" />
                <Stat label="Accuracy" value={pct(d.accuracy)} hint={d.resolved ? `n=${d.resolved}` : "no resolved predictions"} />
                <Stat label="Brier score" value={d.brier ?? "—"} hint="lower is better · 0.25 = coin-flip" />
              </div>
              <Card title="Prediction log" subtitle="Forecasts are analyst judgments, not facts. Resolve them when the resolve-by date passes.">
                {!d.items.length ? <Empty title="No predictions yet">Record a forecast with a probability and resolve-by date; accuracy and Brier score appear once resolved.</Empty> : (
                  <ul className="space-y-2">
                    {d.items.map((x: any) => {
                      const overdue = !x.outcome && x.resolve_by && x.resolve_by < new Date().toISOString().slice(0, 10);
                      return (
                        <li key={x.id} className="border border-dashed border-pink-500/40 rounded-lg p-3">
                          <div className="flex flex-wrap items-center gap-1.5 mb-1">
                            <CategoryPill category="prediction" />
                            <span className="num font-semibold">{Math.round(x.probability * 100)}%</span>
                            {x.entity_id && <Badge>{x.entity_id.replace(/^product:/, "")}</Badge>}
                            <span className="text-[11.5px] text-faint">made {fmtDate(x.made_at)} · resolve by {fmtDate(x.resolve_by)}</span>
                            {overdue && <Badge color="#dc2626">overdue</Badge>}
                            {x.outcome && <Badge color={OUTCOME_COLOR[x.outcome]}>{x.outcome} · {fmtDate(x.resolved_at)}</Badge>}
                          </div>
                          <div className="text-[13px]">{x.statement}</div>
                          {x.basis && <div className="text-[12px] text-dim mt-0.5">Basis: {x.basis}</div>}
                          {x.evidence?.length > 0 && <div className="flex flex-wrap gap-2 mt-1">{x.evidence.map((u: string) => /^https?:/.test(u) ?
                            <a key={u} href={u} target="_blank" rel="noopener noreferrer" className="text-[12px] hover:underline break-all">{u} ↗</a> : <Badge key={u}>{u}</Badge>)}</div>}
                          {!x.outcome && (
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
                {resolve.error && <div className="text-red-500 text-[12px] mt-2">{resolve.error.message}</div>}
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
          {add.error && <div className="text-red-500 text-[12px]">{add.error.message}</div>}
          <Button type="submit" variant="primary" disabled={!valid || add.isPending}>Record prediction</Button>
        </form>
      </Card>
    </div>
  );
}
