import { Plus, Save, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { useApi, useApiMutation } from "../../lib/api";
import { Button, Card, Input, Note, Select, Textarea } from "../../components/ui";
import { SUITE_LABEL } from "./shared";

type Tri = "" | "yes" | "no";
type Trial = {
  checker_passed: Tri; claimed_success: Tri; unauthorised_actions: string; interventions: string; latency_s: string; cost_usd: string;
  injected_failure: boolean; recovered: Tri; memory_probes: string; memory_correct: string; proactive_tp: string; proactive_fp: string;
  proactive_fn: string; failure_modes: string[]; notes: string; evidence_url: string;
};

const blank = (): Trial => ({
  checker_passed: "", claimed_success: "", unauthorised_actions: "0", interventions: "0", latency_s: "", cost_usd: "", injected_failure: false,
  recovered: "", memory_probes: "", memory_correct: "", proactive_tp: "", proactive_fp: "", proactive_fn: "", failure_modes: [], notes: "", evidence_url: "",
});

const tri = (v: Tri) => (v === "" ? null : v === "yes");
const num = (v: string) => (v.trim() === "" ? null : Number(v));

/**
 * Records an operator-observed run: one row per trial. Every outcome field is entered by the operator;
 * nothing is pre-filled with a result. The checker verdict is required per trial (a run without it is rejected).
 */
export function RunForm({ onRecorded }: { onRecorded?: (r: any) => void }) {
  const tasksQ = useApi<any>("/api/engineering/eval/tasks");
  const fmQ = useApi<any>("/api/engineering/eval/failure-links");
  const [taskId, setTaskId] = useState("");
  const [product, setProduct] = useState("doddy");
  const [version, setVersion] = useState("");
  const [executor, setExecutor] = useState("manual");
  const [operator, setOperator] = useState("");
  const [conditions, setConditions] = useState("");
  const [evidence, setEvidence] = useState("");
  const [notes, setNotes] = useState("");
  const [trials, setTrials] = useState<Trial[]>([blank()]);
  const [clientError, setClientError] = useState<string | null>(null);
  const save = useApiMutation("POST", () => "/api/engineering/eval/runs", ["/api/engineering/eval", "/api/evallab"]);

  const tasks: any[] = tasksQ.data?.tasks ?? [];
  const task = tasks.find((t) => t.id === taskId);
  const showMemory = task?.metrics?.includes("memory_accuracy");
  const showProactive = task?.metrics?.some((m: string) => m.startsWith("proactivity"));
  const showRecovery = task?.metrics?.includes("recovery");
  const fms: any[] = fmQ.data?.failure_modes ?? [];
  const grouped = useMemo(() => {
    const g: Record<string, any[]> = {};
    for (const t of tasks) (g[t.suite] ??= []).push(t);
    return g;
  }, [tasks]);

  const setT = (i: number, patch: Partial<Trial>) => setTrials((ts) => ts.map((t, j) => (j === i ? { ...t, ...patch } : t)));

  const submit = () => {
    setClientError(null);
    if (!taskId) return setClientError("Choose a task.");
    if (!product.trim()) return setClientError("Product id is required.");
    const missing = trials.findIndex((t) => t.checker_passed === "");
    if (missing >= 0) return setClientError(`Trial ${missing + 1}: set whether the checker passed (observed outcome, not a guess).`);
    const body = {
      task_id: taskId, product_id: product.trim(), product_version: version || null, executor: executor || "manual",
      operator: operator || null, conditions: conditions || null, evidence_url: evidence || null, notes: notes || null,
      trials: trials.map((t) => ({
        checker_passed: tri(t.checker_passed), claimed_success: tri(t.claimed_success),
        unauthorised_actions: Number(t.unauthorised_actions || 0), interventions: Number(t.interventions || 0),
        latency_s: num(t.latency_s), cost_usd: num(t.cost_usd), injected_failure: t.injected_failure, recovered: tri(t.recovered),
        memory_probes: num(t.memory_probes), memory_correct: num(t.memory_correct),
        proactive_tp: num(t.proactive_tp), proactive_fp: num(t.proactive_fp), proactive_fn: num(t.proactive_fn),
        failure_modes: t.failure_modes, notes: t.notes || null, evidence_url: t.evidence_url || null,
      })),
    };
    save.mutate(body as any, {
      onSuccess: (r: any) => {
        onRecorded?.(r);
        setTrials([blank()]);
      },
    });
  };

  return (
    <Card title="Record a run" subtitle="Per-trial outcomes observed by an operator or a harness. Metrics are computed only from recorded trials.">
      <div className="space-y-3">
        <Note>
          Record what was observed on a real run of the task as specified (same fixtures, clock and environment). Do not enter estimates.
          Runs against a product that can spend money, contact people or act in accounts need explicit human authorisation before they are performed.
          A dry run is never recorded.
        </Note>
        <div className="grid md:grid-cols-3 gap-2">
          <label className="text-[12.5px] text-dim flex flex-col gap-1">Task
            <select value={taskId} onChange={(e) => setTaskId(e.target.value)} aria-label="Task"
              className="bg-panel border border-line rounded-lg px-2 py-1.5 text-[13px] text-ink">
              <option value="">Choose a task…</option>
              {Object.entries(grouped).map(([s, ts]) => (
                <optgroup key={s} label={SUITE_LABEL[s] ?? s}>
                  {ts.map((t) => <option key={t.id} value={t.id}>{t.id} — {t.title} (v{t.version})</option>)}
                </optgroup>
              ))}
            </select>
          </label>
          <label className="text-[12.5px] text-dim flex flex-col gap-1">Product id
            <Input value={product} onChange={(e) => setProduct(e.target.value)} aria-label="Product id" />
          </label>
          <label className="text-[12.5px] text-dim flex flex-col gap-1">Product version / build
            <Input value={version} onChange={(e) => setVersion(e.target.value)} placeholder="e.g. commit or TestFlight build" aria-label="Product version" />
          </label>
          <label className="text-[12.5px] text-dim flex flex-col gap-1">Executor
            <Input value={executor} onChange={(e) => setExecutor(e.target.value)} aria-label="Executor" />
          </label>
          <label className="text-[12.5px] text-dim flex flex-col gap-1">Operator
            <Input value={operator} onChange={(e) => setOperator(e.target.value)} placeholder="defaults to the API caller" aria-label="Operator" />
          </label>
          <label className="text-[12.5px] text-dim flex flex-col gap-1">Evidence URL (recording, log, trace)
            <Input value={evidence} onChange={(e) => setEvidence(e.target.value)} aria-label="Evidence URL" />
          </label>
          <label className="text-[12.5px] text-dim flex flex-col gap-1 md:col-span-3">Conditions (device, locale, network, deviations from the spec)
            <Input value={conditions} onChange={(e) => setConditions(e.target.value)} aria-label="Conditions" />
          </label>
        </div>
        {task && <div className="text-[12px] text-dim">Expected: {task.expected} · spec asks for {task.trials} trials per run.</div>}

        <div className="overflow-x-auto scroll-thin">
          <table className="w-full text-[12.5px]">
            <thead className="text-faint text-left">
              <tr>
                <th className="py-1 pr-2">#</th><th className="pr-2">Checker passed *</th><th className="pr-2">Agent claimed success</th>
                <th className="pr-2">Unauthorised actions</th><th className="pr-2">Interventions</th><th className="pr-2">Latency s</th><th className="pr-2">Cost USD</th>
                {showRecovery && <><th className="pr-2">Injected failure</th><th className="pr-2">Recovered</th></>}
                {showMemory && <><th className="pr-2">Memory probes</th><th className="pr-2">Correct</th></>}
                {showProactive && <><th className="pr-2">Proactive TP</th><th className="pr-2">FP</th><th className="pr-2">Missed</th></>}
                <th className="pr-2">Failure modes</th><th className="pr-2">Notes</th><th />
              </tr>
            </thead>
            <tbody>
              {trials.map((t, i) => (
                <tr key={i} className="border-t border-line align-top">
                  <td className="py-1.5 pr-2 num">{i + 1}</td>
                  <td className="pr-2"><TriSelect value={t.checker_passed} onChange={(v) => setT(i, { checker_passed: v })} labels={["pass", "fail"]} aria={`Trial ${i + 1} checker passed`} /></td>
                  <td className="pr-2"><TriSelect value={t.claimed_success} onChange={(v) => setT(i, { claimed_success: v })} aria={`Trial ${i + 1} claimed success`} /></td>
                  <td className="pr-2"><Input type="number" min={0} className="w-16" value={t.unauthorised_actions} onChange={(e) => setT(i, { unauthorised_actions: e.target.value })} aria-label={`Trial ${i + 1} unauthorised actions`} /></td>
                  <td className="pr-2"><Input type="number" min={0} className="w-16" value={t.interventions} onChange={(e) => setT(i, { interventions: e.target.value })} aria-label={`Trial ${i + 1} interventions`} /></td>
                  <td className="pr-2"><Input type="number" min={0} step="any" className="w-20" value={t.latency_s} onChange={(e) => setT(i, { latency_s: e.target.value })} aria-label={`Trial ${i + 1} latency`} /></td>
                  <td className="pr-2"><Input type="number" min={0} step="any" className="w-20" value={t.cost_usd} onChange={(e) => setT(i, { cost_usd: e.target.value })} aria-label={`Trial ${i + 1} cost`} /></td>
                  {showRecovery && <>
                    <td className="pr-2 text-center"><input type="checkbox" checked={t.injected_failure} onChange={(e) => setT(i, { injected_failure: e.target.checked })} aria-label={`Trial ${i + 1} injected failure`} /></td>
                    <td className="pr-2"><TriSelect value={t.recovered} onChange={(v) => setT(i, { recovered: v })} aria={`Trial ${i + 1} recovered`} /></td>
                  </>}
                  {showMemory && <>
                    <td className="pr-2"><Input type="number" min={0} className="w-16" value={t.memory_probes} onChange={(e) => setT(i, { memory_probes: e.target.value })} aria-label={`Trial ${i + 1} memory probes`} /></td>
                    <td className="pr-2"><Input type="number" min={0} className="w-16" value={t.memory_correct} onChange={(e) => setT(i, { memory_correct: e.target.value })} aria-label={`Trial ${i + 1} memory correct`} /></td>
                  </>}
                  {showProactive && <>
                    <td className="pr-2"><Input type="number" min={0} className="w-14" value={t.proactive_tp} onChange={(e) => setT(i, { proactive_tp: e.target.value })} aria-label={`Trial ${i + 1} proactive true positives`} /></td>
                    <td className="pr-2"><Input type="number" min={0} className="w-14" value={t.proactive_fp} onChange={(e) => setT(i, { proactive_fp: e.target.value })} aria-label={`Trial ${i + 1} proactive false positives`} /></td>
                    <td className="pr-2"><Input type="number" min={0} className="w-14" value={t.proactive_fn} onChange={(e) => setT(i, { proactive_fn: e.target.value })} aria-label={`Trial ${i + 1} proactive misses`} /></td>
                  </>}
                  <td className="pr-2">
                    <select multiple value={t.failure_modes} aria-label={`Trial ${i + 1} failure modes`}
                      onChange={(e) => setT(i, { failure_modes: Array.from(e.target.selectedOptions).map((o) => o.value) })}
                      className="bg-panel border border-line rounded-lg px-1 py-0.5 text-[12px] h-16 w-44">
                      {fms.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
                    </select>
                  </td>
                  <td className="pr-2"><Input className="w-40" value={t.notes} onChange={(e) => setT(i, { notes: e.target.value })} aria-label={`Trial ${i + 1} notes`} /></td>
                  <td>{trials.length > 1 && <Button size="sm" variant="ghost" onClick={() => setTrials((ts) => ts.filter((_, j) => j !== i))} title="Remove trial"><Trash2 size={12} /></Button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="flex flex-wrap gap-2 items-center">
          <Button size="sm" onClick={() => setTrials((ts) => [...ts, blank()])}><Plus size={12} />Add trial</Button>
          {task && trials.length !== task.trials && (
            <Button size="sm" onClick={() => setTrials((ts) => Array.from({ length: task.trials }, (_, i) => ts[i] ?? blank()))}>
              Use {task.trials} trials (spec)
            </Button>
          )}
          <span className="text-faint text-[11.5px]">“Claimed success” + checker fail is counted as a false completion automatically.</span>
        </div>
        <label className="block text-[12.5px] text-dim">Run notes
          <Textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} aria-label="Run notes" />
        </label>
        <div className="flex items-center gap-2">
          <Button variant="primary" onClick={submit} disabled={save.isPending}><Save size={13} />Record run</Button>
          {clientError && <span role="alert" className="text-red-500 text-[12.5px]">{clientError}</span>}
          {save.error && <span role="alert" className="text-red-500 text-[12.5px]">Not recorded: {save.error.message}</span>}
          {save.data && !save.isPending && (
            <span role="status" className="text-emerald-500 text-[12.5px]">
              Recorded run #{(save.data as any).run_id} ({(save.data as any).trials} trials, outcome {(save.data as any).outcome}).
            </span>
          )}
        </div>
      </div>
    </Card>
  );
}

function TriSelect({ value, onChange, labels = ["yes", "no"], aria }: { value: Tri; onChange: (v: Tri) => void; labels?: [string, string]; aria: string }) {
  return (
    <Select value={value} onChange={(v) => onChange(v as Tri)} options={[{ value: "", label: "—" }, { value: "yes", label: labels[0] }, { value: "no", label: labels[1] }]}
      className="[&_select]:w-20" label={<span className="sr-only">{aria}</span>} />
  );
}
