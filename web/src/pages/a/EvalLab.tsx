import { FlaskConical } from "lucide-react";
import { useState } from "react";
import { ExportButton } from "../../components/Actions";
import { Button, Card, Empty, Input, Note, Q, SourceLink, Tag, Textarea, type Tone } from "../../components/ui";
import { Dot, Fig } from "../../components/viz";
import { useApi, useApiMutation } from "../../lib/api";
import { fmtDate, pct } from "../../lib/format";
import { ProductSelect, useProducts } from "./ProductPicker";
import { Field, Table } from "./shared";

const OUTCOMES = ["success", "trusted_success", "partial", "failure", "false_completion", "blocked"] as const;
const OUTCOME_TONE: Record<string, Tone> = { success: "pos", trusted_success: "pos", partial: "soft", failure: "neg", false_completion: "neg", blocked: "mid" };

export function EvalLab() {
  const q = useApi<any>("/api/evallab");
  const fm = useApi<any>("/api/failures");
  const { bySlug } = useProducts();
  const pname = (s: string) => (s === "doddy" ? "DODDY" : bySlug[s]?.name ?? s);
  const add = useApiMutation("POST", () => "/api/evallab/runs", ["/api/evallab", "/api/benchmarks", "/api/failures"]);
  const blank = { task_id: "", product_id: "", product_version: "", conditions: "", operator: "", outcome: "success", interventions: "0", latency_s: "", cost_usd: "", failure_modes: [] as string[], notes: "", evidence_url: "" };
  const [f, setF] = useState(blank);
  const [ok, setOk] = useState(false);
  const valid = !!f.task_id && !!f.product_id;
  const num = (s: string) => (s === "" ? null : Number(s));

  return (
    <Q q={q} rows={8}>
      {(d) => (
        <div className="space-y-4">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-x-8 gap-y-5" data-testid="evallab-figs">
            <Fig n={d.tasks.length} label="task definitions" hint={`${d.tasks.filter((t: any) => t.sensitive).length} sensitive · ${d.tasks.filter((t: any) => t.longitudinal).length} longitudinal`} />
            <Fig n={d.summary.runs} label="recorded runs" hint={d.summary.runs ? undefined : "nothing measured yet"} />
            <Fig n={d.summary.metrics.length} label="products tested" />
            <Fig n={Object.keys(d.summary.longitudinal).length} label="longitudinal series" hint="product × task with more than one run" />
          </div>
          <Note>{d.summary.note}</Note>

          <div className="grid xl:grid-cols-3 gap-4">
            <div className="xl:col-span-2 space-y-4">
              <Card title="Lab metrics" subtitle="Computed only from runs recorded here" actions={<ExportButton dataset="eval_runs" />}>
                {!d.summary.metrics.length ? (
                  <Empty title="No lab results yet — nothing is fabricated">Record a run with the form to start building first-party evidence. Until then, only external benchmark results (on their own scales) are available.</Empty>
                ) : (
                  <Table head={["Product", "Runs", "Completion", "Trusted", "False compl.", "Interv./task", "Latency", "$/success", ""]}>
                    {d.summary.metrics.map((m: any) => (
                      <tr key={m.product_id}>
                        <td className="font-medium">{pname(m.product_id)}</td>
                        <td className="num">{m.runs}</td>
                        <td className="num">{pct(m.completion_rate)}</td>
                        <td className="num">{pct(m.trusted_completion_rate)}</td>
                        <td className="num">{pct(m.false_completion_rate)}</td>
                        <td className="num">{m.interventions_per_task}</td>
                        <td className="num">{m.mean_latency_s ?? "—"}{m.mean_latency_s !== null && "s"}</td>
                        <td className="num">{m.cost_per_success_usd ?? "—"}</td>
                        <td>{m.small_sample && <Tag tone="gap" title="Fewer than 20 runs — rates are unstable">small sample (n&lt;20)</Tag>}</td>
                      </tr>
                    ))}
                  </Table>
                )}
              </Card>

              <Card title="Task definitions">
                <Table head={["Task", "Category", "Prompt / success criteria", "Flags"]}>
                  {d.tasks.map((t: any) => (
                    <tr key={t.id}>
                      <td><div className="font-medium">{t.title}</div><div className="text-faint text-[11px] num">{t.id}</div></td>
                      <td>{t.category}<div className="text-faint text-[11px]">{t.metric_focus}</div></td>
                      <td><div>{t.prompt}</div><div className="text-dim text-[11.5px]">✓ {t.success_criteria}</div>
                        {t.environment && <div className="text-faint text-[11px]">env: {t.environment}</div>}</td>
                      <td><div className="flex flex-wrap gap-1">
                        {!!t.sensitive && <Tag tone="neg" title="Involves real accounts, money or personal data — run in a sandbox">sensitive</Tag>}
                        {!!t.longitudinal && <Tag title="Repeat over time to observe drift">longitudinal</Tag>}
                      </div></td>
                    </tr>
                  ))}
                </Table>
              </Card>

              {d.runs.length > 0 && (
                <Card title="Recent runs">
                  <Table head={["When", "Task", "Product", "Outcome", "Interv.", "Failure modes", "Evidence"]}>
                    {d.runs.map((r: any) => (
                      <tr key={r.id}>
                        <td className="num whitespace-nowrap">{fmtDate(r.run_at)}</td>
                        <td>{r.task_id}</td>
                        <td>{pname(r.product_id)}{r.product_version && <span className="text-faint"> {r.product_version}</span>}</td>
                        <td><Tag tone={OUTCOME_TONE[r.outcome] ?? "mid"}>{r.outcome.replace(/_/g, " ")}</Tag></td>
                        <td className="num">{r.interventions}</td>
                        <td>{r.failure_modes?.join(", ")}</td>
                        <td><SourceLink url={r.evidence_url} /></td>
                      </tr>
                    ))}
                  </Table>
                </Card>
              )}
            </div>

            <Card title={<span className="flex items-center gap-1.5"><FlaskConical size={13} />Record a run</span>} subtitle="Only record runs you actually performed and can evidence.">
              <form className="space-y-2.5" onSubmit={(e) => {
                e.preventDefault();
                if (!valid) return;
                setOk(false);
                add.mutate({
                  task_id: f.task_id, product_id: f.product_id, product_version: f.product_version || null, conditions: f.conditions || null,
                  operator: f.operator || null, outcome: f.outcome, interventions: Number(f.interventions) || 0, latency_s: num(f.latency_s),
                  cost_usd: num(f.cost_usd), failure_modes: f.failure_modes, notes: f.notes || null, evidence_url: f.evidence_url || null,
                } as any, { onSuccess: () => { setF(blank); setOk(true); } });
              }}>
                <Field label="Task">
                  <select required value={f.task_id} onChange={(e) => setF({ ...f, task_id: e.target.value })} className="bg-panel border border-line rounded-lg px-2 py-1.5 text-[13px] text-ink">
                    <option value="">Select task…</option>
                    {d.tasks.map((t: any) => <option key={t.id} value={t.id}>{t.title}{t.sensitive ? " (sensitive)" : ""}</option>)}
                  </select>
                </Field>
                <div className="grid grid-cols-2 gap-2">
                  <Field label="Product"><ProductSelect value={f.product_id} onChange={(v) => setF({ ...f, product_id: v })} /></Field>
                  <Field label="Version"><Input value={f.product_version} onChange={(e) => setF({ ...f, product_version: e.target.value })} placeholder="e.g. 2.3.1 / Dec build" /></Field>
                </div>
                <Field label="Conditions"><Input value={f.conditions} onChange={(e) => setF({ ...f, conditions: e.target.value })} placeholder="plan, region, device, language…" /></Field>
                <Field label="Outcome">
                  <select value={f.outcome} onChange={(e) => setF({ ...f, outcome: e.target.value })} className="bg-panel border border-line rounded-lg px-2 py-1.5 text-[13px] text-ink">
                    {OUTCOMES.map((o) => <option key={o} value={o}>{o.replace(/_/g, " ")}</option>)}
                  </select>
                </Field>
                <div className="grid grid-cols-3 gap-2">
                  <Field label="Interventions"><Input type="number" min={0} step={1} value={f.interventions} onChange={(e) => setF({ ...f, interventions: e.target.value })} /></Field>
                  <Field label="Latency (s)"><Input type="number" min={0} step="any" value={f.latency_s} onChange={(e) => setF({ ...f, latency_s: e.target.value })} /></Field>
                  <Field label="Cost (USD)"><Input type="number" min={0} step="any" value={f.cost_usd} onChange={(e) => setF({ ...f, cost_usd: e.target.value })} /></Field>
                </div>
                <fieldset>
                  <legend className="text-[11.5px] uppercase tracking-wide text-faint mb-1">Failure modes observed</legend>
                  <div className="flex flex-wrap gap-x-3 gap-y-1 max-h-32 overflow-y-auto scroll-thin">
                    {(fm.data?.modes ?? []).map((m: any) => (
                      <label key={m.id} className="inline-flex items-center gap-1 text-[12px]">
                        <input type="checkbox" checked={f.failure_modes.includes(m.id)}
                          onChange={(e) => setF({ ...f, failure_modes: e.target.checked ? [...f.failure_modes, m.id] : f.failure_modes.filter((x) => x !== m.id) })} />
                        {m.name}
                      </label>
                    ))}
                  </div>
                </fieldset>
                <Field label="Operator"><Input value={f.operator} onChange={(e) => setF({ ...f, operator: e.target.value })} placeholder="who ran it" /></Field>
                <Field label="Notes"><Textarea rows={2} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} /></Field>
                <Field label="Evidence URL"><Input type="url" value={f.evidence_url} onChange={(e) => setF({ ...f, evidence_url: e.target.value })} placeholder="recording, transcript, screenshot…" /></Field>
                {add.error && <div className="text-neg text-[12px]">{add.error.message}</div>}
                {ok && <div className="text-dim text-[12px]"><Dot color="var(--viz)" /> Run recorded.</div>}
                <Button type="submit" variant="primary" disabled={!valid || add.isPending}>Record run</Button>
              </form>
            </Card>
          </div>
        </div>
      )}
    </Q>
  );
}
