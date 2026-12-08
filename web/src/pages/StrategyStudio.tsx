import { Compass, Edit3, HelpCircle, Map, Plus, Scale } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { Badge, Button, Card, Empty, Input, Note, PageHeader, Q, Select, StatusPill, Tabs, Textarea } from "../components/ui";
import { ExportButton } from "../components/Actions";
import { qs, useApi, useApiMutation } from "../lib/api";
import { DOMAIN_LABEL, fmtDate, pct, STATUS_META } from "../lib/format";
import { isUrl, Modal, MutationError, SectionTitle, SeverityBadge, TableWrap } from "./b/common";
import { safeHref } from "../lib/format";

type TabId = "questions" | "journal" | "positioning" | "roadmap";
const DSTATUS = ["proposed", "accepted", "rejected", "superseded", "reviewed"] as const;
const DSTATUS_COLOR: Record<string, string> = { proposed: "#0284c7", accepted: "#16a34a", rejected: "#dc2626", superseded: "#78716c", reviewed: "#7c3aed" };

type Draft = {
  title: string; context: string; decision: string; alternatives: string; evidence: string; counter_evidence: string;
  risks: string; expected_value: string; confidence: string; success_criteria: string; status: string; review_at: string; outcome: string;
};
const EMPTY: Draft = { title: "", context: "", decision: "", alternatives: "", evidence: "", counter_evidence: "", risks: "", expected_value: "", confidence: "0.5", success_criteria: "", status: "proposed", review_at: "", outcome: "" };

export default function StrategyStudio() {
  const [tab, setTab] = useState<TabId>("questions");
  const [editing, setEditing] = useState<{ id: number | null; draft: Draft } | null>(null);
  return (
    <div>
      <PageHeader icon={<Compass size={18} />} title="Strategy Studio"
        subtitle="Strategic questions answered from the evidence base, a decision journal, positioning against chosen competitors and a 30/60/90 roadmap derived from recommendations."
        actions={<Button variant="primary" onClick={() => { setTab("journal"); setEditing({ id: null, draft: { ...EMPTY } }); }}><Plus size={13} />New decision</Button>} />
      <Tabs value={tab} onChange={setTab} tabs={[
        { id: "questions", label: "Strategic questions" },
        { id: "journal", label: "Decision journal" },
        { id: "positioning", label: "Positioning" },
        { id: "roadmap", label: "30/60/90 roadmap" },
      ]} />
      {tab === "questions" && <Questions onLog={(draft) => { setTab("journal"); setEditing({ id: null, draft }); }} />}
      {tab === "journal" && <Journal onEdit={(id, draft) => setEditing({ id, draft })} />}
      {tab === "positioning" && <Positioning />}
      {tab === "roadmap" && <Roadmap onLog={(draft) => { setTab("journal"); setEditing({ id: null, draft }); }} />}
      <Modal open={!!editing} onClose={() => setEditing(null)} title={editing?.id ? `Edit decision #${editing.id}` : "New decision"}>
        {editing && <DecisionForm id={editing.id} initial={editing.draft} onDone={() => setEditing(null)} />}
      </Modal>
    </div>
  );
}

/* ----------------------------------------------------------------------------------------- questions */

function QCard({ n, q, to, toLabel, children, loading, error }: { n: number; q: string; to: string; toLabel: string; children: ReactNode; loading?: boolean; error?: unknown }) {
  return (
    <Card title={<span className="flex items-start gap-2"><span className="num text-faint">{String(n).padStart(2, "0")}</span>{q}</span>}
      actions={<Link to={to} className="text-[12px] whitespace-nowrap">{toLabel} →</Link>}>
      {loading ? <div className="skeleton h-16" /> : error ? <div className="text-red-500 text-[12px]">Could not load: {String((error as any)?.message ?? error)}</div> : children}
    </Card>
  );
}

