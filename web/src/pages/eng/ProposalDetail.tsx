import { FileText, Link2, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, useApi, useApiMutation } from "../../lib/api";
import { fmtDate } from "../../lib/format";
import { Badge, Button, Card, Note, Q, SourceLink, Textarea } from "../../components/ui";
import { CopyButton, KV, List, Path, ProposalStatusPill, Section, VerdictPill, label } from "./shared";
import { safeHref } from "../../lib/format";

/** One engineering proposal: evidence drill-down, components, plan, success metrics tied to lab tasks, status workflow, draft issue. */
export function ProposalDetail({ id }: { id: string }) {
  const q = useApi<any>(`/api/engineering/proposals/${encodeURIComponent(id)}`);
  return <Q q={q} rows={10}>{(p) => <Body p={p} />}</Q>;
}

function Body({ p }: { p: any }) {
  const ev = p.evidence ?? {};
  const [showIssue, setShowIssue] = useState(false);
  const issue = useApi<string>(showIssue ? `/api/engineering/proposals/${encodeURIComponent(p.id)}/issue` : null, { staleTime: 0 });
  return (
    <Card title={<span className="flex items-center gap-2 flex-wrap">{p.title}</span>}
      subtitle={<span className="font-mono">{p.id}</span>}
      actions={<div className="flex gap-1.5"><VerdictPill verdict={p.verdict} /><ProposalStatusPill status={p.status} /></div>}>
      <div className="space-y-3 text-[13px]">
        <div className="flex flex-wrap gap-1.5">
          {p.domain && <Badge>{label(p.domain)}</Badge>}
          <Badge title={p.score_basis?.formula}>score {p.score ?? "—"}</Badge>
          <Badge title={p.effort?.scale}>effort {p.effort?.estimate ?? "?"} (estimate)</Badge>
          {p.guarded && <Badge color="#f87171" title="Touches permissions, security or evaluation criteria: accepting it needs explicit human confirmation"><ShieldAlert size={11} />guarded</Badge>}
          {p.stale && <Badge color="#94a3b8" title="The generator no longer produces this proposal from current evidence; kept for history">stale</Badge>}
          <Badge>{p.origin}{p.generator_version ? ` v${p.generator_version}` : ""}</Badge>
          {p.commit_sha && <Badge title={p.commit_sha}>commit {String(p.commit_sha).slice(0, 8)}</Badge>}
        </div>
        <KV k="Problem">{p.problem}</KV>
        <KV k="Approach">{p.approach || <span className="text-faint">not set</span>}</KV>
        <KV k="Alternatives"><List items={p.alternatives} /></KV>
        <KV k="Effort">{p.effort?.estimate} — {p.effort?.basis}. <span className="text-faint">{p.effort?.scale}</span></KV>
        <KV k="Risks"><List items={p.risks} /></KV>
        <KV k="Acceptance criteria"><List items={p.acceptance_criteria} /></KV>
        <KV k="Dependencies">
          <List items={(p.dependencies ?? []).map((d: any) => typeof d === "string" ? d : <>{d.title ?? (d.flag ? `feature flag ${d.flag}` : d.id)} <span className="text-faint">({label(d.type ?? d.kind)}{d.severity ? `, ${d.severity}` : ""})</span></>)} />
        </KV>
        <KV k="Success metrics">
          {!p.success_metrics?.length ? <span className="text-faint">none</span> : (
            <ul className="space-y-1">
              {p.success_metrics.map((m: any, i: number) => (
                <li key={i}>
                  <b>{label(m.metric)}</b>: {m.target} <span className="text-faint">(baseline: {fmtBaseline(m.baseline)})</span>
                  <div className="flex flex-wrap gap-1.5 mt-0.5">
                    {(m.tasks ?? []).map((t: string) => <Link key={t} to={`/eval-lab?task=${encodeURIComponent(t)}`} className="font-mono text-[11.5px]">{t}</Link>)}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </KV>

        <div className="text-faint text-[11px] uppercase tracking-wide pt-1">Evidence</div>
        <Evidence ev={ev} />
        <Section title="Components (repository paths)" count={(p.components ?? []).length} defaultOpen>
          {(p.components ?? []).map((c: any) => (
            <div key={c.component}><div className="font-medium">{c.component}</div>
              <div className="flex flex-wrap gap-1 mt-0.5">{(c.paths ?? []).map((x: string) => <Path key={x} p={x} />)}</div></div>
          ))}
        </Section>
        <Section title="Score basis">
          <div>{p.score_basis?.formula}</div>
          <div className="num text-dim">{Object.entries(p.score_basis?.inputs ?? {}).map(([k, v]) => `${label(k)} ${v}`).join(" · ")}</div>
          <div className="text-faint">{p.score_basis?.note}</div>
        </Section>

        <StatusControls p={p} />
        <History p={p} />

        <div className="flex flex-wrap gap-2 items-center pt-1">
          <Button size="sm" onClick={() => setShowIssue((s) => !s)}><FileText size={12} />{showIssue ? "Hide" : "Show"} draft issue</Button>
          <CopyButton label="Copy draft issue" text={() => api<string>(`/api/engineering/proposals/${encodeURIComponent(p.id)}/issue`)} />
          <span className="text-faint text-[11.5px]">Draft text only. Nothing is filed in the DODDY repository.</span>
        </div>
        {showIssue && (
          <Q q={issue}>{(t) => <pre className="text-[11.5px] font-mono bg-panel2 border border-line rounded-lg p-3 whitespace-pre-wrap max-h-96 overflow-auto scroll-thin">{t}</pre>}</Q>
        )}
      </div>
    </Card>
  );
}

function Evidence({ ev }: { ev: any }) {
  const comp = ev.competitors;
  const uc = ev.user_complaints;
  return (
    <div className="space-y-2">
      {comp && (
        <Section title={`Competitors (${comp.with_capability_count ?? 0}/${comp.profiled ?? 0} profiled document or verify this domain)`}>
          <div className="text-faint">{comp.source}</div>
          {(comp.with_capability ?? []).length > 0 && <div><b>With capability:</b> {(comp.with_capability ?? []).map((c: any, i: number) => <span key={c.id}>{i ? ", " : ""}{c.url ? <a href={safeHref(c.url)} target="_blank" rel="noopener noreferrer">{c.name}</a> : c.name}</span>)}</div>}
          {(comp.limited ?? []).length > 0 && <div><b>Limited:</b> {(comp.limited ?? []).map((c: any) => c.name).join(", ")}</div>}
        </Section>
      )}
      {uc && (
        <Section title={`User complaints (${uc.negative ?? 0} negative of ${uc.reports_in_theme ?? uc.reports ?? "?"} in theme)`}>
          <div className="text-faint">{uc.note}</div>
          {(uc.examples ?? []).map((x: any) => (
            <div key={x.feedback_id} className="flex flex-wrap gap-1.5 items-baseline"><Badge>{x.product_id}</Badge><span>{x.summary}</span><SourceLink url={x.url} /></div>
          ))}
        </Section>
      )}
      {ev.failure_modes?.length > 0 && (
        <Section title="Failure modes" count={ev.failure_modes.length}>
          {ev.failure_modes.map((f: any) => (
            <div key={f.id}>
              <b>{f.name}</b> <span className="text-faint num">· {f.user_reports} user reports · product-report weight {f.product_report_weight}</span>
              <div className="flex flex-wrap gap-2 pl-2">{(f.examples ?? []).map((x: any) => <SourceLink key={x.feedback_id} url={x.url} label={`${x.product_id}: ${x.feedback_id}`} />)}</div>
            </div>
          ))}
          <Link to="/eval-lab?tab=failures" className="inline-flex items-center gap-1 text-[12px]"><Link2 size={11} />Failure mode → task links</Link>
        </Section>
      )}
      {ev.research?.length > 0 && (
        <Section title="Papers and repositories (knowledge-base search hits)" count={ev.research.length}>
          {ev.research.map((r: any) => (
            <div key={r.id} className="flex flex-wrap gap-1.5 items-baseline"><Badge>{r.kind ?? r.category ?? r.type}</Badge><span>{r.title}</span><SourceLink url={r.url} /></div>
          ))}
          <div className="text-faint">Retrieved by hybrid search on the proposal topic; relevance is not a quality judgement.</div>
        </Section>
      )}
      {ev.repo?.length > 0 && (
        <Section title="DODDY repository evidence" count={ev.repo.length}>
          {ev.repo.map((r: any, i: number) => <RepoItem key={i} r={r} />)}
        </Section>
      )}
      {ev.inventory && (
        <Section title="Inventory record" defaultOpen>
          <div>{ev.inventory.description} <span className="text-faint">({ev.inventory.id}{ev.inventory.severity ? `, ${ev.inventory.severity}` : ""})</span></div>
        </Section>
      )}
      {ev.related_inventory_risks?.length > 0 && (
        <Section title="Related inventory risks" count={ev.related_inventory_risks.length}>
          {ev.related_inventory_risks.map((r: any) => <div key={r.id}>{r.title} <span className="text-faint">({label(r.kind)}, {r.severity})</span></div>)}
        </Section>
      )}
      {Object.keys(ev).filter((k) => !["competitors", "user_complaints", "failure_modes", "research", "repo", "related_inventory_risks", "inventory"].includes(k)).map((k) => (
        <Section key={k} title={label(k)}>
          <pre className="text-[11.5px] font-mono whitespace-pre-wrap break-words">{JSON.stringify(ev[k], null, 2)}</pre>
        </Section>
      ))}
    </div>
  );
}

function StatusControls({ p }: { p: any }) {
  const [note, setNote] = useState("");
  const [confirm, setConfirm] = useState(false);
  const inv = ["/api/engineering/proposals"];
  const status = useApiMutation<{ status: string }>("POST", () => `/api/engineering/proposals/${encodeURIComponent(p.id)}/status`, inv);
  const addNote = useApiMutation("POST", () => `/api/engineering/proposals/${encodeURIComponent(p.id)}/notes`, inv);
  const go = (to: string) => status.mutate({ status: to, note: note || null, human_confirmed: confirm } as any, { onSuccess: () => { setNote(""); setConfirm(false); } });
  return (
    <div className="border border-line rounded-lg p-3 space-y-2">
      <div className="text-[12px] font-medium">Status workflow</div>
      <Textarea rows={2} placeholder="Decision note (why) — stored in the decision log" value={note} onChange={(e) => setNote(e.target.value)} aria-label="Decision note" />
      {p.guarded && (
        <label className="flex items-start gap-2 text-[12.5px]">
          <input type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} className="mt-0.5" />
          <span>I am a human reviewer and confirm this change. This proposal touches permissions, security or evaluation criteria, so the API refuses (409) to accept it without this confirmation.</span>
        </label>
      )}
      <div className="flex flex-wrap gap-2 items-center">
        {(p.allowed_transitions ?? []).map((t: string) => (
          <Button key={t} size="sm" variant={t === "rejected" ? "danger" : t === "accepted" || t === "done" ? "primary" : "default"} disabled={status.isPending} onClick={() => go(t)}>
            Move to {label(t)}
          </Button>
        ))}
        <Button size="sm" variant="ghost" disabled={!note.trim() || addNote.isPending} onClick={() => addNote.mutate({ note } as any, { onSuccess: () => setNote("") })}>Add note only</Button>
      </div>
      {status.error && <div role="alert" className="text-red-500 text-[12.5px]">{status.error.status === 409 ? "Needs human confirmation: " : ""}{status.error.message}</div>}
      {p.decision_id && <Note>Linked decision #{p.decision_id} in the decision log.</Note>}
    </div>
  );
}

function History({ p }: { p: any }) {
  return (
    <Section title="Decision log and history" count={p.events?.length ?? 0}>
      <ol className="space-y-1.5">
        {(p.events ?? []).slice().reverse().map((e: any) => (
          <li key={e.id} className="border-l-2 border-line pl-2">
            <div className="text-[11.5px] text-faint num">{fmtDate(e.at)} {String(e.at).slice(11, 16)} · {e.actor}</div>
            <div><b>{label(e.action)}</b>{e.from_status !== e.to_status && e.to_status ? <> {e.from_status ? label(e.from_status) : "—"} → {label(e.to_status)}</> : null}
              {e.decision_id ? <span className="text-faint"> · decision #{e.decision_id}</span> : null}</div>
            {e.note && <div className="text-dim">{e.note}</div>}
          </li>
        ))}
      </ol>
    </Section>
  );
}

/** One repository evidence item; the generator emits capability, path, maturity-dimension and inventory-gap shapes. */
function RepoItem({ r }: { r: any }) {
  if (r.capability) return (
    <div>
      <b>{r.capability}</b> <span className="text-faint">— {r.label}{r.feature_flags?.length ? ` · flags: ${r.feature_flags.join(", ")}` : ""}</span>
      <div className="flex flex-wrap gap-1 mt-0.5">{(r.paths ?? []).map((x: string) => <Path key={x} p={x} />)}</div>
    </div>
  );
  if (r.maturity_dimension) return (
    <div>
      <b>Maturity · {label(r.maturity_dimension)}</b> <span className="num">{r.score}</span> <span className="text-faint">(snapshot #{r.snapshot_id})</span>
      <div className="font-mono text-[11px] text-dim">{r.formula}</div>
      {r.assumptions?.length > 0 && <div className="text-faint">Assumptions: {r.assumptions.join("; ")}</div>}
    </div>
  );
  if (r.inventory_gap) return <div><b>Inventory gap</b> {r.title} <span className="text-faint">({r.inventory_gap})</span></div>;
  if (!r.path && r.major_version_conflicts) return (
    <div className="text-amber-500">Major-version conflicts: {(r.major_version_conflicts ?? []).map((c: any) => `${c.name} ${(c.majors ?? []).join("/")} (${(c.manifests ?? []).join(", ")})`).join("; ") || "none"}</div>
  );
  if (r.path) return (
    <div className="flex flex-wrap gap-1.5 items-baseline">
      <Path p={String(r.path)} />
      <span className="text-faint">{r.exists === false ? "missing at this commit" : "exists"}{r.loc ? ` · ${Number(r.loc).toLocaleString()} LOC` : ""}{r.in_largest_files ? " · among the largest files" : ""}</span>
      {r.major_version_conflicts?.length > 0 && <span className="text-amber-500">major-version conflicts: {r.major_version_conflicts.map((c: any) => `${c.name} ${(c.majors ?? []).join("/")}`).join(", ")}</span>}
    </div>
  );
  return <pre className="text-[11.5px] font-mono whitespace-pre-wrap">{JSON.stringify(r, null, 2)}</pre>;
}

/** Baselines are text, or the measured repository indicators the next scan is compared against. */
function fmtBaseline(b: any): string {
  if (b === null || b === undefined) return "—";
  if (typeof b !== "object") return String(b);
  const items = Array.isArray(b) ? b : [b];
  return items.map((x: any) => x?.path ? `${x.path}${x.loc ? ` ${x.loc} LOC` : ""}${x.exists === false ? " (missing)" : ""}`
    : x?.major_version_conflicts ? `${(x.major_version_conflicts ?? []).length} major-version conflicts` : JSON.stringify(x)).join("; ");
}
