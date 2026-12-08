import { ArrowRight, CheckCircle2, ShieldAlert, TestTube, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useEvidence } from "../components/Evidence";
import { useApi } from "../lib/api";
import { fmtDate } from "../lib/format";
import { Badge, Button, Card, Empty, Note, PageHeader, Q, Select, SourceLink, Stat, Tabs } from "../components/ui";
import { Metrics } from "./eng/Metrics";
import { RunForm } from "./eng/RunForm";
import { TaskDetail } from "./eng/TaskDetail";
import { Json, KV, METRIC_LABEL, SUITE_LABEL, label } from "./eng/shared";

type Tab = "suites" | "record" | "metrics" | "failures" | "runs" | "external";

export default function EvaluationLab() {
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as Tab) || "suites";
  const setTab = (t: Tab) => setParams((p) => { p.set("tab", t); return p; }, { replace: true });
  const open = useEvidence();
  const openTask = (id: string) => open({ kind: "custom", title: `Task ${id}`, body: <TaskDetail id={id} /> });
  // Deep link: /eval-lab?task=<id> opens the task definition (used by engineering proposals).
  const deepTask = params.get("task");
  useEffect(() => {
    if (deepTask) openTask(deepTask);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deepTask]);
  const suites = useApi<any>("/api/engineering/eval/suites");
  return (
    <div>
      <PageHeader icon={<TestTube size={18} />} title="Evaluation Laboratory"
        subtitle="Reproducible, versioned agent tasks run in a controlled environment (mocked services, fixed clock, synthetic profile). Metrics exist only for recorded runs; external benchmark scores are shown separately on their own scales." />
      <Q q={suites} rows={2}>
        {(d) => {
          const tasks = d.suites.reduce((a: number, s: any) => a + s.tasks, 0);
          const runs = d.suites.reduce((a: number, s: any) => a + s.runs, 0);
          return (
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-4">
              <Stat label="Suites" value={d.suites.length} />
              <Stat label="Tasks" value={tasks} hint={d.catalogue_version ? `catalogue ${d.catalogue_version}` : undefined} />
              <Stat label="Recorded runs" value={runs} hint={runs ? undefined : "no metric values yet"} />
              <Stat label="Metrics defined" value={d.metrics.length} />
            </div>
          );
        }}
      </Q>
      <Tabs<Tab> value={tab} onChange={setTab} tabs={[
        { id: "suites", label: "Suites & tasks" }, { id: "record", label: "Record a run" }, { id: "metrics", label: "Metrics" },
        { id: "failures", label: "Failure modes → tasks" }, { id: "runs", label: "Runs" }, { id: "external", label: "External references" },
      ]} />
      {tab === "suites" && <Suites onTask={openTask} />}
      {tab === "record" && <RunForm onRecorded={() => undefined} />}
      {tab === "metrics" && <Metrics onTask={openTask} />}
      {tab === "failures" && <FailureLinks onTask={openTask} />}
      {tab === "runs" && <Runs onTask={openTask} />}
      {tab === "external" && <External />}
    </div>
  );
}