function Questions({ onLog }: { onLog: (d: Draft) => void }) {
  const recs = useApi<any[]>("/api/doddy/recommendations");
  const doddy = useApi<any>("/api/doddy");
  const fail = useApi<any>("/api/failures");
  const evo = useApi<any>("/api/evolution");
  const opp = useApi<any>("/api/opportunities");
  const cons = useApi<any>("/api/consumer");
  const prods = useApi<any[]>("/api/products");
  const met = useApi<any>("/api/research/metrics");
  const dec = useApi<any[]>("/api/decisions");

  const inv = doddy.data?.inventory;
  const doddyDomainBest = useMemo(() => {
    const m: Record<string, string> = {};
    for (const c of inv?.capabilities ?? []) if (!m[c.domain] || (STATUS_META[c.status]?.rank ?? 9) < (STATUS_META[m[c.domain]]?.rank ?? 9)) m[c.domain] = c.status;
    return m;
  }, [inv]);
  const today = new Date().toISOString().slice(0, 10);

  return (
    <div className="space-y-3">
      <Note>Each answer is computed directly from current data — no model synthesis. Follow the link on each card to the workspace holding the underlying evidence. Small samples (e.g. selected user reports) are not representative.</Note>
      <div className="grid lg:grid-cols-2 xl:grid-cols-3 gap-3">
        <QCard n={1} q="What should DODDY build next?" to="/doddy" toLabel="DODDY Engineering" loading={recs.isLoading} error={recs.error}>
          <ol className="space-y-1.5 text-[12.5px]">
            {(recs.data ?? []).slice(0, 4).map((r) => (
              <li key={r.id} className="flex gap-2"><span className="num text-faint">{r.score.toFixed(2)}</span><span><b>{r.title}</b> <span className="text-dim">— {r.evidence?.competitors_with_capability?.length ?? 0}/{r.evidence?.competitors_profiled} competitors; {DOMAIN_LABEL[r.domain] ?? r.domain}</span></span></li>
            ))}
          </ol>
        </QCard>
        <QCard n={2} q="What should DODDY improve in what already exists?" to="/doddy" toLabel="Limitations & risks" loading={doddy.isLoading} error={doddy.error}>
          <ul className="space-y-1 text-[12.5px]">
            {[...(inv?.reliability_risks ?? []), ...(inv?.tech_debt ?? [])].filter((x: any) => ["critical", "high"].includes(x.severity)).slice(0, 5).map((x: any) => (
              <li key={x.id} className="flex gap-1.5 items-baseline"><SeverityBadge level={x.severity} /><span>{x.title}</span></li>
            ))}
          </ul>
        </QCard>
        <QCard n={3} q="Which user problems remain unsolved across the market?" to="/failures" toLabel="Failure Atlas" loading={fail.isLoading} error={fail.error}>
          <ul className="space-y-1 text-[12.5px]">
            {[...(fail.data?.modes ?? [])].sort((a: any, b: any) => b.reports - a.reports).slice(0, 5).map((m: any) => (
              <li key={m.id} className="flex justify-between gap-2"><Link to={`/failures#${m.id}`}>{m.name}</Link><span className="num text-faint">{m.reports} reports · {Object.keys(m.products ?? {}).length} products</span></li>
            ))}
          </ul>
        </QCard>
        <QCard n={4} q="Where are competitors developing fastest?" to="/evolution" toLabel="Product Evolution" loading={evo.isLoading} error={evo.error}>
          <ul className="space-y-1 text-[12.5px]">
            {(evo.data?.velocity ?? []).slice(0, 5).map((v: any) => (
              <li key={v.product_id} className="flex justify-between gap-2">
                <Link to={`/competitors/${String(v.product_id).replace(/^product:/, "")}`}>{v.product}</Link>
                <span className="num text-faint">{v.events_30d} events/30d · {Object.keys(v.by_kind ?? {}).join(", ")}</span>
              </li>
            ))}
          </ul>
          <div className="text-faint text-[11px] mt-1">Dated public events (release notes, storefront updates); frequent small releases inflate counts.</div>
        </QCard>
        <QCard n={5} q="Which capabilities are table stakes vs. still differentiating?" to="/evolution" toLabel="Convergence" loading={evo.isLoading} error={evo.error}>
          <ul className="space-y-1 text-[12.5px]">
            {[...(evo.data?.convergence ?? [])].sort((a: any, b: any) => b.share - a.share).slice(0, 6).map((c: any) => (
              <li key={c.domain} className="flex justify-between gap-2 items-center">
                <span>{DOMAIN_LABEL[c.domain] ?? c.domain}</span>
                <span className="flex items-center gap-1.5"><span className="num text-faint">{pct(c.share)} of {c.profiled}</span><Badge color={c.signal === "differentiating" ? "#16a34a" : "#d97706"}>{c.signal}</Badge></span>
              </li>
            ))}
          </ul>
        </QCard>
        <QCard n={6} q="Where can DODDY credibly differentiate?" to="/capabilities" toLabel="Capability Matrix" loading={evo.isLoading || doddy.isLoading} error={evo.error || doddy.error}>
          {(() => {
            const highGap = new Set((inv?.missing_capabilities ?? []).filter((m: any) => m.priority === "high").map((m: any) => m.domain));
            const nImpl = (dm: string) => (inv?.capabilities ?? []).filter((c: any) => c.domain === dm && c.status === "implemented").length;
            const xs = (evo.data?.convergence ?? []).filter((c: any) => c.signal === "differentiating" && doddyDomainBest[c.domain] === "implemented" && !highGap.has(c.domain)).sort((a: any, b: any) => a.share - b.share);
            return xs.length ? (
              <ul className="space-y-1 text-[12.5px]">
                {xs.slice(0, 6).map((c: any) => (
                  <li key={c.domain} className="flex justify-between gap-2"><span>{DOMAIN_LABEL[c.domain] ?? c.domain}</span><span className="text-faint">DODDY {nImpl(c.domain)} implemented · {pct(c.share)} of competitors document/verify</span></li>
                ))}
              </ul>
            ) : <div className="text-dim text-[12.5px]">No domain where DODDY is implemented and competitor coverage is still low.</div>;
          })()}
          <div className="text-faint text-[11px] mt-1">Domains with a “differentiating” convergence signal, at least one implemented DODDY capability and no high-priority DODDY gap.</div>
        </QCard>
        <QCard n={7} q="What do users report most often (and most negatively)?" to="/consumers" toLabel="Consumer Intelligence" loading={cons.isLoading} error={cons.error}>
          <ul className="space-y-1 text-[12.5px]">
            {[...(cons.data?.clusters ?? [])].sort((a: any, b: any) => b.negative - a.negative || b.total - a.total).slice(0, 5).map((c: any) => (
              <li key={c.theme} className="flex justify-between gap-2"><span>{c.label}</span><span className="num text-faint">{c.negative} neg · {c.mixed} mixed · {c.total} total</span></li>
            ))}
          </ul>
          <div className="text-faint text-[11px] mt-1">{cons.data?.reports ?? 0} selected public reports — anecdotal, not representative.</div>
        </QCard>
        <QCard n={8} q="Which competitors already cover DODDY's high-priority gaps?" to="/competitors" toLabel="Competitors" loading={prods.isLoading || doddy.isLoading} error={prods.error || doddy.error}>
          {(() => {
            const gapDomains = [...new Set((inv?.missing_capabilities ?? []).filter((m: any) => m.priority === "high").map((m: any) => m.domain))] as string[];
            const ranked = (prods.data ?? []).filter((p) => !p.is_self).map((p) => ({
              p, hits: gapDomains.filter((d) => ["verified", "documented"].includes(p.domains?.[d])),
            })).filter((x) => x.hits.length).sort((a, b) => b.hits.length - a.hits.length || b.p.fact_count - a.p.fact_count).slice(0, 5);
            return (
              <>
                <div className="text-faint text-[11px] mb-1">Gap domains: {gapDomains.map((d) => DOMAIN_LABEL[d] ?? d).join(", ") || "—"}</div>
                <ul className="space-y-1 text-[12.5px]">
                  {ranked.map(({ p, hits }) => (
                    <li key={p.id} className="flex justify-between gap-2"><Link to={`/competitors/${p.slug}`}>{p.name}</Link><span className="text-faint">{hits.length}/{gapDomains.length} documented or verified</span></li>
                  ))}
                  {!ranked.length && <li className="text-dim">No competitor documents these domains.</li>}
                </ul>
              </>
            );
          })()}
        </QCard>
        <QCard n={9} q="Which assumptions lack evidence?" to="/opportunities" toLabel="Opportunity Radar" loading={opp.isLoading} error={opp.error}>
          {(() => {
            const counts: Record<string, number> = {};
            for (const it of opp.data?.items ?? []) for (const [k, v] of Object.entries<any>(it.factors ?? {})) if (v?.assumption) counts[k] = (counts[k] ?? 0) + 1;
            const total = opp.data?.items?.length ?? 0;
            return (
              <ul className="space-y-1 text-[12.5px]">
                {Object.entries(counts).sort((a, b) => b[1] - a[1]).map(([k, n]) => (
                  <li key={k} className="flex justify-between gap-2"><span>{k.replace(/_/g, " ")}</span><span className="num text-faint">analyst prior in {n}/{total} opportunities</span></li>
                ))}
                {!Object.keys(counts).length && <li className="text-dim">No factor is flagged as an assumption.</li>}
              </ul>
            );
          })()}
        </QCard>
        <QCard n={10} q="Which experiments would reduce uncertainty most?" to="/opportunities" toLabel="Opportunity Radar" loading={opp.isLoading} error={opp.error}>
          <ul className="space-y-1.5 text-[12.5px]">
            {(opp.data?.items ?? []).filter((i: any) => i.status === "hypothesis" && i.experiments?.length).slice(0, 4).map((i: any) => (
              <li key={i.id}><div className="font-medium">{i.title} <span className="num text-faint text-[11px]">{i.score?.toFixed(2)}</span></div>
                <div className="text-dim">{i.experiments[0]}{" "}
                  <button className="text-[11.5px] text-accent whitespace-nowrap" data-testid="track-experiment" onClick={() => onLog({
                    ...EMPTY, title: `Experiment: ${i.experiments[0]}`.slice(0, 300), confidence: "",
                    context: `Validation experiment for the opportunity "${i.title}". The opportunity stays a hypothesis until an experiment validates it.`,
                    evidence: `/opportunities (opportunity ${i.id}, score ${i.score?.toFixed(2) ?? "?"})`,
                  })}>Track as experiment</button></div></li>
            ))}
          </ul>
          <div className="text-faint text-[11px] mt-1">Top-scored opportunities still at “hypothesis” status, first proposed experiment each. Tracking one opens it in the decision journal: add success criteria and a review date, then record the outcome.</div>
        </QCard>
        <QCard n={11} q="What don't we know yet (research blind spots)?" to="/research-ops" toLabel="Research Ops" loading={met.isLoading} error={met.error}>
          <div className="flex flex-wrap gap-1">
            {(met.data?.current?.blind_spots ?? []).slice(0, 18).map((b: string) => <Badge key={b}>{b.replace(/_/g, " ")}</Badge>)}
          </div>
          <div className="text-faint text-[11px] mt-1">{met.data?.current?.blind_spots?.length ?? 0} areas never investigated by research jobs.</div>
        </QCard>
        <QCard n={12} q="Which decisions need review?" to="/strategy" toLabel="Decision journal" loading={dec.isLoading} error={dec.error}>
          {(() => {
            const due = (dec.data ?? []).filter((d) => (d.review_at && d.review_at <= today && d.status !== "reviewed") || d.status === "proposed");
            return due.length ? (
              <ul className="space-y-1 text-[12.5px]">
                {due.slice(0, 6).map((d) => <li key={d.id} className="flex justify-between gap-2"><span>{d.title}</span><span className="text-faint">{d.status}{d.review_at ? ` · review ${fmtDate(d.review_at)}` : ""}</span></li>)}
              </ul>
            ) : <div className="text-dim text-[12.5px]">{(dec.data ?? []).length ? "No decisions are due for review." : "The decision journal is empty — log decisions to track outcomes."}</div>;
          })()}
        </QCard>
      </div>
    </div>
  );
}

