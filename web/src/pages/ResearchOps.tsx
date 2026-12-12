import { Activity, Ban, Bot, Cpu, Lightbulb, ListTodo, Play, RefreshCw, RotateCw, Send, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ExportButton } from "../components/Actions";
import { Badge, Bar, Button, Card, CategoryPill, Empty, Input, Note, PageHeader, Q, Select, SourceLink, Tabs, Tag, Textarea, byFirmness, categoryFill, type Tone } from "../components/ui";
import { Dot, Fig, Hero, MiniLine, SegBar } from "../components/viz";
import { qs, useApi, useApiMutation } from "../lib/api";
import { CATEGORY_META, fmtAgo, fmtDate, pct } from "../lib/format";
import { Drawer, fmtInterval, Json, JobStatus, KV, MutationError, SectionTitle, TableWrap } from "./b/common";
import { Claims, Contradictions, Monitors, Providers, QuestionDrawer } from "./ops/Evidence";
import { ClaimReview } from "./ops/Review";
import { safeHref } from "../lib/format";

type TabId = "jobs" | "research" | "monitors" | "claims" | "review" | "contradictions" | "providers" | "schedules" | "metrics" | "proposals" | "findings";
const JOB_KINDS = ["paeval_ingest", "paeval_history", "briefing", "opportunities", "metrics", "doddy_ingest", "director_plan",
  "monitor_provision", "consumer_analysis", "forecast", "claim_review_sample"];
