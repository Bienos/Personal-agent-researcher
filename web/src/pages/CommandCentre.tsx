import { AlertTriangle, ArrowRight, LayoutDashboard, RefreshCw, Sparkles, TrendingUp } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { useApi, useApiMutation } from "../lib/api";
import { fmtAgo, fmtDate } from "../lib/format";
import { Badge, Bar, Button, Card, CategoryPill, Empty, Note, PageHeader, Q, Select, SourceLink, Stat } from "../components/ui";
import { FounderQuestions } from "./ops/Founder";
import { PulseSection } from "./today/Pulse";

export default function CommandCentre() {
  const q = useApi<any>("/api/overview", { refetchInterval: 30_000 });
  const gen = useApiMutation("POST", () => "/api/briefing/generate", ["/api/overview", "/api/briefing"]);
  const [ver, setVer] = useState<number | null>(null);
  const day: string | undefined = q.data?.briefing?.date;
  const bv = useApi<any>(day ? `/api/briefing?date=${day}${ver ? `&version=${ver}` : ""}` : null);
  const versions: { version: number; generated_at: string; generator: string; superseded_at?: string | null }[] = bv.data?.versions ?? [];
  return (
    <div>
      <PageHeader icon={<LayoutDashboard size={18} />} title="Command Centre"
        subtitle="Daily briefing, significant changes, opportunities, threats and research activity across the personal-agent market."
        actions={<Button onClick={() => gen.mutate({} as any)} disabled={gen.isPending}><RefreshCw size={13} className={gen.isPending ? "animate-spin" : ""} />Regenerate briefing</Button>} />
      {gen.error && <div className="mb-3"><Note>Briefing generation failed: {gen.error.message}</Note></div>}
      <PulseSection />
      <div className="mb-4"><FounderQuestions /></div>
      <Q q={q} rows={8}>
        {(d) => {
          const b = (ver && bv.data?.briefing?.version === ver ? bv.data.briefing : null) ?? d.briefing;
          const viewing = versions.find((v) => v.version === b?.version);
          const c = d.counts;
          return (
            <div className="space-y-4">
              <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-8 gap-3">
                <Stat label="Products tracked" value={c.products} hint={`${c.profiled} fully profiled`} />
                <Stat label="Companies" value={c.companies} />
                <Stat label="Current records" value={c.observations.toLocaleString()} hint={`${c.historical_observations} historical`} />
                <Stat label="Sources" value={c.sources.toLocaleString()} />
                <Stat label="Events · 7d" value={c.events_7d} hint="dated product events" />
                <Stat label="User reports" value={c.feedback} />
                <Stat label="Findings" value={c.findings} hint={`${c.open_questions} open questions`} />
                <Stat label="Jobs" value={`${c.jobs_running}/${c.jobs_queued}`} hint="running / queued" />
              </div>

              <div className="grid lg:grid-cols-3 gap-4">
                <Card className="lg:col-span-2" title={<span className="flex items-center gap-2"><Sparkles size={14} />Daily briefing {b ? `· ${fmtDate(b.date)}` : ""}</span>}
                  subtitle={b ? `Timezone ${b.timezone} · ${b.summary_mode}` : undefined}
                  actions={versions.length > 1 ? <Select label="Version" value={String(ver ?? "")} onChange={(v) => setVer(v ? Number(v) : null)}
                    options={versions.map((v, i) => ({ value: i === 0 ? "" : String(v.version), label: `v${v.version} · ${fmtDate(v.generated_at)}${i === 0 ? " (current)" : ""}` }))} /> : undefined}>
                  {!b ? <Empty title="No briefing yet">Generate one, or wait for the daily scheduled job.</Empty> : (
                    <div className="space-y-4">
                      {viewing?.superseded_at ? <Note>Viewing version {viewing.version} of this day's briefing, generated {fmtDate(viewing.generated_at)} and superseded {fmtDate(viewing.superseded_at)}. Earlier versions are kept, never overwritten.</Note> : null}
                      {b.executive_summary ? <div className="whitespace-pre-wrap leading-relaxed">{b.executive_summary}</div> :
                        <Note>Deterministic briefing (no model configured). Items below are computed directly from the change log, dated events and research jobs.</Note>}
                      <div className="grid grid-cols-3 md:grid-cols-6 gap-2 text-center">
                        {Object.entries(b.headline_counts).map(([k, v]) => (
                          <div key={k} className="bg-panel2 rounded-lg py-2"><div className="num text-lg font-semibold">{String(v)}</div><div className="text-[10.5px] text-faint">{k.replace(/_/g, " ")}</div></div>
                        ))}
                      </div>
                      {b.threats?.length > 0 && (
                        <div>
                          <h3 className="text-[12px] uppercase tracking-wide text-faint mb-1.5 flex items-center gap-1.5"><AlertTriangle size={12} />Threats — competitor moves in DODDY gap areas</h3>
                          <ul className="space-y-1.5">
                            {b.threats.map((t: any, i: number) => (
                              <li key={i} className="flex flex-wrap items-center gap-2">
                                <span className="num text-faint text-[12px] w-20">{fmtDate(t.date)}</span>
                                <span className="font-medium">{t.product}</span><span>{t.title}</span>
                                {t.doddy_gap_domains.map((g: string) => <Badge key={g} color="#dc2626">gap: {g}</Badge>)}
                                {t.sources[0] && <SourceLink url={t.sources[0]} />}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {b.significant_changes?.length > 0 && (
                        <div>
                          <h3 className="text-[12px] uppercase tracking-wide text-faint mb-1.5">Significant changes since previous briefing</h3>
                          <ul className="space-y-1">
                            {b.significant_changes.slice(0, 8).map((ch: any) => (
                              <li key={ch.id} className="text-[12.5px]"><Badge>{ch.change_type}</Badge> <b>{ch.name}</b> · {ch.attribute} <span className="text-dim">{(ch.new_value ?? ch.old_value ?? "").slice(0, 140)}</span></li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {b.recommendations?.length > 0 && (
                        <div>
                          <h3 className="text-[12px] uppercase tracking-wide text-faint mb-1.5">Research recommendations</h3>
                          <ul className="list-disc pl-5 space-y-0.5">{b.recommendations.map((r: string) => <li key={r}>{r}</li>)}</ul>
                        </div>
                      )}
                    </div>
                  )}
                </Card>

                <div className="space-y-4">
                  <Card title="Top opportunities" actions={<Link to="/opportunities" className="text-[12px]">Radar <ArrowRight size={11} className="inline" /></Link>}>
                    <ul className="space-y-2">
                      {d.opportunities.map((o: any) => (
                        <li key={o.id}>
                          <div className="flex justify-between gap-2 text-[13px]"><span>{o.title}</span><span className="num text-dim">{o.score.toFixed(2)}</span></div>
                          <Bar value={o.score} />
                        </li>
                      ))}
                    </ul>
                    <div className="text-[11px] text-faint mt-2">Hypotheses until validated by experiments.</div>
                  </Card>
                  <Card title="Recommended DODDY work" actions={<Link to="/doddy" className="text-[12px]">Engineering <ArrowRight size={11} className="inline" /></Link>}>
                    <ul className="space-y-1.5">
                      {d.recommendations.map((r: any) => (
                        <li key={r.id} className="flex items-center justify-between gap-2 text-[13px]">
                          <span>{r.title}</span><Badge color={r.priority === "high" ? "#dc2626" : "#d97706"}>{r.priority}</Badge>
                        </li>
                      ))}
                    </ul>
                  </Card>
                </div>
              </div>

              <div className="grid lg:grid-cols-3 gap-4">
                <Card className="lg:col-span-2" title="Market events · last 14 days" actions={<Link to="/evolution" className="text-[12px]">Product Evolution <ArrowRight size={11} className="inline" /></Link>} pad={false}>
                  {d.events.length === 0 ? <Empty title="No dated events in the last 14 days" /> : (
                    <ul className="divide-y divide-line">
                      {d.events.map((e: any, i: number) => (
                        <li key={i} className="px-4 py-2.5 flex gap-3">
                          <span className="num text-faint text-[12px] w-24 shrink-0">{fmtDate(e.date)}</span>
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <Link to={`/competitors/${e.product_id.split(":")[1]}`} className="font-medium">{e.product}</Link>
                              <Badge>{e.group}</Badge><CategoryPill category={e.category} />{e.tag && <Badge>{e.tag}</Badge>}
                            </div>
                            <div className="mt-0.5">{e.title}</div>
                            {e.links?.[0] && <SourceLink url={e.links[0][0]} label={e.links[0][1]} />}
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                </Card>
                <div className="space-y-4">
                  <Card title={<span className="flex items-center gap-1.5"><TrendingUp size={13} />Fastest-moving products</span>} subtitle="Dated events · 30 / 90 days">
                    <ul className="space-y-1.5">
                      {d.velocity.map((v: any) => (
                        <li key={v.product_id} className="flex items-center gap-2 text-[13px]">
                          <Link className="flex-1 truncate" to={`/competitors/${v.product_id.split(":")[1]}`}>{v.product}</Link>
                          <span className="num">{v.events_30d}</span><span className="num text-faint">/ {v.events_90d}</span>
                        </li>
                      ))}
                    </ul>
                  </Card>
                  <Card title="Research activity" actions={<Link to="/research-ops" className="text-[12px]">Operations <ArrowRight size={11} className="inline" /></Link>}>
                    <ul className="space-y-1.5">
                      {d.jobs.map((j: any) => (
                        <li key={j.id} className="flex items-center gap-2 text-[12.5px]">
                          <Badge color={j.status === "succeeded" ? "#16a34a" : j.status === "failed" ? "#dc2626" : j.status === "running" ? "#0284c7" : "#94a3b8"}>{j.status}</Badge>
                          <span className="flex-1 truncate">#{j.id} {j.kind}</span><span className="text-faint">{fmtAgo(j.finished_at ?? j.created_at)}</span>
                        </li>
                      ))}
                    </ul>
                  </Card>
                </div>
              </div>
              <div className="text-[11px] text-faint">PAEval snapshot {d.paeval_as_of}. Third-party scores belong to their evaluators; see Benchmark Laboratory for native scales.</div>
            </div>
          );
        }}
      </Q>
    </div>
  );
}