/* ----------------------------------------------------------------------------------------- journal */

function toDraft(d: any): Draft {
  return {
    title: d.title ?? "", context: d.context ?? "", decision: d.decision ?? "",
    alternatives: (d.alternatives ?? []).join("\n"), evidence: (d.evidence ?? []).join("\n"), counter_evidence: (d.counter_evidence ?? []).join("\n"),
    risks: d.risks ?? "", expected_value: d.expected_value ?? "", confidence: d.confidence === null || d.confidence === undefined ? "" : String(d.confidence),
    success_criteria: d.success_criteria ?? "", status: d.status ?? "proposed", review_at: d.review_at ?? "", outcome: d.outcome ?? "",
  };
}

function Journal({ onEdit }: { onEdit: (id: number | null, d: Draft) => void }) {
  const q = useApi<any[]>("/api/decisions");
  const [status, setStatus] = useState("");
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2 items-center">
        <Select label="Status" value={status} onChange={setStatus} options={[{ value: "", label: "All" }, ...DSTATUS.map((s) => ({ value: s, label: s }))]} />
        <Button size="sm" onClick={() => onEdit(null, { ...EMPTY })}><Plus size={12} />New decision</Button>
        <span className="flex-1" />
        <span className="text-[12px] text-dim">Export</span><ExportButton dataset="decisions" />
      </div>
      <Q q={q} rows={5} isEmpty={(d) => !d.length}
        empty={<Card><Empty title="No decisions logged yet">Record product decisions with their evidence, counter-evidence and success criteria, then review outcomes later.</Empty></Card>}>
        {(d) => {
          const list = d.filter((x) => !status || x.status === status);
          return (
            <div className="space-y-3">
              {list.map((x) => (
                <Card key={x.id} title={<span className="flex flex-wrap items-center gap-2">{x.title}<Badge color={DSTATUS_COLOR[x.status]}>{x.status}</Badge></span>}
                  subtitle={`#${x.id} · updated ${fmtDate(x.updated_at)}${x.review_at ? ` · review ${fmtDate(x.review_at)}` : ""}${x.confidence !== null && x.confidence !== undefined ? ` · confidence ${pct(x.confidence)}` : ""}`}
                  actions={<Button size="sm" onClick={() => onEdit(x.id, toDraft(x))}><Edit3 size={12} />Edit</Button>}>
                  <div className="grid md:grid-cols-2 gap-x-6 gap-y-3 text-[12.5px]">
                    {x.context && <Field k="Context">{x.context}</Field>}
                    {x.decision && <Field k="Decision">{x.decision}</Field>}
                    {x.alternatives?.length > 0 && <Field k="Alternatives"><ul className="list-disc pl-4">{x.alternatives.map((a: string) => <li key={a}>{a}</li>)}</ul></Field>}
                    {x.evidence?.length > 0 && <Field k="Evidence"><LinkList items={x.evidence} /></Field>}
                    {x.counter_evidence?.length > 0 && <Field k="Counter-evidence"><LinkList items={x.counter_evidence} /></Field>}
                    {x.risks && <Field k="Risks">{x.risks}</Field>}
                    {x.expected_value && <Field k="Expected value">{x.expected_value}</Field>}
                    {x.success_criteria && <Field k="Success criteria">{x.success_criteria}</Field>}
                    {x.outcome && <Field k="Outcome">{x.outcome}</Field>}
                  </div>
                </Card>
              ))}
              {list.length === 0 && <Card><Empty title="No decisions with this status" /></Card>}
            </div>
          );
        }}
      </Q>
    </div>
  );
}

