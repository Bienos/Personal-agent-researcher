import { useState } from "react";
import { useApi, qs } from "../../lib/api";
import { Card, Empty, Note, Q, Select, Tag } from "../../components/ui";
import { METRIC_LABEL, RateValue, SmallSample, SUITE_LABEL, type Rate } from "./shared";

const RATE_METRICS = ["completion", "trusted_execution", "false_completion", "memory_accuracy", "proactivity_precision", "proactivity_recall", "recovery"];

/** Lab metrics computed only from recorded trials, per product, with Wilson 95% intervals and small-sample flags. */
export function Metrics({ onTask }: { onTask: (id: string) => void }) {
  const [product, setProduct] = useState("");
  const [suite, setSuite] = useState("");
  const [executor, setExecutor] = useState("");
  const all = useApi<any>("/api/engineering/eval/metrics");
  const q = useApi<any>(`/api/engineering/eval/metrics?${qs({ product_id: product, suite, executor })}`);
  const products: string[] = (all.data?.products ?? []).map((p: any) => p.product_id);
  const runs = useApi<any>("/api/engineering/eval/runs?limit=1000");
  const executors = Array.from(new Set<string>((runs.data?.runs ?? []).map((r: any) => r.executor).filter(Boolean)));
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2 items-center">
        <Select label="Product" value={product} onChange={setProduct} options={[{ value: "", label: "All products" }, ...products.map((p) => ({ value: p, label: p }))]} />
        <Select label="Suite" value={suite} onChange={setSuite} options={[{ value: "", label: "All suites" }, ...Object.entries(SUITE_LABEL).map(([v, l]) => ({ value: v, label: l }))]} />
        <Select label="Executor" value={executor} onChange={setExecutor} options={[{ value: "", label: "All executors" }, ...executors.map((e) => ({ value: e, label: e }))]} />
      </div>
      <Q q={q} rows={6}>
        {(d) => (
          <div className="space-y-4">
            <Note>{d.note ?? "Metrics come only from recorded runs."} Small sample = fewer than {d.small_sample_threshold} observations.</Note>
            {d.products.length === 0 ? (
              <Card><Empty title="No recorded runs for this filter">No metric values exist until a run is recorded. Use “Record a run”, or an authorised executor with run_suite.</Empty></Card>
            ) : d.products.map((p: any) => <ProductMetrics key={p.product_id} p={p} onTask={onTask} />)}
            <Card title="Formulas" subtitle="How each metric is computed from trial records">
              <dl className="grid md:grid-cols-2 gap-x-6 gap-y-1.5 text-[12.5px]">
                {Object.entries(d.formulas ?? {}).map(([k, v]) => (
                  <div key={k}><dt className="font-medium">{METRIC_LABEL[k] ?? k}</dt><dd className="text-dim">{String(v)}</dd></div>
                ))}
              </dl>
            </Card>
          </div>
        )}
      </Q>
    </div>
  );
}

function ProductMetrics({ p, onTask }: { p: any; onTask: (id: string) => void }) {
  const m = p.metrics ?? {};
  return (
    <Card title={<span className="font-mono">{p.product_id}</span>} subtitle={`${p.runs} runs · ${p.trials} trials · ${p.tasks} tasks`}>
      <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-3">
        {RATE_METRICS.map((k) => (
          <div key={k} className="bg-panel2/60 border border-line rounded-lg px-3 py-2">
            <div className="text-[11px] uppercase tracking-wide text-faint mb-1">{METRIC_LABEL[k]}</div>
            <RateValue r={m[k] as Rate} metric={k} />
          </div>
        ))}
        <div className="bg-panel2/60 border border-line rounded-lg px-3 py-2" title={m.consistency?.formula}>
          <div className="text-[11px] uppercase tracking-wide text-faint mb-1">Consistency</div>
          {m.consistency?.value === null || m.consistency?.value === undefined ? <span className="text-faint">no data</span> : (
            <div className="flex items-baseline gap-1.5"><span className="num font-semibold text-[15px]">{(m.consistency.value * 100).toFixed(1)}%</span>
              <span className="text-[11px] text-faint num">{m.consistency.n} tasks</span>{m.consistency.small_sample && <SmallSample n={m.consistency.n} />}</div>
          )}
        </div>
        <div className="bg-panel2/60 border border-line rounded-lg px-3 py-2" title={m.latency?.formula}>
          <div className="text-[11px] uppercase tracking-wide text-faint mb-1">Latency (time to first useful response)</div>
          {!m.latency?.n ? <span className="text-faint">no data</span> : (
            <div className="flex items-baseline gap-2 flex-wrap"><span className="num font-semibold text-[15px]">p50 {m.latency.p50_s}s</span>
              <span className="num text-[13px]">p95 {m.latency.p95_s}s</span><span className="text-[11px] text-faint num">n {m.latency.n}</span>
              {m.latency.small_sample && <SmallSample n={m.latency.n} />}</div>
          )}
        </div>
        <div className="bg-panel2/60 border border-line rounded-lg px-3 py-2" title={m.cost_per_success?.formula}>
          <div className="text-[11px] uppercase tracking-wide text-faint mb-1">Cost per successful task</div>
          {m.cost_per_success?.value === null || m.cost_per_success?.value === undefined ? (
            <span className="text-faint">no data ({m.cost_per_success?.trials_with_cost ?? 0} trials with a recorded cost)</span>
          ) : (
            <div className="flex items-baseline gap-2 flex-wrap"><span className="num font-semibold text-[15px]">${m.cost_per_success.value}</span>
              <span className="text-[11px] text-faint num">{m.cost_per_success.successes} successes · {m.cost_per_success.trials_without_cost} trials without cost</span>
              {m.cost_per_success.small_sample && <SmallSample n={m.cost_per_success.successes} />}</div>
          )}
        </div>
        <div className="bg-panel2/60 border border-line rounded-lg px-3 py-2" title={m.pass_k?.formula}>
          <div className="text-[11px] uppercase tracking-wide text-faint mb-1">pass^k (all k trials pass)</div>
          {!m.pass_k?.values?.length ? <span className="text-faint">no data</span> : (
            <div className="flex flex-wrap gap-x-3 gap-y-1">
              {m.pass_k.values.map((v: any) => (
                <span key={v.k} className="num text-[12.5px]" title={`${v.tasks} tasks, ${v.trials} trials`}>
                  k={v.k}: <b>{v.value === null ? "—" : `${(v.value * 100).toFixed(1)}%`}</b>{v.small_sample && <span className="text-dim" title="small sample">*</span>}
                </span>
              ))}
            </div>
          )}
        </div>
      </div>
      {p.per_task?.length > 0 && (
        <div className="mt-4 overflow-x-auto scroll-thin">
          <table className="w-full text-[12.5px]">
            <thead className="text-faint text-left"><tr><th className="py-1 pr-3">Task</th><th className="pr-3">Trials</th><th className="pr-3">Passed</th><th className="pr-3">Completion (Wilson 95%)</th><th>False completions</th></tr></thead>
            <tbody>
              {p.per_task.map((t: any) => (
                <tr key={t.task_id} className="border-t border-line align-top">
                  <td className="py-1.5 pr-3"><button className="text-accent hover:underline font-mono text-[12px]" onClick={() => onTask(t.task_id)}>{t.task_id}</button></td>
                  <td className="pr-3 num">{t.trials}</td>
                  <td className="pr-3 num">{t.passed}</td>
                  <td className="pr-3"><RateValue r={t.completion} compact /></td>
                  <td className="num">{t.false_completions ? <Tag tone="neg">{t.false_completions}</Tag> : 0}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
