import { GitFork, Play, Power, Scale, Search } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Card, CategoryPill, Empty, Input, Note, Q, Select, SourceLink, Tag, Textarea, type Tone } from "../../components/ui";
import { Fig, PickBars, POLARITY_TOKEN } from "../../components/viz";
import { qs, useApi, useApiMutation } from "../../lib/api";
import { fmtAgo, fmtDate, pct } from "../../lib/format";
import { Drawer, fmtInterval, fmtNum, JobStatus, KV, MutationError, SectionTitle, TableWrap } from "../b/common";

/** How firm a claim is, by marker: confirmed or independently reported is solid blue, a vendor's own statement gray,
 *  single non-vendor source open (striped), contradicted red. The word is always written. */
export const VERIFICATION_META: Record<string, { label: string; tone: Tone; hint: string }> = {
  primary_confirmed: { label: "primary-confirmed", tone: "pos", hint: "Re-found on the vendor's own page" },
  primary: { label: "primary", tone: "mid", hint: "Stated on an official vendor domain (a vendor claim, not independent proof)" },
  corroborated: { label: "corroborated", tone: "pos", hint: "Independent domains report the same thing" },
  unverified: { label: "unverified", tone: "gap", hint: "Single non-vendor source" },
  contradicted: { label: "contradicted", tone: "neg", hint: "Conflicts with another claim about the same product" },
};

export function VerificationBadge({ v }: { v?: string | null }) {
  const m = VERIFICATION_META[v ?? "unverified"] ?? VERIFICATION_META.unverified;
  return <Tag tone={m.tone} title={m.hint}>{m.label}</Tag>;
}

const TYPES = ["", "capability", "launch", "pricing", "limitation", "complaint", "demand", "security_incident", "deprecation", "funding",
  "research_result", "partnership", "metric", "other"];

/* ------------------------------------------------------------------------------------------- claims explorer */