function Field({ k, children }: { k: string; children: ReactNode }) {
  return <div><SectionTitle>{k}</SectionTitle><div className="whitespace-pre-wrap">{children}</div></div>;
}

function LinkList({ items }: { items: string[] }) {
  return (
    <ul className="list-disc pl-4 space-y-0.5">
      {items.map((e) => <li key={e} className="break-words">{isUrl(e) ? <a href={e} target="_blank" rel="noopener noreferrer">{e}</a> : e.startsWith("/") ? <Link to={e}>{e}</Link> : e}</li>)}
    </ul>
  );
}

function L({ label, children, wide }: { label: string; children: ReactNode; wide?: boolean }) {
  return <label className={`block text-[12px] text-dim ${wide ? "md:col-span-2" : ""}`}><span className="block mb-1">{label}</span>{children}</label>;
}

function DecisionForm({ id, initial, onDone }: { id: number | null; initial: Draft; onDone: () => void }) {
  const [f, setF] = useState<Draft>(initial);
  const [localErr, setLocalErr] = useState<string | null>(null);
  const create = useApiMutation("POST", () => "/api/decisions", ["/api/decisions"]);
  const update = useApiMutation("PUT", (b: any) => `/api/decisions/${b.id}`, ["/api/decisions"]);
  const m = id ? update : create;
  const set = (k: keyof Draft) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const lines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    setLocalErr(null);
    if (f.title.trim().length < 3) return setLocalErr("Title must be at least 3 characters.");
    const conf = f.confidence.trim() === "" ? null : Number(f.confidence);
    if (conf !== null && (isNaN(conf) || conf < 0 || conf > 1)) return setLocalErr("Confidence must be a number between 0 and 1.");
    const body = {
      title: f.title.trim(), context: f.context || null, decision: f.decision || null,
      alternatives: lines(f.alternatives), evidence: lines(f.evidence), counter_evidence: lines(f.counter_evidence),
      risks: f.risks || null, expected_value: f.expected_value || null, confidence: conf, success_criteria: f.success_criteria || null,
      status: f.status, review_at: f.review_at || null, outcome: f.outcome || null,
    };
    if (id) update.mutate({ id, body }, { onSuccess: onDone });
    else create.mutate(body, { onSuccess: onDone });
  };

  return (
    <form onSubmit={submit} className="space-y-3">
      <div className="grid md:grid-cols-2 gap-3">
        <L label="Title *" wide><Input value={f.title} onChange={set("title")} required minLength={3} maxLength={300} className="w-full" /></L>
        <L label="Context" wide><Textarea rows={2} value={f.context} onChange={set("context")} /></L>
        <L label="Decision" wide><Textarea rows={2} value={f.decision} onChange={set("decision")} /></L>
        <L label="Alternatives (one per line)"><Textarea rows={3} value={f.alternatives} onChange={set("alternatives")} /></L>
        <L label="Evidence (one per line; URLs or app paths like /doddy)"><Textarea rows={3} value={f.evidence} onChange={set("evidence")} /></L>
        <L label="Counter-evidence (one per line)"><Textarea rows={3} value={f.counter_evidence} onChange={set("counter_evidence")} /></L>
        <L label="Risks"><Textarea rows={3} value={f.risks} onChange={set("risks")} /></L>
        <L label="Expected value"><Textarea rows={2} value={f.expected_value} onChange={set("expected_value")} /></L>
        <L label="Success criteria"><Textarea rows={2} value={f.success_criteria} onChange={set("success_criteria")} /></L>
        <L label={`Confidence (0–1): ${f.confidence === "" ? "unset" : pct(Number(f.confidence))}`}>
          <div className="flex items-center gap-2">
            <input type="range" min={0} max={1} step={0.05} value={f.confidence === "" ? 0.5 : Number(f.confidence)} onChange={set("confidence")} aria-label="Confidence" className="flex-1 accent-[var(--accent)]" />
            <Input type="number" min={0} max={1} step={0.05} value={f.confidence} onChange={set("confidence")} className="w-20" aria-label="Confidence value" />
          </div>
        </L>
        <L label="Status">
          <select value={f.status} onChange={set("status")} className="w-full bg-panel border border-line rounded-lg px-2 py-1.5 text-[13px] text-ink">
            {DSTATUS.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </L>
        <L label="Review date"><Input type="date" value={f.review_at} onChange={set("review_at")} className="w-full" /></L>
        <L label="Outcome" wide><Textarea rows={2} value={f.outcome} onChange={set("outcome")} placeholder="Fill in when reviewing: what actually happened vs. success criteria" /></L>
      </div>
      {localErr && <div role="alert" className="text-[12px] text-red-500">{localErr}</div>}
      <MutationError error={m.error} />
      <div className="flex justify-end gap-2">
        <Button onClick={onDone}>Cancel</Button>
        <Button type="submit" variant="primary" disabled={m.isPending}>{m.isPending ? "Saving…" : id ? "Save changes" : "Create decision"}</Button>
      </div>
    </form>
  );
}