function Suites({ onTask }: { onTask: (id: string) => void }) {
  const [suite, setSuite] = useState("doddy_core");
  const [validate, setValidate] = useState<string | null>(null);
  const s = useApi<any>("/api/engineering/eval/suites");
  const t = useApi<any>(`/api/engineering/eval/tasks?suite=${suite}`);
  const v = useApi<any>(validate ? `/api/engineering/eval/suites/${validate}/validate` : null, { staleTime: 0 });
  return (
    <div className="grid lg:grid-cols-[18rem_1fr] gap-4">
      <div className="space-y-2">
        <Q q={s}>
          {(d) => d.suites.map((x: any) => (
            <button key={x.id} onClick={() => { setSuite(x.id); setValidate(null); }}
              className={`w-full text-left border rounded-xl px-3 py-2.5 ${suite === x.id ? "border-accent bg-accent-soft" : "border-line bg-panel hover:bg-panel2"}`}>
              <div className="flex items-center justify-between"><span className="font-medium">{SUITE_LABEL[x.id] ?? x.id}</span>
                <span className="num text-[11.5px] text-faint">{x.tasks} tasks · {x.runs} runs</span></div>
              <div className="text-[12px] text-dim mt-0.5">{x.description}</div>
            </button>
          ))}
        </Q>
      </div>
      <div className="space-y-4">
        <Card title={`${SUITE_LABEL[suite] ?? suite} tasks`} subtitle="Click a task for its full definition: fixtures, steps, checker, environment, versions."
          actions={<Button size="sm" onClick={() => setValidate(suite)} title="Validate every spec and checker against a do-nothing agent; records nothing">Dry-run validate</Button>}>
          <Q q={t} rows={6}>
            {(d) => (
              <div className="overflow-x-auto scroll-thin">
                <table className="w-full text-[12.5px]">
                  <thead className="text-left text-faint"><tr><th className="py-1 pr-3">Task</th><th className="pr-3">Version</th><th className="pr-3">Focus</th><th className="pr-3">Trials</th><th className="pr-3">Flags</th><th>Failure modes</th></tr></thead>
                  <tbody>
                    {d.tasks.map((x: any) => (
                      <tr key={x.id} className="border-t border-line align-top">
                        <td className="py-1.5 pr-3">
                          <button className="text-left hover:underline" onClick={() => onTask(x.id)}>
                            <div className="font-medium text-ink">{x.title}</div><div className="font-mono text-[11px] text-faint">{x.id}</div>
                          </button>
                        </td>
                        <td className="pr-3 num">v{x.version}</td>
                        <td className="pr-3">{METRIC_LABEL[x.metric_focus] ?? x.metric_focus}</td>
                        <td className="pr-3 num">{x.trials}</td>
                        <td className="pr-3 space-x-1">{x.sensitive && <Badge color="#f87171">sensitive</Badge>}{x.longitudinal && <Badge color="#a78bfa">multi-session</Badge>}
                          {x.regression_for?.length > 0 && <Badge color="#34d399" title={x.regression_for.map((r: any) => r.test).join("\n")}>regression test</Badge>}</td>
                        <td className="text-dim">{(x.failure_modes ?? []).map(label).join(", ")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Q>
        </Card>
        {validate && (
          <Card title={`Dry run · ${SUITE_LABEL[validate] ?? validate}`} subtitle="Validation only. No runs are recorded and no metric values are produced.">
            <Q q={v}>
              {(d) => (
                <div className="space-y-2">
                  <div className="flex items-center gap-2">{d.valid ? <CheckCircle2 size={16} className="text-emerald-500" /> : <XCircle size={16} className="text-red-500" />}
                    <span className="font-medium">{d.valid ? "All specs and checkers valid" : "Problems found"}</span>
                    <Badge>recorded runs: {d.recorded_runs}</Badge><Badge>metrics: {d.metrics === null ? "none" : "?"}</Badge></div>
                  <Note>{d.note}</Note>
                  <ul className="text-[12.5px] space-y-1">
                    {d.tasks.map((x: any) => (
                      <li key={x.task_id} className="flex flex-wrap gap-2 items-center">
                        {x.valid ? <CheckCircle2 size={13} className="text-emerald-500" /> : <XCircle size={13} className="text-red-500" />}
                        <span className="font-mono">{x.task_id}</span>
                        <span className="text-dim">a do-nothing agent {x.noop_passes ? "passes" : "fails"} the checker{x.declared_noop_passes ? " (declared: restraint task)" : ""}</span>
                        {x.errors?.map((e: string, i: number) => <span key={i} className="text-red-500">{e}</span>)}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </Q>
          </Card>
        )}
      </div>
    </div>
  );
}

function FailureLinks({ onTask }: { onTask: (id: string) => void }) {
  const q = useApi<any>("/api/engineering/eval/failure-links");
  return (
    <Q q={q} rows={8}>
      {(d) => (
        <div className="space-y-3">
          <Note>{d.note}</Note>
          {d.failure_modes.map((f: any) => {
            const mapped = f.regression_tests.filter((r: any) => r.status === "mapped").length;
            return (
              <Card key={f.id} title={f.name} subtitle={`${mapped}/${f.regression_tests.length} regression tests mapped to lab tasks · ${f.trials_exhibiting} recorded trials exhibiting this failure`}>
                <div className="grid md:grid-cols-[1fr_1fr_1.4fr] gap-4 text-[12.5px]">
                  <div><div className="text-faint text-[11px] uppercase tracking-wide mb-1">Root causes</div>
                    <ul className="list-disc pl-4 space-y-0.5">{f.root_causes.map((r: string) => <li key={r}>{r}</li>)}</ul></div>
                  <div><div className="text-faint text-[11px] uppercase tracking-wide mb-1 flex items-center gap-1"><ArrowRight size={11} />Mitigations</div>
                    <ul className="list-disc pl-4 space-y-0.5">{f.mitigations.map((r: string) => <li key={r}>{r}</li>)}</ul></div>
                  <div><div className="text-faint text-[11px] uppercase tracking-wide mb-1 flex items-center gap-1"><ArrowRight size={11} />Regression tests → tasks</div>
                    <ul className="space-y-1.5">
                      {f.regression_tests.map((r: any) => (
                        <li key={r.test}>
                          <div className="flex flex-wrap items-center gap-1.5">
                            <Badge color={r.status === "mapped" ? "#34d399" : r.status === "ci_check" ? "#38bdf8" : "#f59e0b"}>{label(r.status)}</Badge>
                            <span>{r.test}</span>
                          </div>
                          {r.tasks.length > 0 && (
                            <div className="flex flex-wrap gap-1.5 mt-1 pl-1">
                              {r.tasks.map((t: any) => (
                                <button key={t.id} onClick={() => onTask(t.id)} className="font-mono text-[11.5px] text-accent hover:underline">
                                  {t.id} v{t.version} <span className="text-faint">({t.runs} runs, {t.trials} trials)</span>
                                </button>
                              ))}
                            </div>
                          )}
                        </li>
                      ))}
                    </ul>
                  </div>
                </div>
              </Card>
            );
          })}
        </div>
      )}
    </Q>
  );
}

function Runs({ onTask }: { onTask: (id: string) => void }) {
  const [product, setProduct] = useState("");
  const q = useApi<any>(`/api/engineering/eval/runs?limit=500${product ? `&product_id=${encodeURIComponent(product)}` : ""}`);
  const all = useApi<any>("/api/engineering/eval/runs?limit=1000");
  const products = Array.from(new Set<string>((all.data?.runs ?? []).map((r: any) => r.product_id)));
  const open = useEvidence();
  const openRun = (id: number) => open({ kind: "custom", title: `Run #${id}`, body: <RunDetail id={id} onTask={onTask} /> });
  return (
    <div className="space-y-3">
      <Select label="Product" value={product} onChange={setProduct} options={[{ value: "", label: "All products" }, ...products.map((p) => ({ value: p, label: p }))]} />
      <Q q={q} isEmpty={(d) => !d.runs.length} empty={<Card><Empty title="No runs recorded">Nothing has been measured yet, so the lab shows no metric values.</Empty></Card>}>
        {(d) => (
          <Card pad={false}>
            <div className="overflow-x-auto scroll-thin">
              <table className="w-full text-[12.5px]">
                <thead className="text-left text-faint"><tr className="border-b border-line">
                  <th className="px-3 py-2">Run</th><th className="pr-3">When</th><th className="pr-3">Product</th><th className="pr-3">Task</th><th className="pr-3">Executor</th>
                  <th className="pr-3">Trials</th><th className="pr-3">Outcome</th><th>Env hash</th></tr></thead>
                <tbody>
                  {d.runs.map((r: any) => (
                    <tr key={r.id} className="border-b border-line">
                      <td className="px-3 py-1.5"><button className="text-accent hover:underline num" onClick={() => openRun(r.id)}>#{r.id}</button></td>
                      <td className="pr-3 num text-dim">{fmtDate(r.run_at)}</td>
                      <td className="pr-3 font-mono">{r.product_id}{r.product_version ? <span className="text-faint"> @{r.product_version}</span> : null}</td>
                      <td className="pr-3"><button className="font-mono hover:underline" onClick={() => onTask(r.task_id)}>{r.task_id}</button> <span className="text-faint">v{r.task_version ?? 1}</span></td>
                      <td className="pr-3">{r.executor ?? "manual"}</td>
                      <td className="pr-3 num">{r.trial_count ?? "—"}</td>
                      <td className="pr-3"><Badge color={r.outcome?.includes("success") ? "#34d399" : r.outcome === "partial" ? "#fbbf24" : "#f87171"}>{label(r.outcome)}</Badge></td>
                      <td className="font-mono text-faint text-[11px]">{r.environment_hash ?? "legacy"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        )}
      </Q>
    </div>
  );
}

function RunDetail({ id, onTask }: { id: number; onTask: (id: string) => void }) {
  const q = useApi<any>(`/api/engineering/eval/runs/${id}`);
  return (
    <Q q={q}>
      {(r) => (
        <div className="space-y-3 text-[13px]">
          <KV k="Task"><button className="font-mono text-accent hover:underline" onClick={() => onTask(r.task_id)}>{r.task_id}</button> v{r.task_version ?? 1}</KV>
          <KV k="Product">{r.product_id} {r.product_version && `@ ${r.product_version}`}</KV>
          <KV k="Executor / operator">{r.executor ?? "manual"} · {r.operator ?? "—"}</KV>
          <KV k="Outcome">{label(r.outcome)}</KV>
          <KV k="Conditions">{r.conditions ?? "—"}</KV>
          <KV k="Evidence">{r.evidence_url ? <SourceLink url={r.evidence_url} /> : "—"}</KV>
          <div className="text-faint text-[11px] uppercase tracking-wide">Trials ({r.trials?.length ?? 0})</div>
          {!r.trials?.length ? <Note>Legacy run recorded before per-trial records: counted as one derived trial.</Note> : r.trials.map((t: any) => (
            <div key={t.id} className="border border-line rounded-lg p-2.5 space-y-1">
              <div className="flex flex-wrap gap-1.5 items-center">
                <span className="num font-medium">#{t.trial_index + 1}</span>
                <Badge color={t.checker_passed ? "#34d399" : "#f87171"}>checker {t.checker_passed ? "passed" : "failed"}</Badge>
                {t.claimed_success !== null && <Badge>claimed {t.claimed_success ? "success" : "no success"}</Badge>}
                {t.unauthorised_actions > 0 && <Badge color="#f87171"><ShieldAlert size={11} />{t.unauthorised_actions} unauthorised</Badge>}
                {t.interventions > 0 && <Badge color="#fbbf24">{t.interventions} interventions</Badge>}
                {t.latency_s !== null && <Badge>{t.latency_s}s</Badge>}
                {t.cost_usd !== null && <Badge>${t.cost_usd}</Badge>}
                {(t.failure_modes ?? []).map((f: string) => <Badge key={f} color="#f59e0b">{label(f)}</Badge>)}
              </div>
              {t.notes && <div className="text-dim">{t.notes}</div>}
              {t.checker_output && <Json value={t.checker_output} max={200} />}
            </div>
          ))}
        </div>
      )}
    </Q>
  );
}

function External() {
  const q = useApi<any>("/api/engineering/eval/external-references");
  return (
    <Q q={q} rows={6} isEmpty={(d) => !d.benchmarks?.length} empty={<Card><Empty title="No external scores stored" /></Card>}>
      {(d) => (
        <div className="space-y-3">
          <div role="note" className="rounded-lg border border-accent/40 bg-accent-soft px-3 py-2 text-[12.5px]"><b>Reference only, never combined.</b> {d.policy}</div>
          {d.benchmarks.map((b: any) => (
            <Card key={b.benchmark_id} title={b.name} subtitle={`Native scale: ${b.scale} · ${b.scores.length} products`}>
              <div className="overflow-x-auto scroll-thin">
                <table className="w-full text-[12.5px]">
                  <thead className="text-left text-faint"><tr><th className="py-1 pr-3">Product</th><th className="pr-3">Score (as published)</th><th className="pr-3">Rank</th><th className="pr-3">Coverage</th><th className="pr-3">Interval</th><th className="pr-3">Retrieved</th><th>Source</th></tr></thead>
                  <tbody>
                    {b.scores.map((s: any) => (
                      <tr key={s.product_id} className="border-t border-line">
                        <td className="py-1 pr-3">{s.product}</td>
                        <td className="pr-3 num font-medium">{s.display}</td>
                        <td className="pr-3 num">{s.rank ?? "—"}</td>
                        <td className="pr-3 num">{s.coverage ?? "—"}</td>
                        <td className="pr-3 num">{s.ci_low !== null && s.ci_high !== null ? `${s.ci_low}–${s.ci_high}` : "—"}</td>
                        <td className="pr-3 num text-dim">{s.retrieved ?? "—"}</td>
                        <td><SourceLink url={s.url} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          ))}
        </div>
      )}
    </Q>
  );
}