export function Claims() {
  const [f, setF] = useState({ type: "", verification: "", origin: "research", q: "" });
  const [page, setPage] = useState(0);
  const [open, setOpen] = useState<number | null>(null);
  const url = `/api/research/claims?${qs({ ...f, limit: 50, offset: page * 50 })}`;
  const q = useApi<any>(url);
  const set = (k: string, v: string) => { setF({ ...f, [k]: v }); setPage(0); };
  return (
    <div className="space-y-4">
      <Card pad={false}>
        <div className="flex flex-wrap gap-2 items-center p-3 border-b border-line">
          <div className="relative"><Search size={13} className="absolute left-2 top-2.5 text-faint" />
            <Input className="pl-7 w-60" placeholder="Search claim text…" aria-label="Search claims" value={f.q} onChange={(e) => set("q", e.target.value)} /></div>
          <Select label="Type" value={f.type} onChange={(v) => set("type", v)} options={TYPES.map((t) => ({ value: t, label: t ? t.replace(/_/g, " ") : "All types" }))} />
          <Select label="Verification" value={f.verification} onChange={(v) => set("verification", v)}
            options={[{ value: "", label: "Any" }, ...Object.entries(VERIFICATION_META).map(([k, m]) => ({ value: k, label: m.label }))]} />
          <Select label="Origin" value={f.origin} onChange={(v) => set("origin", v)}
            options={[{ value: "", label: "All" }, { value: "research", label: "Research & monitors" }, { value: "paeval", label: "PAEval records" }]} />
        </div>
        <Q q={q} rows={8}>
          {(d) => (
            <>
              <div className="flex flex-wrap gap-1.5 px-3 pt-3">
                {Object.entries(d.facets.verification).map(([k, n]: any) => (
                  <button key={k} onClick={() => set("verification", f.verification === k ? "" : k)} aria-pressed={f.verification === k}>
                    <Tag tone={VERIFICATION_META[k]?.tone}>{VERIFICATION_META[k]?.label ?? k} · {n}</Tag></button>))}
                <span className="w-2" />
                {Object.entries(d.facets.type).slice(0, 10).map(([k, n]: any) => (
                  <button key={k} onClick={() => set("type", f.type === k ? "" : k)} aria-pressed={f.type === k}><Badge>{k.replace(/_/g, " ")} · {n}</Badge></button>))}
              </div>
              {!d.items.length ? <Empty title="No claims match">Widen the filters. Research jobs and monitors add claims as they run.</Empty> : (
                <TableWrap>
                  <table className="data">
                    <thead><tr><th>Claim</th><th>Type</th><th>Evidence</th><th>Verification</th><th>Entity</th><th>Source</th><th>Date</th></tr></thead>
                    <tbody>
                      {d.items.map((c: any) => (
                        <tr key={c.id} className="cursor-pointer hover:bg-panel2" onClick={() => setOpen(c.id)}>
                          <td className="min-w-[340px] text-[12.5px]"><button className="text-left hover:underline" onClick={(e) => { e.stopPropagation(); setOpen(c.id); }}>{c.text}</button></td>
                          <td><Badge>{c.claim_type.replace(/_/g, " ")}</Badge></td>
                          <td><CategoryPill category={c.category} /></td>
                          <td><VerificationBadge v={c.verification} />{c.corroborations > 0 && <span className="num text-[11px] text-faint ml-1">×{c.corroborations}</span>}</td>
                          <td className="text-[12px]">{c.entity_id?.split(":")[1] ?? "—"}</td>
                          <td onClick={(e) => e.stopPropagation()}><SourceLink url={c.source_url} /></td>
                          <td className="num text-[12px] whitespace-nowrap">{fmtDate(c.published ?? c.created_at)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </TableWrap>
              )}
              <div className="flex items-center gap-2 p-3 text-[12px] text-faint">
                <span>{fmtNum(d.total)} claims · showing {page * 50 + 1}–{Math.min(d.total, page * 50 + 50)}</span>
                <Button size="sm" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</Button>
                <Button size="sm" disabled={(page + 1) * 50 >= d.total} onClick={() => setPage(page + 1)}>Next</Button>
              </div>
              <div className="px-3 pb-3"><Note>{d.note}</Note></div>
            </>
          )}
        </Q>
      </Card>
      <ClaimDrawer id={open} onClose={() => setOpen(null)} />
    </div>
  );
}

export function ClaimDrawer({ id, onClose }: { id: number | null; onClose: () => void }) {
  const q = useApi<any>(id ? `/api/research/claims/${id}` : null);
  return (
    <Drawer open={id !== null} onClose={onClose} title={`Claim #${id ?? ""}`}>
      <Q q={q} rows={6}>
        {(c) => (
          <div className="space-y-4 text-[13px]">
            {c.archived && <Note>Archived {fmtDate(c.archived_at)}: {c.archive_reason}. Kept so the findings that cited it can still be traced;
              it no longer counts as evidence.</Note>}
            <blockquote className="border-l-2 border-accent pl-3 leading-relaxed">{c.text}</blockquote>
            <div className="flex flex-wrap gap-1.5"><Badge>{c.claim_type}</Badge><CategoryPill category={c.category} /><VerificationBadge v={c.verification} />
              {c.domain && <Badge>{c.domain}</Badge>}{c.polarity !== 0 && <Tag mark={c.polarity > 0 ? POLARITY_TOKEN.positive : POLARITY_TOKEN.negative}>{c.polarity > 0 ? "positive" : "negative"}</Tag>}</div>
            <div>
              <KV k="Source"><SourceLink url={c.source_url} label={c.source_url} /></KV>
              <KV k="Entity">{c.entity_id ?? "—"} {c.entities?.length > 1 && <span className="text-faint">(also mentions {c.entities.filter((e: string) => e !== c.entity_id).join(", ")})</span>}</KV>
              <KV k="Published">{fmtDate(c.published)} · extracted {fmtAgo(c.created_at)} by <span className="num">{c.extracted_by}</span></KV>
              <KV k="Corroborations">{c.corroborations} independent domain{c.corroborations === 1 ? "" : "s"}</KV>
              {c.numbers?.length > 0 && <KV k="Numbers">{c.numbers.map((n: any) => <Badge key={n.text}>{n.text}</Badge>)}</KV>}
              {c.question_id && <KV k="Research question">#{c.question_id}</KV>}
              {c.monitor_id && <KV k="Monitor">{c.monitor_id}</KV>}
            </div>
            {c.document && <div><SectionTitle>Source document</SectionTitle><div className="text-[12.5px]">{c.document.title}</div>
              <div className="text-[11.5px] text-faint">{c.document.attrs?.evidence_kind} · role {c.document.attrs?.role ?? "monitor"}</div></div>}
            {c.contradictions?.length > 0 && <div><SectionTitle>Contradictions</SectionTitle>{c.contradictions.map((x: any) => <ContradictionCard key={x.id} x={x} />)}</div>}
            {c.same_entity_type?.length > 0 && (
              <div><SectionTitle>Other {c.claim_type} claims about this entity</SectionTitle>
                <ul className="space-y-1.5">{c.same_entity_type.map((o: any) => (
                  <li key={o.id} className="text-[12.5px]"><VerificationBadge v={o.verification} /> {o.text} <SourceLink url={o.source_url} /></li>))}</ul></div>
            )}
          </div>
        )}
      </Q>
    </Drawer>
  );
}

/* ------------------------------------------------------------------------------------------- contradictions */

function ContradictionCard({ x, onResolve }: { x: any; onResolve?: (x: any) => void }) {
  return (
    <div className="border border-line rounded-lg p-3 mb-2">
      <div className="flex flex-wrap items-center gap-1.5 mb-2">
        <Badge>{x.kind.replace(/_/g, " ")}</Badge>
        <Tag tone={x.status === "open" ? "gap" : x.status === "resolved" ? "pos" : "mid"} title="open = not yet reviewed by a person">{x.status}</Tag>
        <span className="num text-[11px] text-faint">similarity {Number(x.similarity).toFixed(2)}</span>
        <span className="text-[12px] text-dim">{x.explanation}</span>
      </div>
      <div className="grid md:grid-cols-2 gap-2">
        {[x.a, x.b].map((s: any) => (
          <div key={s.id} className="bg-panel2 rounded-md p-2 text-[12.5px]">
            <div className="flex flex-wrap gap-1 mb-1"><CategoryPill category={s.category} /><span className="text-[11px] text-faint">{fmtDate(s.published)}</span></div>
            <div>{s.text}</div><SourceLink url={s.url} />
          </div>
        ))}
      </div>
      {x.resolution && <div className="text-[12px] text-dim mt-2">Resolution: {x.resolution}</div>}
      {onResolve && x.status === "open" && <div className="mt-2"><Button size="sm" onClick={() => onResolve(x)}><Scale size={12} />Review</Button></div>}
    </div>
  );
}

export function Contradictions() {
  const [status, setStatus] = useState("open");
  const q = useApi<any>(`/api/research/contradictions?${qs({ status })}`);
  const upd = useApiMutation("PATCH", (b: any) => `/api/research/contradictions/${b.id}`, ["/api/research/contradictions", "/api/research/claims"]);
  const [sel, setSel] = useState<any>(null);
  const [note, setNote] = useState("");
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2 items-center">
        <Select label="Status" value={status} onChange={setStatus} options={[{ value: "open", label: "Open" }, { value: "resolved", label: "Resolved" }, { value: "dismissed", label: "Dismissed" }, { value: "", label: "All" }]} />
      </div>
      <Q q={q} rows={5}>
        {(d) => (
          <>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-x-8 gap-y-5" data-testid="contra-figs">
              {["open", "resolved", "dismissed"].map((s) => <Fig key={s} n={d.stats[s] ?? 0} label={s} />)}
              <Fig n={Object.keys(d.kinds).length} label="kinds" hint={Object.entries(d.kinds).map(([k, n]) => `${k} ${n}`).join(" · ") || "none"} />
            </div>
            {!d.items.length ? (
              <Empty title="No contradictions in this view">The detector compares claims about the same product only: prices with the same unit, opposite capability statements (similarity ≥ 0.55), and a vendor capability against a user complaint that names the product. Zero is a legitimate result.</Empty>
            ) : d.items.map((x: any) => <ContradictionCard key={x.id} x={x} onResolve={(c) => { setSel(c); setNote(c.resolution ?? ""); }} />)}
          </>
        )}
      </Q>
      <Drawer open={!!sel} onClose={() => setSel(null)} title="Review contradiction">
        {sel && (
          <div className="space-y-3">
            <ContradictionCard x={sel} />
            <Textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Which statement holds, and why (cite the primary source)…" aria-label="Resolution note" />
            <div className="flex gap-2">
              <Button variant="primary" disabled={upd.isPending || note.trim().length < 5} onClick={() => upd.mutate({ id: sel.id, body: { status: "resolved", resolution: note.trim() } }, { onSuccess: () => setSel(null) })}>Mark resolved</Button>
              <Button disabled={upd.isPending} onClick={() => upd.mutate({ id: sel.id, body: { status: "dismissed", resolution: note.trim() || "not a real conflict" } }, { onSuccess: () => setSel(null) })}>Dismiss (false positive)</Button>
            </div>
            <MutationError error={upd.error} />
          </div>
        )}
      </Drawer>
    </div>
  );
}

/* ------------------------------------------------------------------------------------------- monitors */

const MON_LABEL: Record<string, string> = {
  vendor_feed: "Vendor feeds", app_store: "App Store", hn_mentions: "HN mentions", github_repo: "GitHub repos", package: "Package downloads",
  science: "Science (arXiv + OpenAlex)", voice: "User voice",
};

export function Monitors() {
  const [kind, setKind] = useState("");
  const q = useApi<any>(`/api/monitors?${qs({ kind })}`, { refetchInterval: 20000 } as any);
  const toggle = useApiMutation("PATCH", (b: any) => `/api/monitors/${encodeURIComponent(b.id)}`, ["/api/monitors"]);
  const run = useApiMutation("POST", (b: any) => `/api/monitors/${encodeURIComponent(b.id)}/run`, ["/api/monitors", "/api/jobs"]);
  const series = useApi<any>("/api/metric-series");
  return (
    <div className="space-y-4">
      <Q q={q} rows={6}>
        {(d) => (
          <>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-2" data-testid="monitor-kinds">
              {d.summary.map((s: any) => (
                <button key={s.kind} onClick={() => setKind(kind === s.kind ? "" : s.kind)} aria-pressed={kind === s.kind}
                  className={"text-left rounded-lg px-3 py-2.5 hover:bg-panel2 " + (kind === s.kind ? "bg-accent-soft" : "")}>
                  <Fig n={<span className="whitespace-nowrap">{s.ran}<span className="text-faint"> / {s.total}</span></span>} label={MON_LABEL[s.kind] ?? s.kind}
                    hint={<>{fmtNum(s.new_items)} new of {fmtNum(s.items)} · {s.erroring ? <span className="text-neg">{s.erroring} erroring</span> : "no errors"}</>} />
                </button>
              ))}
            </div>
            <Card pad={false} title={`Monitors${kind ? ` · ${MON_LABEL[kind] ?? kind}` : ""}`} subtitle="Each monitor runs as its own job. The interval adapts to yield (share of new items), failures back off exponentially, and a monitor is disabled after 3 permanent failures. 'ran/total' counts monitors that have run at least once.">
              <TableWrap>
                <table className="data">
                  <thead><tr><th>Monitor</th><th>Kind</th><th>Status</th><th className="text-right">Runs</th><th className="text-right">New / items</th><th className="text-right">Yield</th><th>Interval</th><th>Next</th><th /></tr></thead>
                  <tbody>
                    {d.items.slice(0, 300).map((m: any) => (
                      <tr key={m.id} className={m.enabled ? "" : "opacity-60"}>
                        <td className="text-[12.5px]"><div>{m.config?.name ?? m.target}</div><div className="num text-[11px] text-faint">{m.id}</div></td>
                        <td><Badge>{MON_LABEL[m.kind] ?? m.kind}</Badge></td>
                        <td>{!m.enabled ? <Tag tone="mid">disabled</Tag> : m.last_status === "error" ? <Tag tone="neg" title={m.last_error}>error</Tag> : m.last_status ? <Tag tone="pos">ok</Tag> : <Tag tone="gap">pending</Tag>}
                          {m.last_error && <div className="text-[11px] text-neg max-w-[260px] truncate" title={m.last_error}>{m.last_error}</div>}</td>
                        <td className="num text-right">{m.runs}</td>
                        <td className="num text-right whitespace-nowrap">{m.new_items_total} / {m.items_total}</td>
                        <td className="num text-right">{Number(m.yield_ema).toFixed(2)}</td>
                        <td className="num text-[12px]">{fmtInterval(m.interval_s)}</td>
                        <td className="num text-[12px] whitespace-nowrap">{m.last_run ? `ran ${fmtAgo(m.last_run)}` : "never"}<div className="text-faint">{fmtDate(m.next_run)}</div></td>
                        <td className="whitespace-nowrap">
                          <Button size="sm" variant="ghost" title="Run now" disabled={run.isPending || !m.enabled} onClick={() => run.mutate({ id: m.id, body: {} })}><Play size={12} /></Button>
                          <Button size="sm" variant="ghost" title={m.enabled ? "Disable" : "Enable"} disabled={toggle.isPending} onClick={() => toggle.mutate({ id: m.id, body: { enabled: !m.enabled } })}><Power size={12} /></Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableWrap>
              <div className="p-3"><MutationError error={run.error ?? toggle.error} /></div>
            </Card>
          </>
        )}
      </Q>
      <Card title="Collected metric series" subtitle="Time series written by monitors (one point per day per metric).">
        <Q q={series} rows={3}>
          {(s) => !s.metrics.length ? <Empty title="No metric series yet" /> : (
            <div className="flex flex-wrap gap-2">{s.metrics.map((m: any) => <Badge key={m.metric}>{m.metric} · {m.entities} entities · {m.points} pts · latest {fmtDate(m.latest)}</Badge>)}</div>
          )}
        </Q>
      </Card>
    </div>
  );
}

/* ------------------------------------------------------------------------------------------- providers */

const KEY_STATE: Record<string, string> = {
  verified: "key works", no_key: "no key", payment_required: "no key (payment offered; never paid)", error: "check failed",
};

function ProviderCatalogue({ items }: { items: any[] }) {
  const check = useApiMutation("POST", () => "/api/research/providers/check", ["/api/research/providers"]);
  return (
    <Card pad={false} title="Providers and credentials" className="xl:col-span-2"
      subtitle="A provider without its credential stays off; research continues with the others."
      actions={<Button size="sm" onClick={() => check.mutate({})} disabled={check.isPending}>{check.isPending ? "Checking…" : "Check Exa key"}</Button>}>
      <TableWrap>
        <table className="data">
          <thead><tr><th>Provider</th><th>Status</th><th>Evidence kind</th><th>Needs</th><th>Last check</th></tr></thead>
          <tbody>{items.map((p) => (
            <tr key={p.name} data-testid={`provider-${p.name}`}>
              <td>{p.name}</td>
              <td>{p.available ? <Tag tone="pos">on{p.mode ? ` · ${p.mode === "proxy_secret" ? "network secret" : "env key"}` : ""}</Tag>
                : <Tag tone={p.state?.status === "error" ? "neg" : "mid"}>{p.state ? (KEY_STATE[p.state.status] ?? p.state.status) : "off"}</Tag>}</td>
              <td>{p.evidence_kind}</td>
              <td className="text-[12px] text-dim max-w-[420px]">{p.available ? "—" : (p.state?.detail ? `${p.state.detail} ${p.needs}` : p.needs || "—")}</td>
              <td className="text-[12px]">{p.state?.checked_at ? fmtAgo(p.state.checked_at) : "—"}</td>
            </tr>))}
          </tbody>
        </table>
      </TableWrap>
      <MutationError error={check.error} />
    </Card>
  );
}

export function Providers() {
  const q = useApi<any>("/api/research/providers");
  return (
    <Q q={q} rows={5}>
      {(d) => (
        <div className="grid xl:grid-cols-2 gap-4">
          <ProviderCatalogue items={d.catalogue ?? []} />
          {!d.items.length ? <Empty title="No provider calls recorded yet" /> : (<>
          <Card title="Provider yield" subtitle={d.note}>
            <div data-testid="provider-yield">
              <PickBars wide="9rem" valueW="3rem" fmt={(n) => n.toFixed(2)} items={d.items.map((p: any) => ({ key: p.provider, label: p.provider, value: Number(p.yield) || 0 }))} />
            </div>
          </Card>
          <Card title="Calls, latency and errors" pad={false}>
            <TableWrap>
              <table className="data">
                <thead><tr><th>Provider</th><th className="text-right">Calls</th><th className="text-right">Errors</th><th className="text-right">New / results</th><th className="text-right">p50</th><th className="text-right">p95</th><th>Last</th></tr></thead>
                <tbody>{d.items.map((p: any) => (
                  <tr key={p.provider}><td>{p.provider}</td><td className="num text-right">{p.calls}</td>
                    <td className={`num text-right ${p.errors ? "text-neg" : ""}`}>{p.errors}</td>
                    <td className="num text-right whitespace-nowrap">{p.new_results} / {p.results}</td><td className="num text-right whitespace-nowrap">{p.p50_ms ?? "—"} ms</td>
                    <td className="num text-right whitespace-nowrap">{p.p95_ms ?? "—"} ms</td><td className="text-[12px] whitespace-nowrap">{fmtAgo(p.last_call)}</td></tr>))}
                </tbody>
              </table>
            </TableWrap>
          </Card></>)}
        </div>
      )}
    </Q>
  );
}

/* ------------------------------------------------------------------------------------------- question detail */

export function QuestionDrawer({ id, onClose, onOpen }: { id: number | null; onClose: () => void; onOpen: (id: number) => void }) {
  const q = useApi<any>(id ? `/api/research/questions/${id}` : null);
  const [claim, setClaim] = useState<number | null>(null);
  return (
    <Drawer open={id !== null} onClose={onClose} title={`Research question #${id ?? ""}`} width="max-w-3xl">
      <Q q={q} rows={8}>
        {(d) => {
          const job = d.jobs?.[0];
          return (
            <div className="space-y-4 text-[13px]">
              <div className="text-[15px] font-medium leading-snug">{d.question}</div>
              <div className="flex flex-wrap gap-1.5"><Badge>{d.area}</Badge><Badge>{d.status}</Badge><Badge>depth {d.depth ?? 0}</Badge>
                {d.voi !== null && d.voi !== undefined && <Badge title="value of information">VOI {Number(d.voi).toFixed(2)}</Badge>}</div>
              <div className="text-dim">{d.rationale}</div>
              {(d.parent?.length > 0 || d.children?.length > 0) && (
                <div><SectionTitle><GitFork size={11} className="inline" /> Investigation tree</SectionTitle>
                  {d.parent?.map((p: any) => <button key={p.id} className="block text-left text-[12.5px] hover:underline" onClick={() => onOpen(p.id)}>↑ #{p.id} {p.question}</button>)}
                  {d.children?.map((c: any) => <button key={c.id} className="block text-left text-[12.5px] hover:underline pl-4" onClick={() => onOpen(c.id)}>↳ #{c.id} {c.question} <span className="text-faint">({c.status})</span></button>)}
                </div>
              )}
              {d.answer && <div><SectionTitle>Answer</SectionTitle><div className="whitespace-pre-wrap border-l-2 border-line pl-3">{d.answer}</div></div>}
              {job && (
                <div>
                  <SectionTitle>Latest run · job #{job.id} <JobStatus status={job.status} /></SectionTitle>
                  {job.metrics && Object.keys(job.metrics).length > 0 && (
                    <div className="grid grid-cols-4 md:grid-cols-7 gap-x-4 gap-y-3 mb-3 border-y border-line py-3" data-testid="job-metrics">
                      {[["calls", job.metrics.provider_calls, "Live provider calls in this run"],
                        ["cache hits", job.metrics.cache_hits, "Queries answered from a recent identical call instead of calling the provider again"],
                        ["reused", job.metrics.cache_reused === undefined ? undefined : `${job.metrics.cache_reused_kept ?? 0}/${job.metrics.cache_reused}`,
                          "Items re-surfaced from cached calls that passed this question's relevance gate, of those re-surfaced" +
                          (job.metrics.cache_unavailable ? ` (${job.metrics.cache_unavailable} cached URLs had no stored text and were not refetched)` : "")],
                        ["sources", job.metrics.sources, undefined], ["dropped", job.metrics.irrelevant_dropped, "Dropped by the relevance gate"],
                        ["claims", job.metrics.claims, undefined],
                        ["info gain", pct(job.metrics.information_gain), "New, relevant, non-duplicate sources per live provider result (reused items are left out)"]].map(([k, v, t]) => (
                        <div key={k as string} title={t as string | undefined}><div className="num text-[22px] leading-none font-semibold tracking-[-0.02em]">{(v as any) ?? "—"}</div><div className="mt-1 text-[11.5px] text-dim">{k}</div></div>))}
                    </div>
                  )}
                  {job.roles?.length > 0 && (
                    <table className="data mb-3"><thead><tr><th>Micro-agent</th><th>Providers</th><th className="text-right">Budget</th><th className="text-right">Results</th><th className="text-right">New</th></tr></thead>
                      <tbody>{job.roles.map((r: any) => <tr key={r.role}><td>{r.label ?? r.role}</td><td className="text-[12px]">{(r.providers ?? []).join(", ")}</td>
                        <td className="num text-right">{r.budget}</td><td className="num text-right">{r.results ?? "—"}</td><td className="num text-right">{r.new ?? "—"}</td></tr>)}</tbody></table>
                  )}
                  {job.trace?.length > 0 && (
                    <ol className="border-l border-line pl-3 space-y-1">{job.trace.map((t: any, i: number) => (
                      <li key={i} className="text-[12px]"><span className="num text-faint">{t.at?.slice(11, 19)}</span> <b>{t.stage}</b>{" "}
                        <span className="text-dim">{Object.entries(t).filter(([k]) => !["stage", "at", "roles"].includes(k)).map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v).slice(0, 80) : v}`).join(" · ")}</span></li>))}</ol>
                  )}
                  {job.error && <div className="text-neg text-[12px] mt-2">{job.error}</div>}
                </div>
              )}
              {d.findings?.length > 0 && <div><SectionTitle>Findings ({d.findings.length})</SectionTitle>
                <ul className="space-y-1.5">{d.findings.map((f: any) => <li key={f.id}><CategoryPill category={f.category} /> <span className="num text-faint">{pct(f.confidence)}</span> {f.claim}
                  {(f.source_urls ?? []).slice(0, 2).map((u: string) => <SourceLink key={u} url={u} />)}</li>)}</ul></div>}
              {d.claims?.length > 0 && <div><SectionTitle>Extracted claims ({d.claims.length})</SectionTitle>
                <ul className="space-y-1">{d.claims.map((c: any) => <li key={c.id} className="text-[12.5px]"><VerificationBadge v={c.verification} /> <Badge>{c.claim_type}</Badge>{" "}
                  <button className="text-left hover:underline" onClick={() => setClaim(c.id)}>{c.text}</button></li>)}</ul></div>}
              {d.contradictions?.length > 0 && <div><SectionTitle>Contradictions</SectionTitle>{d.contradictions.map((x: any) => <ContradictionCard key={x.id} x={x} />)}</div>}
            </div>
          );
        }}
      </Q>
      <ClaimDrawer id={claim} onClose={() => setClaim(null)} />
    </Drawer>
  );
}