/* ----------------------------------------------------------------------------------------- positioning */

function Positioning() {
  const prods = useApi<any[]>("/api/products");
  const doddy = useApi<any>("/api/doddy");
  const [ids, setIds] = useState<string[]>(["muse", "dots"]);
  const [add, setAdd] = useState("");
  const cmp = useApi<any[]>(`/api/compare?${qs({ ids: ["doddy", ...ids].join(",") })}`, { placeholderData: (p: any) => p } as any);
  const doddyDomain = useMemo(() => {
    const m: Record<string, { status: string; n: number }> = {};
    for (const c of doddy.data?.inventory?.capabilities ?? []) {
      const cur = m[c.domain];
      if (!cur || (STATUS_META[c.status]?.rank ?? 9) < (STATUS_META[cur.status]?.rank ?? 9)) m[c.domain] = { status: c.status, n: (cur?.n ?? 0) + 1 };
      else cur.n++;
    }
    return m;
  }, [doddy.data]);
  const gapCount = useMemo(() => {
    const m: Record<string, number> = {};
    for (const g of doddy.data?.inventory?.missing_capabilities ?? []) m[g.domain] = (m[g.domain] ?? 0) + 1;
    return m;
  }, [doddy.data]);
  const options = (prods.data ?? []).filter((p) => !p.is_self && !ids.includes(p.slug)).sort((a, b) => a.name.localeCompare(b.name));
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2 items-center">
        <span className="text-[12.5px] text-dim">Compare DODDY with:</span>
        {ids.map((i) => (
          <span key={i} className="inline-flex items-center gap-1 border border-line rounded-lg px-2 py-0.5 text-[12px]">
            {(prods.data ?? []).find((p) => p.slug === i)?.name ?? i}
            <button aria-label={`Remove ${i}`} className="text-faint hover:text-red-500" onClick={() => setIds(ids.filter((x) => x !== i))}>×</button>
          </span>
        ))}
        {ids.length < 5 && (
          <Select value={add} onChange={(v) => { if (v) setIds([...ids, v]); setAdd(""); }} label=""
            options={[{ value: "", label: "+ add competitor" }, ...options.map((p) => ({ value: p.slug, label: p.name }))]} />
        )}
      </div>
      <Q q={cmp} rows={8}>
        {(rows) => {
          const comps = rows.filter((r) => r.id !== "doddy");
          const domains = [...new Set([...Object.keys(doddyDomain), ...comps.flatMap((c) => Object.keys(c.attrs?.domains ?? {}))])].sort();
          const benches = [...new Set(comps.flatMap((c) => Object.keys(c.attrs?.scores ?? {})))];
          return (
            <Card pad={false} title={<span className="flex items-center gap-1.5"><Scale size={13} />Positioning comparison</span>}
              subtitle="DODDY column: strongest status in the repo inventory (code evidence). Competitor columns: strongest current PAEval record per domain. Click through for evidence.">
              <TableWrap maxH="max-h-none">
                <table className="data">
                  <thead>
                    <tr><th>Dimension</th><th>DODDY</th>{comps.map((c) => <th key={c.id}><Link to={`/competitors/${c.id}`}>{c.name}</Link></th>)}</tr>
                  </thead>
                  <tbody>
                    <tr><td className="text-dim">Type</td><td className="text-[12px]">{rows.find((r) => r.id === "doddy")?.attrs?.product_type ?? "—"}</td>{comps.map((c) => <td key={c.id} className="text-[12px]">{c.attrs?.product_type ?? "—"}</td>)}</tr>
                    <tr><td className="text-dim">Region</td><td>{rows.find((r) => r.id === "doddy")?.attrs?.region ?? "—"}</td>{comps.map((c) => <td key={c.id}>{c.attrs?.region ?? "—"}</td>)}</tr>
                    <tr><td className="text-dim">Price</td><td className="text-faint text-[12px]">n/a</td>{comps.map((c) => <td key={c.id} className="text-[12px] max-w-[260px]">{c.attrs?.price ?? <span className="text-faint">not disclosed</span>}</td>)}</tr>
                    {domains.map((d) => (
                      <tr key={d}>
                        <td className="text-dim">{DOMAIN_LABEL[d] ?? d}</td>
                        <td>{doddyDomain[d] ? <span className="inline-flex items-center gap-1"><StatusPill status={doddyDomain[d].status} /><span className="num text-faint text-[11px]">{doddyDomain[d].n}</span>{gapCount[d] ? <Badge color="#dc2626" title="missing capabilities in this domain">{gapCount[d]} gap{gapCount[d] > 1 ? "s" : ""}</Badge> : null}</span> : <span className="text-faint text-[12px]">no record</span>}</td>
                        {comps.map((c) => {
                          const x = c.attrs?.domains?.[d];
                          return <td key={c.id}>{x ? <span className="inline-flex items-center gap-1"><StatusPill status={x.status} /><span className="num text-faint text-[11px]" title={Object.entries(x.counts ?? {}).map(([k, v]) => `${k}: ${v}`).join(", ")}>{Object.values<number>(x.counts ?? {}).reduce((a, b) => a + b, 0)}</span></span> : <span className="text-faint text-[12px]">unknown</span>}</td>;
                        })}
                      </tr>
                    ))}
                    {benches.map((b) => (
                      <tr key={b}>
                        <td className="text-dim">Benchmark · {b}</td><td className="text-faint text-[12px]">not evaluated</td>
                        {comps.map((c) => { const s = c.attrs?.scores?.[b]; return <td key={c.id} className="num text-[12px]">{s ? <a href={safeHref(s.url)} target="_blank" rel="noopener noreferrer">{s.display}</a> : "—"}{s?.coverage && <span className="text-faint"> ({s.coverage})</span>}</td>; })}
                      </tr>
                    ))}
                    <tr><td className="text-dim">User reports</td><td className="text-faint">0</td>{comps.map((c) => <td key={c.id} className="num">{c.feedback} <span className="text-faint text-[11px]">({c.feedback_negative} neg)</span></td>)}</tr>
                    <tr><td className="text-dim">Dated events</td><td className="text-faint">—</td>{comps.map((c) => <td key={c.id} className="num">{c.events}</td>)}</tr>
                  </tbody>
                </table>
              </TableWrap>
            </Card>
          );
        }}
      </Q>
      <Note>DODDY statuses come from a static code review (implemented/partial/experimental/planned) while competitor statuses come from public evidence (documented/limited/verified). The scales are not identical — compare direction, not precision.</Note>
    </div>
  );
}

