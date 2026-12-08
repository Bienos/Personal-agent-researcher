import { Activity, Ban, Bot, Cpu, Lightbulb, ListTodo, Play, RefreshCw, RotateCw, Send, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ExportButton } from "../components/Actions";
import { Chart } from "../components/Chart";
import { Badge, Button, Card, CategoryPill, Empty, Input, Note, PageHeader, Q, Select, SourceLink, Stat, Tabs, Textarea } from "../components/ui";
import { qs, useApi, useApiMutation } from "../lib/api";
import { CATEGORY_META, fmtAgo, fmtDate, PALETTE, pct } from "../lib/format";
import { Drawer, fmtInterval, Json, JobStatus, KV, MutationError, SectionTitle, TableWrap } from "./b/common";
import { Claims, Contradictions, Monitors, Providers, QuestionDrawer } from "./ops/Evidence";
import { ClaimReview } from "./ops/Review";
import { safeHref } from "../lib/format";

type TabId = "jobs" | "research" | "monitors" | "claims" | "review" | "contradictions" | "providers" | "schedules" | "metrics" | "proposals" | "findings";
const JOB_KINDS = ["paeval_ingest", "paeval_history", "briefing", "opportunities", "metrics", "doddy_ingest", "director_plan",
  "monitor_provision", "consumer_analysis", "forecast", "claim_review_sample"];
const ALL_KINDS = ["research", ...JOB_KINDS];
const STATUSES = ["queued", "running", "succeeded", "failed", "cancelled"];

export default function ResearchOps() {
  const [tab, setTab] = useState<TabId>("jobs");
  return (
    <div>
      <PageHeader icon={<Activity size={18} />} title="Research Ops"
        subtitle="The autonomous research loop: jobs and their traces, research questions, the Director, adaptive schedules, quality metrics, self-improvement proposals and findings." />
      <Tabs value={tab} onChange={setTab} tabs={[
        { id: "jobs", label: "Jobs" }, { id: "research", label: "Research questions" }, { id: "monitors", label: "Monitors" },
        { id: "claims", label: "Claims & verification" }, { id: "review", label: "Claim review" }, { id: "contradictions", label: "Contradictions" }, { id: "providers", label: "Provider yield" },
        { id: "schedules", label: "Schedules" }, { id: "metrics", label: "Metrics" }, { id: "proposals", label: "Improvement proposals" }, { id: "findings", label: "Findings" },
      ]} />
      {tab === "jobs" && <Jobs />}
      {tab === "research" && <Research />}
      {tab === "monitors" && <Monitors />}
      {tab === "claims" && <Claims />}
      {tab === "review" && <ClaimReview />}
      {tab === "contradictions" && <Contradictions />}
      {tab === "providers" && <Providers />}
      {tab === "schedules" && <Schedules />}
      {tab === "metrics" && <Metrics />}
      {tab === "proposals" && <Proposals />}
      {tab === "findings" && <Findings />}
    </div>
  );
}

/* ------------------------------------------------------------------------------------------- jobs */