const ALL_KINDS = ["research", ...JOB_KINDS];
const STATUSES = ["queued", "running", "succeeded", "failed", "cancelled"];
/** Research question status: open and not yet investigated is striped (nothing found), investigating light blue, answered blue, rejected gray. */
const Q_STATUS_TONE: Record<string, Tone> = { open: "gap", investigating: "soft", answered: "pos", rejected: "mid", stale: "mid" };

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
                          <td className="text-[12px] text-neg max-w-[260px] truncate" title={j.error ?? ""}>{j.error ?? ""}</td>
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
              {j.cancel_requested ? <Tag tone="gap">cancel requested</Tag> : null}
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
              {j.error && <KV k="Error"><span className="text-neg">{j.error}</span></KV>}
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
                        {e.new ? <Tag tone="pos">new</Tag> : <Badge>seen</Badge>}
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
                    <span className={e.level === "error" ? "text-neg" : e.level === "warning" ? "text-ink font-medium" : "text-dim"}>{e.level}</span>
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
            {ok && <div className="text-[12px] text-ink" role="status">{ok}</div>}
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
                            <Tag tone="gap">awaiting approval</Tag>
                            <div className="flex gap-1">
                              <Button size="sm" variant="primary" disabled={approve.isPending} onClick={() => approve.mutate({ id: x.id })} aria-label={`Approve question ${x.id}`}>Approve</Button>
                              <Button size="sm" variant="ghost" disabled={reject.isPending} onClick={() => reject.mutate({ id: x.id })} aria-label={`Reject question ${x.id}`}>Reject</Button>
                            </div>
                          </div>
                        ) : <Tag tone={Q_STATUS_TONE[x.status as string] ?? "mid"}>{x.status}</Tag>}</td>
                        <td className="num text-right">{Number(x.voi ?? x.priority).toFixed(2)}</td>
                        <td className="num text-[11px] text-dim min-w-[13rem] max-w-[260px] [overflow-wrap:anywhere]"><GapSignal raw={x.gap_signal} /></td>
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
                        <div className="w-28 mt-1"><Bar value={s.max_interval_s > s.min_interval_s ? (s.interval_s - s.min_interval_s) / (s.max_interval_s - s.min_interval_s) : 0.5} /></div>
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
            <div className="space-y-5" data-testid="ro-kpis">
              <Hero value={c.research_runs ?? 0}>research runs
                <div className="text-[12px] text-faint">{c.research_succeeded ?? 0} ok · {c.research_failed ?? 0} failed</div>
              </Hero>
              <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-x-8 gap-y-5">
                <Fig n={c.unique_new_sources ?? 0} label="new sources" hint={`${c.sources_collected ?? 0} collected`} />
                <Fig n={pct(c.duplicate_rate, 1)} label="duplicate rate" />
                <Fig n={c.information_gain?.toFixed?.(2) ?? "—"} label="information gain" />
                <Fig n={c.findings ?? 0} label="findings" hint={`mean conf. ${pct(c.mean_finding_confidence)}`} />
                <Fig n={<span className={c.unsupported_claim_rate > 0 ? "text-neg" : undefined}>{pct(c.unsupported_claim_rate, 1)}</span>} label="unsupported claims" />
                <Fig n={pct(c.mean_source_quality)} label="source quality" hint={`${(c.sources_total ?? 0).toLocaleString()} sources`} />
                <Fig n={`$${(c.research_cost_usd ?? 0).toFixed(2)}`} label="research cost" hint={`$${(c.cost_per_new_source ?? 0).toFixed(3)}/new source`} />
              </div>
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
                <div className="my-1.5" role="img" aria-label="Daily budget used"><Bar value={(llm.spent_today ?? 0) / (llm.daily_budget || 1)} /></div>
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
                          <td>{p.available ? <Tag tone="pos">available</Tag> : <Tag tone="mid">unavailable</Tag>}</td>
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
              <Card title="Evidence quality by source kind" subtitle="Sources collected per kind, and their mean quality on its own 0–1 scale">
                {(d.evidence_quality ?? []).length ? (
                  <ul className="space-y-1.5" data-testid="evidence-quality">
                    <li className="grid grid-cols-[minmax(0,6.5rem)_minmax(0,1fr)_2.25rem_5.25rem] gap-x-2 text-[11px] text-faint"><span>kind</span><span /><span className="text-right">n</span><span>mean quality</span></li>
                    {(d.evidence_quality as any[]).map((x) => {
                      const mx = Math.max(1, ...(d.evidence_quality as any[]).map((y) => y.n));
                      return (
                        <li key={x.kind} className="grid grid-cols-[minmax(0,6.5rem)_minmax(0,1fr)_2.25rem_5.25rem] gap-x-2 items-center text-[12.5px]">
                          <span className="break-words leading-tight" title={x.kind}>{x.kind}</span>
                          <Bar value={x.n} max={mx} />
                          <span className="num text-right font-semibold">{x.n}</span>
                          <span className="flex items-center gap-1.5"><span className="w-8"><Bar value={x.q} color="var(--viz-gray)" /></span><span className="num text-dim">{Number(x.q).toFixed(2)}</span></span>
                        </li>
                      );
                    })}
                  </ul>
                ) : <Empty title="No sources yet" />}
              </Card>
              <Card title="Current observations by evidence category" subtitle="Each category keeps its own count; none is merged into a score">
                {cats.length ? (
                  <div data-testid="obs-categories">
                    <SegBar height={12} label={`Observations by evidence category: ${cats.map(([k, v]) => `${v} ${CATEGORY_META[k]?.label ?? k}`).join(", ")}`}
                      segs={byFirmness(cats, ([k]) => k).map(([k, v]) => ({ key: k, value: v, color: categoryFill(k), title: `${CATEGORY_META[k]?.label ?? k}: ${v.toLocaleString()}` }))} />
                    <ul className="mt-3 space-y-1">
                      {byFirmness(cats, ([k]) => k).map(([k, v]) => <li key={k} className="flex items-center gap-2 text-[12.5px]"><Dot color={categoryFill(k)} /><span className="flex-1">{CATEGORY_META[k]?.label ?? k}</span><span className="num">{v.toLocaleString()}</span></li>)}
                    </ul>
                  </div>
                ) : <Empty title="No observations" />}
              </Card>
              <Card title="Runs and new sources by area">
                <ul className="space-y-1 text-[12.5px]">
                  {Object.entries<any>(c.by_area ?? {}).map(([k, v]) => <li key={k} className="flex justify-between gap-2"><span>{k}</span><span className="num text-faint">{v.runs} runs · {v.new_sources}/{v.sources} new</span></li>)}
                  {!Object.keys(c.by_area ?? {}).length && <li className="text-faint">No research runs yet.</li>}
                </ul>
                <div className="mt-4"><SectionTitle>Blind spots ({c.blind_spots?.length ?? 0})</SectionTitle></div>
                <div className="flex flex-wrap gap-1">{(c.blind_spots ?? []).map((b: string) => <Badge key={b}>{b}</Badge>)}</div>
              </Card>
            </div>
            {hist.length > 1 && (
              <Card title="Metric history" subtitle="One chart per metric, each on its own scale; hover for the value at a run">
                <div className="grid md:grid-cols-2 gap-x-8 gap-y-6" data-testid="ro-history">
                  {([["information_gain", "Information gain"], ["duplicate_rate", "Duplicate rate"], ["mean_source_quality", "Mean source quality"], ["unsupported_claim_rate", "Unsupported claim rate"]] as const).map(([k, label], i) => {
                    const xs = hist.map((h: any) => new Date(h.at).getTime());
                    const ys = hist.map((h: any) => (typeof h.metrics?.[k] === "number" ? h.metrics[k] : null));
                    const last = ys.length - 1;
                    return <MiniLine key={k} title={label} delay={`${i * 0.1}s`} xs={xs} ys={ys} now={{ x: xs[last], y: ys[last] }} nowText={ys[last] === null ? "not recorded" : `latest ${Number(ys[last]).toFixed(2)}`}
                      xFmt={(x) => new Date(x).toISOString().slice(5, 16).replace("T", " ")} yFmt={(y) => y.toFixed(2)} xName="run at" ariaLabel={`${label} across ${hist.length} metric runs`} />;
                  })}
                </div>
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
                          {(r.stats?.errors ?? []).length > 0 && <div className="text-neg">{r.stats.errors.join("; ")}</div>}
                          {r.error && <div className="text-neg">{r.error}</div>}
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
    <Card title={<span className="flex flex-wrap items-center gap-2"><Lightbulb size={13} />{p.proposal}{p.guarded ? <Tag tone="neg">guarded</Tag> : null}</span>}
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
            <label className="inline-flex items-start gap-1.5 text-[12px] text-ink font-medium">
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
                          {f.stale_reason && <Tag tone="gap" title={f.stale_reason}>stale citation</Tag>}
                          {(f.contradicts ?? []).length > 0 && <Tag tone="neg">contradicts #{f.contradicts.join(", #")}</Tag>}</td>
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