/* ----------------------------------------------------------------------------------------- roadmap */

function Roadmap({ onLog }: { onLog: (d: Draft) => void }) {
  const q = useApi<any[]>("/api/doddy/recommendations");
  return (
    <div className="space-y-3">
      <Note>
        <Map size={12} className="inline mr-1 -mt-0.5" />Derived view, not a commitment: recommendations are placed by priority (high → 30 days, medium → 60 days, low → 90 days)
        and ordered by score within each horizon. Use “Log decision” to record an explicit choice in the journal.
      </Note>
      <Q q={q} rows={6} isEmpty={(d) => !d.length} empty={<Card><Empty title="No recommendations available" /></Card>}>
        {(d) => {
          const cols: [string, string, any[]][] = [
            ["Next 30 days", "high", d.filter((r) => r.priority === "high")],
            ["31–60 days", "medium", d.filter((r) => r.priority === "medium")],
            ["61–90 days", "low", d.filter((r) => r.priority !== "high" && r.priority !== "medium")],
          ];
          return (
            <div className="grid lg:grid-cols-3 gap-3">
              {cols.map(([title, p, rs]) => (
                <Card key={title} title={title} subtitle={`${rs.length} items · priority ${p}`}>
                  <ol className="space-y-2">
                    {rs.sort((a, b) => b.score - a.score).map((r) => (
                      <li key={r.id} className="border border-line rounded-lg p-2.5">
                        <div className="flex items-start justify-between gap-2">
                          <span className="font-medium text-[13px]">{r.title}</span>
                          <span className="num text-faint text-[11px]">{r.score.toFixed(2)}</span>
                        </div>
                        <div className="text-dim text-[12px] mt-0.5">{DOMAIN_LABEL[r.domain] ?? r.domain} · {r.acceptance_criteria?.length ?? 0} acceptance criteria · conf. {r.confidence}</div>
                        <div className="flex gap-2 mt-1.5">
                          <Link to="/doddy" className="text-[11.5px]">Details</Link>
                          <button className="text-[11.5px] text-accent" onClick={() => onLog({
                            ...EMPTY, title: `Build: ${r.title}`, context: r.problem ?? "", decision: "",
                            alternatives: (r.alternatives ?? []).join("\n"),
                            evidence: [`/doddy (recommendation ${r.id}, score ${r.score})`, `${r.evidence?.competitors_with_capability?.length ?? 0}/${r.evidence?.competitors_profiled ?? "?"} competitors document this domain`].join("\n"),
                            success_criteria: (r.acceptance_criteria ?? []).join("\n"),
                            confidence: r.confidence === "high" ? "0.75" : r.confidence === "low" ? "0.3" : "0.5",
                          })}>Log decision</button>
                        </div>
                      </li>
                    ))}
                    {rs.length === 0 && <li className="text-faint text-[12px]">Nothing in this horizon.</li>}
                  </ol>
                </Card>
              ))}
            </div>
          );
        }}
      </Q>
      <div className="text-faint text-[11.5px] flex items-center gap-1"><HelpCircle size={11} />Capacity, dependencies and effort are not modelled — adjust in the decision journal.</div>
    </div>
  );
}