function Jobs() {
  const [status, setStatus] = useState("");
  const [kind, setKind] = useState("");
  const [sel, setSel] = useState<number | null>(null);
  const q = useApi<any>(`/api/jobs?${qs({ status, kind, limit: 200 })}`, { refetchInterval: 5000, placeholderData: (p: any) => p } as any);
  const create = useApiMutation("POST", () => "/api/jobs", ["/api/jobs"]);
  const [last, setLast] = useState<string | null>(null);
  return (
    <div className="space-y-3">
      <Card title={<span className="flex items-center gap-1.5"><Play size={13} />Run a job now</span>}
        subtitle="Enqueues with priority 80; an identical active manual job is reused (dedupe). Research jobs are created via research requests or the Director.">
        <div className="flex flex-wrap gap-1.5">
          {JOB_KINDS.map((k) => (
            <Button key={k} size="sm" disabled={create.isPending}
              onClick={() => create.mutate({ kind: k, payload: {} } as any, { onSuccess: (r: any) => setLast(`${k}: job #${r.id}${r.deduped ? " (already queued — reused)" : " queued"}`) })}>
              {k}
            </Button>
          ))}
        </div>
        {last && <div className="text-[12px] text-dim mt-2">{last}</div>}
        <div className="mt-2"><MutationError error={create.error} /></div>
      </Card>

      <Card pad={false} title="Jobs" subtitle="Auto-refreshes every 5 s"
        actions={<div className="flex items-center gap-2">
          {q.isFetching && <RefreshCw size={12} className="animate-spin text-faint" aria-label="Refreshing" />}
          <Select label="Status" value={status} onChange={setStatus} options={[{ value: "", label: "All" }, ...STATUSES.map((s) => ({ value: s, label: s }))]} />
          <Select label="Kind" value={kind} onChange={setKind} options={[{ value: "", label: "All" }, ...ALL_KINDS.map((s) => ({ value: s, label: s }))]} />
        </div>}>
        <Q q={q} rows={6}>
          {(d) => (
            <>
              <div className="flex flex-wrap gap-2 px-4 py-2 border-b border-line text-[12px]">
                {Object.entries(d.stats ?? {}).map(([k, v]) => (
                  <button key={k} onClick={() => setStatus(status === k ? "" : k)} className="inline-flex items-center gap-1"><JobStatus status={k} /><span className="num">{String(v)}</span></button>
                ))}
              </div>
              <TableWrap>
                {d.items.length === 0 ? <Empty title="No jobs match" /> : (
                  <table className="data">
                    <thead><tr><th>ID</th><th>Kind</th><th>Status</th><th className="text-right">Prio</th><th>Attempts</th><th>Requested by</th><th>Created</th><th>Duration</th><th className="text-right">Cost</th><th>Error</th></tr></thead>
                    <tbody>
                      {d.items.map((j: any) => (
                        <tr key={j.id} className="cursor-pointer" onClick={() => setSel(j.id)} tabIndex={0} onKeyDown={(e) => { if (e.key === "Enter") setSel(j.id); }} aria-label={`Open job ${j.id}`}>
                          <td className="num">#{j.id}</td>
                          <td><Badge>{j.kind}</Badge></td>
                          <td><JobStatus status={j.status} /></td>
                          <td className="num text-right">{j.priority}</td>
                          <td className="num">{j.attempts}/{j.max_attempts}</td>
                          <td className="text-[12px] text-dim">{j.requested_by}</td>
                          <td className="text-[12px] whitespace-nowrap" title={j.created_at}>{fmtAgo(j.created_at)}</td>
                          <td className="num text-[12px]">{duration(j.started_at, j.finished_at)}</td>
                          <td className="num text-right text-[12px]">${(j.cost_usd ?? 0).toFixed(3)}</td>
                          <td className="text-[12px] text-red-500 max-w-[260px] truncate" title={j.error ?? ""}>{j.error ?? ""}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </TableWrap>
            </>
          )}
        </Q>
      </Card>
      <Drawer open={sel !== null} onClose={() => setSel(null)} title={sel !== null ? `Job #${sel}` : ""}>
        {sel !== null && <JobDetail id={sel} />}
      </Drawer>
    </div>
  );
}

function duration(a?: string | null, b?: string | null) {
  if (!a) return "—";
  const ms = (b ? new Date(b).getTime() : Date.now()) - new Date(a).getTime();
  if (ms < 0) return "—";
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)}s`;
  if (ms < 3_600_000) return `${Math.round(ms / 60000)}m`;
  return `${(ms / 3_600_000).toFixed(1)}h`;
}

function JobDetail({ id }: { id: number }) {
  const q = useApi<any>(`/api/jobs/${id}`, { refetchInterval: (qq: any) => (["queued", "running"].includes(qq.state?.data?.status) ? 5000 : false) } as any);
  const cancel = useApiMutation("POST", () => `/api/jobs/${id}/cancel`, ["/api/jobs"]);
  const retry = useApiMutation("POST", () => `/api/jobs/${id}/retry`, ["/api/jobs"]);
  const [msg, setMsg] = useState<string | null>(null);
  return (
    <Q q={q} rows={10}>
      {(j) => {
        const r = j.result ?? {};
        const evidence: any[] = Array.isArray(r.evidence) ? r.evidence : [];
        const { evidence: _e, ...restResult } = r;
        const cp = j.checkpoint ?? {};
        return (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-2">
              <Badge>{j.kind}</Badge><JobStatus status={j.status} />
              {j.cancel_requested ? <Badge color="#d97706">cancel requested</Badge> : null}
              <span className="flex-1" />
              <Button size="sm" variant="danger" disabled={!["queued", "running"].includes(j.status) || cancel.isPending}
                onClick={() => cancel.mutate({} as any, { onSuccess: (x: any) => setMsg(`Cancel: ${x.result}`) })}><Ban size={12} />Cancel</Button>
              <Button size="sm" disabled={!["failed", "cancelled"].includes(j.status) || retry.isPending}
                onClick={() => retry.mutate({} as any, { onSuccess: (x: any) => setMsg(`Retry: ${x.result}`) })}><RotateCw size={12} />Retry</Button>
            </div>
            {msg && <div className="text-[12px] text-dim">{msg}</div>}
            <MutationError error={cancel.error || retry.error} />
            <div>
              <KV k="Requested by">{j.requested_by}</KV>
              <KV k="Priority">{j.priority} · attempts {j.attempts}/{j.max_attempts}</KV>
              <KV k="Created">{fmtDate(j.created_at)} {j.created_at?.slice(11, 19)}</KV>
              <KV k="Started / finished">{j.started_at?.replace("T", " ").slice(0, 19) ?? "—"} → {j.finished_at?.replace("T", " ").slice(0, 19) ?? "—"} ({duration(j.started_at, j.finished_at)})</KV>
              <KV k="Worker">{j.worker_id ?? "—"}{j.lease_until ? ` · lease until ${j.lease_until.slice(11, 19)}` : ""}</KV>
              <KV k="Cost">${(j.cost_usd ?? 0).toFixed(4)}</KV>
              {j.dedupe_key && <KV k="Dedupe key"><span className="num text-[11.5px]">{j.dedupe_key}</span></KV>}
              {j.parent_id && <KV k="Parent job">#{j.parent_id}</KV>}
              {j.error && <KV k="Error"><span className="text-red-500">{j.error}</span></KV>}
            </div>
            <div><SectionTitle>Payload</SectionTitle><Json value={j.payload} /></div>
            <div>
              <SectionTitle>Checkpoint trace</SectionTitle>
              {Object.keys(cp).length === 0 ? <div className="text-faint text-[12px]">No checkpoint saved.</div> : (
                <div className="space-y-2">
                  {Object.entries(cp).map(([k, v]) => (
                    <div key={k}>
                      <div className="text-[12px] font-medium">{k}{Array.isArray(v) ? <span className="text-faint"> ({v.length})</span> : null}</div>
                      {k === "internal" && Array.isArray(v) ? (
                        <ul className="text-[12px] space-y-0.5 pl-2">{(v as any[]).slice(0, 25).map((x, i) => <li key={i}><Badge>{x.doc_type}</Badge> {x.title} <span className="num text-faint text-[10.5px]">{x.doc_id}</span></li>)}</ul>
                      ) : typeof v === "object" && v !== null ? <Json value={v} /> : <span className="text-[12px]">{String(v)}</span>}
                    </div>
                  ))}
                </div>
              )}
            </div>
            <div>
              <SectionTitle>Result</SectionTitle>
              {j.result ? <Json value={restResult} /> : <div className="text-faint text-[12px]">No result yet.</div>}
            </div>
            {evidence.length > 0 && (
              <div>
                <SectionTitle>Evidence collected ({evidence.length})</SectionTitle>
                <ul className="space-y-1.5">
                  {evidence.map((e, i) => (
                    <li key={i} className="text-[12px] border-b border-line pb-1.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {e.new ? <Badge color="#16a34a">new</Badge> : <Badge>seen</Badge>}
                        <a href={safeHref(e.url)} target="_blank" rel="noopener noreferrer" className="hover:underline">{e.title ?? e.url}</a>
                      </div>
                      <div className="text-faint text-[11px]">{e.domain} · {fmtDate(e.published)}
                        {(e.failure_modes ?? []).length > 0 && <> · fm: {e.failure_modes.join(", ")}</>}
                        {(e.themes ?? []).length > 0 && <> · themes: {e.themes.join(", ")}</>}
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <div>
              <SectionTitle>Events log</SectionTitle>
              <ul className="num text-[11.5px] space-y-0.5">
                {(j.events ?? []).map((e: any, i: number) => (
                  <li key={i} className="flex gap-2">
                    <span className="text-faint whitespace-nowrap">{String(e.at).replace("T", " ").slice(0, 19)}</span>
                    <span className={e.level === "error" ? "text-red-500" : e.level === "warning" ? "text-amber-500" : "text-dim"}>{e.level}</span>
                    <span className="break-all">{e.message}</span>
                  </li>
                ))}
                {!(j.events ?? []).length && <li className="text-faint">No events.</li>}
              </ul>
            </div>
          </div>
        );
      }}
    </Q>
  );
}

/* ------------------------------------------------------------------------------------------- research */

function Research() {
  const areas = useApi<any[]>("/api/research/areas");
  const [qStatus, setQStatus] = useState("");
  const [qArea, setQArea] = useState("");
  const qs_ = useApi<any[]>(`/api/research/questions${qStatus ? `?status=${qStatus}` : ""}`, { refetchInterval: 15000 } as any);
  const [question, setQuestion] = useState("");
  const [area, setArea] = useState("market_gaps");
  const [priority, setPriority] = useState(0.8);
  const [ok, setOk] = useState<string | null>(null);
  const req = useApiMutation("POST", () => "/api/research/requests", ["/api/research/questions", "/api/jobs"]);
  const plan = useApiMutation("POST", () => "/api/director/plan", ["/api/research/questions", "/api/jobs"]);
  const [planRes, setPlanRes] = useState<any>(null);
  const [openQ, setOpenQ] = useState<number | null>(null);
  const approve = useApiMutation("POST", (b: { id: number }) => `/api/research/questions/${b.id}/approve`, ["/api/research/questions", "/api/jobs"]);
  const reject = useApiMutation("POST", (b: { id: number }) => `/api/research/questions/${b.id}/reject`, ["/api/research/questions"]);
  const areaLabel = Object.fromEntries((areas.data ?? []).map((a) => [a.id, a.label]));
  return (
    <div className="space-y-3">
      <div className="grid lg:grid-cols-2 gap-3">
        <Card title={<span className="flex items-center gap-1.5"><Send size={13} />Research request</span>} subtitle="Creates a research question and enqueues a research job">
          <form className="space-y-2" onSubmit={(e) => {
            e.preventDefault(); setOk(null);
            req.mutate({ question: question.trim(), area, priority } as any, {
              onSuccess: (r: any) => { setOk(`Question #${r.question_id} → job #${r.job_id}${r.deduped ? " (existing job reused)" : ""}`); setQuestion(""); },
            });
          }}>
            <label className="block text-[12px] text-dim">Question
              <Textarea rows={2} value={question} onChange={(e) => setQuestion(e.target.value)} minLength={8} maxLength={500} required
                placeholder="e.g. Which personal agents support Polish voice calls to businesses?" className="mt-1" />
            </label>
            <div className="flex flex-wrap gap-3 items-center">
              <Select label="Area" value={area} onChange={setArea} options={(areas.data ?? [{ id: "market_gaps", label: "Market gaps" }]).map((a: any) => ({ value: a.id, label: a.label }))} />
              <label className="inline-flex items-center gap-2 text-[12.5px] text-dim">Priority
                <input type="range" min={0} max={1} step={0.05} value={priority} onChange={(e) => setPriority(Number(e.target.value))} aria-label="Priority" />
                <span className="num">{priority.toFixed(2)}</span>
              </label>
              <Button type="submit" variant="primary" disabled={req.isPending || question.trim().length < 8}>{req.isPending ? "Submitting…" : "Submit"}</Button>
            </div>
            {areas.data && <div className="text-faint text-[11.5px]">{areas.data.find((a) => a.id === area)?.question} · providers: {(areas.data.find((a) => a.id === area)?.providers ?? []).join(", ")}</div>}
            {ok && <div className="text-[12px] text-emerald-500">{ok}</div>}
            <MutationError error={req.error} />
          </form>
        </Card>
        <Card title={<span className="flex items-center gap-1.5"><Bot size={13} />Research Director</span>}
          subtitle="Scans for gaps (untracked products, missing DODDY capabilities, blind spots), creates questions and enqueues the top ones">
          <Button variant="primary" disabled={plan.isPending} onClick={() => plan.mutate({} as any, { onSuccess: setPlanRes })}>
            <Play size={13} />{plan.isPending ? "Planning…" : "Run Director now"}
          </Button>
          <div className="mt-2"><MutationError error={plan.error} /></div>
          {planRes && (
            <div className="mt-3 text-[12.5px] space-y-1">
              <div>{planRes.questions_created} questions created · {planRes.questions_rescored ?? 0} rescored · {planRes.questions_reopened ?? 0} reopened ·{" "}
                {planRes.enqueued?.length ?? 0} jobs enqueued · {planRes.open_questions} open questions
                {planRes.awaiting_approval > 0 && <> · <b>{planRes.awaiting_approval} model-proposed awaiting approval</b></>}</div>
              <ul className="list-disc pl-5">{(planRes.enqueued ?? []).map((e: any) => <li key={e.job_id}>job #{e.job_id}: {e.question}</li>)}</ul>
            </div>
          )}
        </Card>
      </div>
      <Card pad={false} title={<span className="flex items-center gap-1.5"><ListTodo size={13} />Research questions</span>}
        actions={<div className="flex gap-2">
          <Select label="Status" value={qStatus} onChange={setQStatus} options={[{ value: "", label: "All" }, ...["open", "investigating", "answered", "stale", "rejected"].map((s) => ({ value: s, label: s }))]} />
          <Select label="Area" value={qArea} onChange={setQArea} options={[{ value: "", label: "All" }, ...(areas.data ?? []).map((a) => ({ value: a.id, label: a.label }))]} />
        </div>}>
        <div className="px-4"><MutationError error={approve.error ?? reject.error} /></div>
        <Q q={qs_} rows={6} isEmpty={(d) => !d.length} empty={<Empty title="No research questions" />}>
          {(d) => {
            const list = d.filter((x) => !qArea || x.area === qArea);
            return (
              <TableWrap>
                <table className="data">
                  <thead><tr><th>ID</th><th>Question</th><th>Area</th><th>Status</th><th className="text-right" title="Value of information (importance × uncertainty × weight × emerging evidence × contradictions × area yield)">VOI</th><th>Gap signal</th><th>By</th><th>Job</th></tr></thead>
                  <tbody>
                    {list.map((x) => (
                      <tr key={x.id}>
                        <td className="num">{x.id}</td>
                        <td className="min-w-[320px]"><button className="text-left hover:underline" onClick={() => setOpenQ(x.id)}>{x.question}</button><div className="text-faint text-[11.5px]">{x.rationale}</div>
                          {x.answer && <div className="text-[12px] text-dim mt-1 border-l-2 border-line pl-2">{x.answer}</div>}</td>
                        <td className="text-[12px]">{areaLabel[x.area] ?? x.area}</td>
                        <td>{x.needs_approval ? (
                          <div className="space-y-1" title="Proposed by the model as a follow-up. It spends no budget until a person approves it.">
                            <Badge color="#7c3aed">awaiting approval</Badge>
                            <div className="flex gap-1">
                              <Button size="sm" variant="primary" disabled={approve.isPending} onClick={() => approve.mutate({ id: x.id })} aria-label={`Approve question ${x.id}`}>Approve</Button>
                              <Button size="sm" variant="ghost" disabled={reject.isPending} onClick={() => reject.mutate({ id: x.id })} aria-label={`Reject question ${x.id}`}>Reject</Button>
                            </div>
                          </div>
                        ) : <Badge color={{ open: "#0284c7", investigating: "#d97706", answered: "#16a34a", rejected: "#94a3b8" }[x.status as string] ?? "#64748b"}>{x.status}</Badge>}</td>
                        <td className="num text-right">{Number(x.voi ?? x.priority).toFixed(2)}</td>
                        <td className="num text-[11px] text-dim max-w-[240px] break-all"><GapSignal raw={x.gap_signal} /></td>
                        <td className="text-[12px]">{x.created_by}</td>
                        <td className="num text-[12px]">{x.job_id ? `#${x.job_id}` : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableWrap>
            );
          }}
        </Q>
      </Card>
      <QuestionDrawer id={openQ} onClose={() => setOpenQ(null)} onOpen={setOpenQ} />
    </div>
  );
}

/* ------------------------------------------------------------------------------------------- schedules */

function Schedules() {
  const q = useApi<any[]>("/api/schedules", { refetchInterval: 15000 } as any);
  const patch = useApiMutation("PATCH", (b: any) => `/api/schedules/${b.id}`, ["/api/schedules"]);
  return (
    <div className="space-y-3">
      <Note>Intervals adapt between min and max from each run's information yield (EMA): productive sources are polled more often, unproductive ones back off. Importance scales the job priority.</Note>
      <MutationError error={patch.error} />
      <Card pad={false} title="Schedules">
        <Q q={q} rows={6} isEmpty={(d) => !d.length} empty={<Empty title="No schedules" />}>
          {(d) => (
            <TableWrap>
              <table className="data">
                <thead><tr><th>Schedule</th><th>Job kind</th><th>Enabled</th><th>Importance</th><th>Interval (base · min–max)</th><th>Yield EMA</th><th>Last run</th><th>Next run</th></tr></thead>
                <tbody>
                  {d.map((s) => (
                    <tr key={s.id}>
                      <td className="min-w-[200px]"><div className="font-medium">{s.id}</div><div className="text-faint text-[11.5px]">{s.description}</div></td>
                      <td><Badge>{s.job_kind}</Badge></td>
                      <td>
                        <label className="inline-flex items-center gap-1.5 text-[12px]">
                          <input type="checkbox" checked={!!s.enabled} disabled={patch.isPending}
                            onChange={(e) => patch.mutate({ id: s.id, body: { enabled: e.target.checked } })} aria-label={`Enable ${s.id}`} />
                          {s.enabled ? "on" : "off"}
                        </label>
                      </td>
                      <td><ImportanceInput value={s.importance} onSave={(v) => patch.mutate({ id: s.id, body: { importance: v } })} label={s.id} /></td>
                      <td className="num text-[12px]">
                        <b>{fmtInterval(s.interval_s)}</b> <span className="text-faint">({fmtInterval(s.base_interval_s)} · {fmtInterval(s.min_interval_s)}–{fmtInterval(s.max_interval_s)})</span>
                        <div className="w-28 h-1 bg-panel2 rounded mt-1 overflow-hidden" aria-hidden>
                          <div className="h-full bg-accent" style={{ width: `${s.max_interval_s > s.min_interval_s ? ((s.interval_s - s.min_interval_s) / (s.max_interval_s - s.min_interval_s)) * 100 : 50}%` }} />
                        </div>
                      </td>
                      <td className="num">{s.yield_ema !== null && s.yield_ema !== undefined ? Number(s.yield_ema).toFixed(2) : "—"}</td>
                      <td className="text-[12px] whitespace-nowrap" title={s.last_run_at}>{fmtAgo(s.last_run_at)}{s.last_job_id ? <span className="text-faint"> · #{s.last_job_id}</span> : null}</td>
                      <td className="text-[12px] whitespace-nowrap" title={s.next_run_at}>{s.next_run_at ? s.next_run_at.replace("T", " ").slice(0, 16) : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableWrap>
          )}
        </Q>
      </Card>
    </div>
  );
}

function ImportanceInput({ value, onSave, label }: { value: number; onSave: (v: number) => void; label: string }) {
  const [v, setV] = useState(String(value));
  const dirty = Number(v) !== value;
  const valid = v !== "" && !isNaN(Number(v)) && Number(v) >= 0 && Number(v) <= 1;
  return (
    <div className="inline-flex items-center gap-1">
      <Input type="number" min={0} max={1} step={0.05} value={v} onChange={(e) => setV(e.target.value)} className="w-20" aria-label={`Importance for ${label}`} />
      {dirty && <Button size="sm" disabled={!valid} onClick={() => onSave(Number(v))}>Save</Button>}
    </div>
  );
}

/* ------------------------------------------------------------------------------------------- metrics */

function Metrics() {
  const q = useApi<any>("/api/research/metrics", { refetchInterval: 30000 } as any);
  return (
    <Q q={q} rows={10}>
      {(d) => {
        const c = d.current ?? {};
        const llm = d.llm ?? {};
        const hist = [...(d.history ?? [])].reverse();
        const cats = Object.entries<number>(d.categories ?? {});
        return (
          <div className="space-y-4">
            <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-8 gap-3">
              <Stat label="Research runs" value={c.research_runs ?? 0} hint={`${c.research_succeeded ?? 0} ok · ${c.research_failed ?? 0} failed`} tone={c.research_failed ? "warn" : undefined} />
              <Stat label="New sources" value={c.unique_new_sources ?? 0} hint={`${c.sources_collected ?? 0} collected`} />
              <Stat label="Duplicate rate" value={pct(c.duplicate_rate, 1)} />
              <Stat label="Information gain" value={c.information_gain?.toFixed?.(2) ?? "—"} />
              <Stat label="Findings" value={c.findings ?? 0} hint={`mean conf. ${pct(c.mean_finding_confidence)}`} />
              <Stat label="Unsupported claims" value={pct(c.unsupported_claim_rate, 1)} tone={c.unsupported_claim_rate > 0 ? "bad" : "good"} />
              <Stat label="Source quality" value={pct(c.mean_source_quality)} hint={`${(c.sources_total ?? 0).toLocaleString()} sources`} />
              <Stat label="Research cost" value={`$${(c.research_cost_usd ?? 0).toFixed(2)}`} hint={`$${(c.cost_per_new_source ?? 0).toFixed(3)}/new source`} />
            </div>
            <div className="grid lg:grid-cols-3 gap-4">
              <Card title={<span className="flex items-center gap-1.5"><Cpu size={13} />LLM usage & routing</span>}>
                {llm.status && (
                  <div className="mb-2 space-y-1.5">
                    <Note>{llm.status.message}</Note>
                    <KV k="Last success">{llm.status.last_success_at ? fmtAgo(llm.status.last_success_at) : "never"}</KV>
                    {llm.status.last_error && (
                      <KV k="Last error">
                        <span className="text-[12px]">{fmtAgo(llm.status.last_error.created_at)} · {llm.status.last_error.purpose} · {llm.status.last_error.error ?? "no reason was recorded"}</span>
                      </KV>
                    )}
                    <KV k="Last 24 h">{llm.status.last_24h.calls} calls · {llm.status.last_24h.ok} ok · {llm.status.last_24h.failed} failed · {llm.status.last_24h.cache_hits} from cache</KV>
                  </div>
                )}
                <KV k="Calls">{llm.calls ?? 0} · {llm.cache_hits ?? 0} cache hits</KV>
                <KV k="Tokens">{(llm.input_tokens ?? 0).toLocaleString()} in · {(llm.output_tokens ?? 0).toLocaleString()} out</KV>
                <KV k="Cost">${(llm.cost_usd ?? 0).toFixed(3)} total · ${(llm.spent_today ?? 0).toFixed(3)} today / ${(llm.daily_budget ?? 0).toFixed(2)} budget</KV>
                <div className="my-1.5 h-1.5 bg-panel2 rounded overflow-hidden" aria-label="Daily budget used"><div className="h-full bg-accent" style={{ width: `${Math.min(100, ((llm.spent_today ?? 0) / (llm.daily_budget || 1)) * 100)}%` }} /></div>
                <SectionTitle>Routing</SectionTitle>
                {Object.entries(llm.routing ?? {}).map(([k, v]) => <KV key={k} k={k}><span className="num text-[12px]">{String(v)}</span></KV>)}
                {(llm.by_model ?? []).length > 0 && (
                  <>
                    <SectionTitle>By model</SectionTitle>
                    <Json value={llm.by_model} />
                  </>
                )}
              </Card>
              <Card pad={false} title="Research providers" className="lg:col-span-2">
                <TableWrap maxH="max-h-[320px]">
                  <table className="data">
                    <thead><tr><th>Provider</th><th>Evidence kind</th><th>Available</th><th className="text-right">$/query</th><th>Needs</th></tr></thead>
                    <tbody>
                      {(d.providers ?? []).map((p: any) => (
                        <tr key={p.name}>
                          <td className="font-medium">{p.name}</td>
                          <td><Badge>{p.evidence_kind}</Badge></td>
                          <td>{p.available ? <Badge color="#16a34a">available</Badge> : <Badge color="#dc2626">unavailable</Badge>}</td>
                          <td className="num text-right">{Number(p.cost_per_query_usd ?? 0).toFixed(3)}</td>
                          <td className="text-[12px] text-dim">{p.needs || "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </TableWrap>
              </Card>
            </div>
            <div className="grid lg:grid-cols-3 gap-4">
              <Card title="Evidence quality by source kind">
                <Chart height={240} ariaLabel="Source count and mean quality by source kind" option={{
                  tooltip: { trigger: "axis", axisPointer: { type: "shadow" } }, legend: { top: 0 }, grid: { top: 30 },
                  xAxis: [{ type: "value", name: "sources" }, { type: "value", max: 1, show: false }],
                  yAxis: { type: "category", inverse: true, data: (d.evidence_quality ?? []).map((x: any) => x.kind), axisLabel: { fontSize: 10, width: 140, overflow: "truncate" } },
                  series: [
                    { type: "bar", name: "sources", data: (d.evidence_quality ?? []).map((x: any) => x.n), itemStyle: { color: PALETTE[0] }, barMaxWidth: 12 },
                    { type: "scatter", name: "mean quality", xAxisIndex: 1, data: (d.evidence_quality ?? []).map((x: any) => x.q), itemStyle: { color: PALETTE[3] } },
                  ],
                }} />
              </Card>
              <Card title="Current observations by evidence category">
                {cats.length ? <Chart height={240} ariaLabel="Observations by category" option={{
                  tooltip: { trigger: "item" },
                  series: [{ type: "pie", radius: ["40%", "72%"], data: cats.map(([k, v]) => ({ name: CATEGORY_META[k]?.label ?? k, value: v, itemStyle: { color: CATEGORY_META[k]?.color } })), label: { show: false }, top: 40 }],
                  legend: { top: 0 },
                }} /> : <Empty title="No observations" />}
              </Card>
              <Card title="Runs and new sources by area">
                <ul className="space-y-1 text-[12.5px]">
                  {Object.entries<any>(c.by_area ?? {}).map(([k, v]) => <li key={k} className="flex justify-between gap-2"><span>{k}</span><span className="num text-faint">{v.runs} runs · {v.new_sources}/{v.sources} new</span></li>)}
                  {!Object.keys(c.by_area ?? {}).length && <li className="text-faint">No research runs yet.</li>}
                </ul>
                <SectionTitle>Blind spots ({c.blind_spots?.length ?? 0})</SectionTitle>
                <div className="flex flex-wrap gap-1">{(c.blind_spots ?? []).map((b: string) => <Badge key={b}>{b}</Badge>)}</div>
              </Card>
            </div>
            {hist.length > 1 && (
              <Card title="Metric history">
                <Chart height={220} ariaLabel="Research metric history" option={{
                  tooltip: { trigger: "axis" }, legend: { top: 0 }, grid: { top: 30 },
                  xAxis: { type: "category", data: hist.map((h: any) => String(h.at).slice(0, 16).replace("T", " ")) },
                  yAxis: { type: "value", max: 1 },
                  series: ["information_gain", "duplicate_rate", "mean_source_quality", "unsupported_claim_rate"].map((k) => ({ type: "line", name: k, data: hist.map((h: any) => h.metrics?.[k] ?? null), showSymbol: false })),
                }} />
              </Card>
            )}
            <Card pad={false} title="Ingest runs">
              <TableWrap maxH="max-h-[320px]">
                <table className="data">
                  <thead><tr><th>ID</th><th>Connector</th><th>Status</th><th>Started</th><th>Duration</th><th>Stats</th></tr></thead>
                  <tbody>
                    {(d.ingest_runs ?? []).map((r: any) => (
                      <tr key={r.id}>
                        <td className="num">{r.id}</td><td>{r.connector}</td><td><JobStatus status={r.status} /></td>
                        <td className="text-[12px] whitespace-nowrap">{fmtAgo(r.started_at)}</td>
                        <td className="num text-[12px]">{duration(r.started_at, r.finished_at)}</td>
                        <td className="text-[11.5px] text-dim">
                          {Object.entries(r.stats ?? {}).filter(([k]) => k !== "errors" && k !== "files").map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(" · ")}
                          {(r.stats?.errors ?? []).length > 0 && <div className="text-red-500">{r.stats.errors.join("; ")}</div>}
                          {r.error && <div className="text-red-500">{r.error}</div>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableWrap>
            </Card>
          </div>
        );
      }}
    </Q>
  );
}

/* ------------------------------------------------------------------------------------------- proposals */

function Proposals() {
  const q = useApi<any[]>("/api/research/proposals");
  return (
    <div className="space-y-3">
      <Note><ShieldCheck size={12} className="inline mr-1 -mt-0.5" />The research loop proposes changes to its own behaviour. <b>Guarded</b> proposals (permissions, security, evaluation criteria) can only be promoted with explicit human confirmation.</Note>
      <Q q={q} rows={5} isEmpty={(d) => !d.length} empty={<Card><Empty title="No improvement proposals" /></Card>}>
        {(d) => <div className="space-y-2">{d.map((p) => <ProposalRow key={p.id} p={p} />)}</div>}
      </Q>
    </div>
  );
}

function ProposalRow({ p }: { p: any }) {
  const [status, setStatus] = useState(p.status);
  const [confirmed, setConfirmed] = useState(false);
  const m = useApiMutation("PATCH", () => `/api/research/proposals/${p.id}`, ["/api/research/proposals"]);
  const needsConfirm = !!p.guarded && status === "promoted";
  const parse = (s: any) => { try { return typeof s === "string" ? JSON.parse(s) : s; } catch { return s; } };
  return (
    <Card title={<span className="flex flex-wrap items-center gap-2"><Lightbulb size={13} />{p.proposal}{p.guarded ? <Badge color="#dc2626">guarded</Badge> : null}</span>}
      subtitle={`#${p.id} · ${p.area} · ${p.status} · updated ${fmtAgo(p.updated_at)}`}>
      <div className="grid md:grid-cols-[1fr_auto] gap-3 items-start">
        <div className="text-[12.5px] space-y-1.5">
          <div><span className="text-faint">Rationale: </span>{p.rationale}</div>
          {p.baseline && <details><summary className="text-faint cursor-pointer text-[12px]">Baseline</summary><Json value={parse(p.baseline)} /></details>}
          {p.candidate && <details><summary className="text-faint cursor-pointer text-[12px]">Candidate</summary><Json value={parse(p.candidate)} /></details>}
        </div>
        <div className="flex flex-col gap-2 min-w-[220px]">
          <Select label="Status" value={status} onChange={setStatus} options={["proposed", "evaluating", "promoted", "rejected"].map((s) => ({ value: s, label: s }))} />
          {needsConfirm && (
            <label className="inline-flex items-start gap-1.5 text-[12px] text-amber-500">
              <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} className="mt-0.5" />
              I have reviewed this guarded change and confirm promotion.
            </label>
          )}
          <Button size="sm" variant="primary" disabled={status === p.status || m.isPending || (needsConfirm && !confirmed)}
            onClick={() => m.mutate({ status, human_confirmed: needsConfirm ? confirmed : false } as any)}>Apply</Button>
          <MutationError error={m.error} />
        </div>
      </div>
    </Card>
  );
}

/* ------------------------------------------------------------------------------------------- findings */

function Findings() {
  const q = useApi<any[]>("/api/findings");
  const [cat, setCat] = useState("");
  const [text, setText] = useState("");
  const [minConf, setMinConf] = useState("0");
  return (
    <Card pad={false} title="Findings" subtitle="Claims extracted by research jobs, each with its sources and verification method"
      actions={<ExportButton dataset="findings" />}>
      <Q q={q} rows={8} isEmpty={(d) => !d.length} empty={<Empty title="No findings yet">Run research jobs to produce findings.</Empty>}>
        {(d) => {
          const cats = [...new Set(d.map((f) => f.category))];
          const t = text.toLowerCase();
          const list = d.filter((f) => (!cat || f.category === cat) && (f.confidence ?? 0) >= Number(minConf) && (!t || String(f.claim).toLowerCase().includes(t)));
          return (
            <>
              <div className="flex flex-wrap gap-2 items-center px-4 py-2.5 border-b border-line">
                <Input aria-label="Filter findings" placeholder="Filter claims…" value={text} onChange={(e) => setText(e.target.value)} className="w-60" />
                <Select label="Category" value={cat} onChange={setCat} options={[{ value: "", label: "All" }, ...cats.map((c) => ({ value: c, label: CATEGORY_META[c]?.label ?? c }))]} />
                <Select label="Min confidence" value={minConf} onChange={setMinConf} options={["0", "0.3", "0.5", "0.7", "0.9"].map((c) => ({ value: c, label: pct(Number(c)) }))} />
                <span className="text-faint text-[12px]">{list.length} of {d.length}</span>
              </div>
              <TableWrap>
                <table className="data">
                  <thead><tr><th>ID</th><th>Claim</th><th>Category</th><th className="text-right">Conf.</th><th>Sources</th><th>Entities</th><th>Q / Job</th><th>Created</th></tr></thead>
                  <tbody>
                    {list.map((f) => (
                      <tr key={f.id}>
                        <td className="num">{f.id}</td>
                        <td className="min-w-[280px]"><div className={f.stale_reason ? "line-through decoration-faint" : undefined}>{f.claim}</div><div className="text-faint text-[11px]">{f.verification}</div>
                          {f.stale_reason && <Badge color="#d97706" title={f.stale_reason}>stale citation</Badge>}
                          {(f.contradicts ?? []).length > 0 && <Badge color="#dc2626">contradicts #{f.contradicts.join(", #")}</Badge>}</td>
                        <td><CategoryPill category={f.category} /></td>
                        <td className="num text-right">{pct(f.confidence)}</td>
                        <td className="text-[12px]">{(f.source_urls ?? []).map((u: string) => <div key={u}><SourceLink url={u} /></div>)}</td>
                        <td className="text-[12px]">{(f.entity_ids ?? []).map((e: string) => e.startsWith("product:") ? <Link key={e} to={`/competitors/${e.slice(8)}`} className="block">{e.slice(8)}</Link> : <div key={e}>{e}</div>)}</td>
                        <td className="num text-[12px] whitespace-nowrap">Q{f.question_id ?? "—"} · #{f.job_id ?? "—"}</td>
                        <td className="text-[12px] whitespace-nowrap">{fmtDate(f.created_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableWrap>
            </>
          );
        }}
      </Q>
    </Card>
  );
}


function GapSignal({ raw }: { raw?: string | null }) {
  if (!raw) return <>—</>;
  let g: any = null;
  try { g = raw.trim().startsWith("{") ? JSON.parse(raw) : null; } catch { g = null; }
  if (!g) return <>{raw}</>;
  const v = g.voi ?? {};
  const parts = [["imp", v.importance], ["unc", v.uncertainty], ["w", v.weight], ["new", v.emerging], ["contra", v.contradictions], ["yield", v.yield_factor]]
    .filter(([, x]) => x !== undefined && x !== null).map(([k, x]) => `${k} ${Number(x).toFixed(2)}`);
  return <span title={parts.join(" · ")}>{g.signal}<div className="text-faint">{parts.join(" · ")}</div></span>;
}
