import { ArrowLeft, ExternalLink, History } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { BookmarkButton } from "../components/Actions";
import { useEvidence } from "../components/Evidence";
import { useApi } from "../lib/api";
import { DOMAIN_LABEL, fmtDate, STATUS_META } from "../lib/format";
import { Badge, Card, CategoryPill, Empty, Note, PageHeader, Q, SourceLink, StatusPill, Tabs, Tag } from "../components/ui";
import { bucketOf, bucketStyle, CapLegend } from "../components/CapStatus";
import { Fig, Hero, POLARITY_TOKEN } from "../components/viz";
import { safeHref } from "../lib/format";

const DOMS = ["autonomy", "execution", "communication", "integrations", "memory", "interaction", "work", "transactions", "collaboration", "reliability", "privacy_security"];

export default function ProductDetail() {
  const { slug = "" } = useParams();
  const [sp] = useSearchParams();
  const compare = sp.get("compare");
  if (compare) return <Compare ids={compare} />;
  return <Profile slug={slug} />;
}

function Profile({ slug }: { slug: string }) {
  const q = useApi<any>(`/api/products/${slug}`);
  const [tab, setTab] = useState<"capabilities" | "history" | "scores" | "feedback" | "changes" | "graph">("capabilities");
  const ev = useEvidence();
  return (
    <Q q={q} rows={10}>
      {(d) => {
        const a = d.entity.attrs;
        const caps = d.current.filter((o: any) => o.attribute.startsWith("capability:"));
        const events = d.current.filter((o: any) => o.attribute.startsWith("event:")).sort((x: any, y: any) => (y.as_of ?? "").localeCompare(x.as_of ?? ""));
        const byDom: Record<string, any[]> = {};
        for (const c of caps) (byDom[c.attribute.split(":")[1].split("/")[0]] ??= []).push(c);
        const curScores = d.scores.filter((s: any) => !s.valid_to);
        return (
          <div>
            <Link to="/competitors" className="text-[12px] inline-flex items-center gap-1 mb-2"><ArrowLeft size={12} />All competitors</Link>
            <PageHeader title={d.entity.name}
              subtitle={<span>{a.vendor} · {a.region} · {a.product_type} · <span className="text-faint">{a.group}</span></span>}
              actions={<>
                <BookmarkButton type="product" id={d.entity.id} label={d.entity.name} />
                {a.paeval_url && <a className="text-[12px] inline-flex items-center gap-1" href={safeHref(a.paeval_url)} target="_blank" rel="noopener noreferrer">PAEval profile <ExternalLink size={11} /></a>}
                {(a.official_urls ?? []).slice(0, 2).map((u: string) => <SourceLink key={u} url={u} />)}
              </>} />
            <div className="mb-5 space-y-5" data-testid="product-kpis">
              <Hero value={caps.length}>capability records
                <div className="text-[12px] text-faint">held for {DOMS.filter((dm) => a.domains?.[dm]?.status).length} of {DOMS.length} domains</div>
              </Hero>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-x-8 gap-y-5">
                <Fig n={events.length} label="dated events" />
                <Fig n={d.feedback.length} label="user reports" hint="selected public reports, not representative" />
                <Fig n={curScores.length} label="independent scores" hint={curScores.length ? "each on its own scale" : "none at product level"} />
                <Fig n={d.changes.length} label="recorded changes" hint="history is kept, never overwritten" />
              </div>
            </div>
            <div className="grid lg:grid-cols-4 gap-4 mb-4">
              <Card title="Pricing" className="lg:col-span-2">
                <div className="text-[13px]">{a.price ?? <span className="text-faint">Not documented</span>}</div>
                <div className="text-[11px] text-faint mt-1">Vendor-documented pricing as of {fmtDate(a.as_of)}. Price history is kept in the Changes tab.</div>
              </Card>
              <Card title="Evidence tiers">
                <div className="flex flex-wrap gap-1.5">
                  {Object.entries(a.tiers ?? {}).map(([k, v]: any) => <Badge key={k}>{k}: <span className="num">{v}</span></Badge>)}
                </div>
                <div className="text-[11px] text-faint mt-2">Evidence tier counts as profiled; the figures above are counted from the store.</div>
              </Card>
              <Card title="Independent scores (native scales)">
                {curScores.length === 0 ? <div className="text-faint text-[12.5px]">No independent product-level score.</div> : (
                  <ul className="space-y-1">
                    {curScores.map((s: any) => (
                      <li key={s.id} className="text-[12.5px]"><b className="num">{s.display}</b> <span className="text-dim">{s.benchmark_id}</span> {s.rank && <span className="text-faint">#{s.rank}</span>}
                        {s.ci_low != null && <span className="text-faint num"> CI {s.ci_low}–{s.ci_high}</span>} <SourceLink url={s.url} /></li>
                    ))}
                  </ul>
                )}
              </Card>
            </div>
            <Card pad={false} className="mb-4" title="Capability coverage" subtitle="Click a domain to open its evidence" actions={<CapLegend noRecord />}>
              <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 xl:grid-cols-11 gap-px bg-line">
                {DOMS.map((dm) => {
                  const st = a.domains?.[dm]?.status;
                  const m = st ? STATUS_META[st] : null;
                  return (
                    <button key={dm} onClick={() => ev({ kind: "capability", product: slug, domain: dm, title: d.entity.name })}
                      className="bg-panel p-2.5 text-left hover:bg-panel2" aria-label={`${DOMAIN_LABEL[dm]}: ${m?.label ?? "no record"}`}>
                      <div className="text-[11px] text-faint">{DOMAIN_LABEL[dm]}</div>
                      <div className="mt-1 h-1.5 rounded" style={bucketStyle(bucketOf(st), false)} />
                      <div className="text-[11.5px] mt-1">{m?.label ?? "No record"}</div>
                    </button>
                  );
                })}
              </div>
            </Card>
            <Tabs value={tab} onChange={setTab} tabs={[
              { id: "capabilities", label: `Capability records (${caps.length})` }, { id: "history", label: `Product history (${events.length})` },
              { id: "scores", label: `Scores & studies (${d.scores.length + d.studies.length})` }, { id: "feedback", label: `User feedback (${d.feedback.length})` },
              { id: "changes", label: `Changes (${d.changes.length})` }, { id: "graph", label: `Relations (${d.edges.length})` },
            ]} />
            {tab === "capabilities" && (
              <div className="space-y-3">
                {Object.keys(byDom).length === 0 && <Empty title="No capability records" />}
                {Object.entries(byDom).map(([dm, list]) => (
                  <Card key={dm} title={DOMAIN_LABEL[dm] ?? dm} pad={false}>
                    <table className="data">
                      <thead><tr><th>Topic</th><th>Status</th><th>Evidence</th><th>Record</th><th>As of</th></tr></thead>
                      <tbody>
                        {list.map((o: any) => (
                          <tr key={o.id}>
                            <td className="text-[12px] whitespace-nowrap">{o.attribute.split("/")[1]}</td>
                            <td><StatusPill status={o.status} /></td>
                            <td><CategoryPill category={o.category} /></td>
                            <td className="text-[12.5px]">{o.value}<div className="flex flex-wrap gap-2 mt-1">{o.source_urls.slice(0, 4).map((u: string) => <SourceLink key={u} url={u} />)}</div></td>
                            <td className="text-[12px] whitespace-nowrap">{fmtDate(o.as_of)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </Card>
                ))}
              </div>
            )}
            {tab === "history" && (
              events.length === 0 ? <Empty title="No product history captured yet">History is crawled from PAEval product pages by the paeval_history job.</Empty> : (
                <ol className="relative border-l border-line ml-2 space-y-4">
                  {events.map((e: any) => (
                    <li key={e.id} className="ml-4">
                      <div className="absolute -left-1.5 w-3 h-3 rounded-full border-2 border-panel" style={{ background: e.attribute === "event:news" ? "var(--viz-gray)" : "var(--viz)" }} />
                      <div className="flex flex-wrap items-center gap-1.5 text-[12px]"><span className="num text-faint">{fmtDate(e.as_of)}</span>
                        <Badge>{e.attribute.split(":")[1]}</Badge><CategoryPill category={e.category} />{e.value.tag && <Badge>{e.value.tag}</Badge>}</div>
                      <div className="font-medium mt-0.5">{e.value.title}</div>
                      <div className="text-dim text-[12.5px]">{e.value.summary}</div>
                      {e.value.scope && <div className="text-faint text-[12px]">{e.value.scope}</div>}
                      <div className="flex flex-wrap gap-2 mt-1">{(e.value.links ?? []).map(([u, t]: any) => <SourceLink key={u} url={u} label={t} />)}</div>
                    </li>
                  ))}
                </ol>
              )
            )}
            {tab === "scores" && (
              <div className="space-y-3">
                <Note>Each evaluator's score stays on its own scale; historical values are preserved when a score changes.</Note>
                <Card pad={false} title="Score records">
                  <table className="data"><thead><tr><th>Evaluator</th><th>Value</th><th>Scale</th><th>Rank</th><th>Coverage</th><th>95% CI</th><th>Retrieved</th><th>Valid</th></tr></thead>
                    <tbody>{d.scores.map((s: any) => (
                      <tr key={s.id} className={s.valid_to ? "opacity-60" : ""}><td><SourceLink url={s.url} label={s.benchmark_id} /></td><td className="num">{s.display}</td><td className="text-[12px]">{s.scale}</td>
                        <td className="num">{s.rank ?? "—"}</td><td className="text-[12px]">{s.coverage}</td><td className="num text-[12px]">{s.ci_low != null ? `${s.ci_low}–${s.ci_high}` : "—"}</td>
                        <td className="text-[12px]">{fmtDate(s.retrieved)}</td><td className="text-[12px]">{s.valid_to ? `until ${fmtDate(s.valid_to)}` : "current"}</td></tr>))}
                    </tbody></table>
                </Card>
                {d.studies.map((s: any) => (
                  <Card key={s.id} title={s.title} subtitle={fmtDate(s.published)}><div className="text-[12.5px]">{s.summary}</div><SourceLink url={s.url} /></Card>
                ))}
              </div>
            )}
            {tab === "feedback" && (
              <div className="space-y-2">
                <Note>Selected public first-person reports. Not statistically representative.</Note>
                {d.feedback.length === 0 && <Empty title="No user reports" />}
                {d.feedback.map((f: any) => (
                  <Card key={f.id}>
                    <div className="flex flex-wrap gap-1.5 items-center mb-1">
                      <Tag mark={f.polarity < 0 ? POLARITY_TOKEN.negative : f.polarity > 0 ? POLARITY_TOKEN.positive : POLARITY_TOKEN.mixed}>{f.sentiment}</Tag><Badge>{f.platform}</Badge>
                      {f.failure_modes.map((m: string) => <Link key={m} to="/failures"><Badge>{m}</Badge></Link>)}
                      {f.themes.map((t: string) => <Badge key={t}>{t}</Badge>)}
                      <span className="text-faint text-[12px] ml-auto">{fmtDate(f.date ?? f.checked_at)}</span>
                    </div>
                    <div className="font-medium">{f.topic}</div>
                    <div className="text-[12.5px] text-dim">{f.summary}</div>
                    {f.context && <div className="text-[12px] text-faint mt-1">{f.context}</div>}
                    <SourceLink url={f.url} />
                  </Card>
                ))}
              </div>
            )}
            {tab === "changes" && (
              <Card pad={false}>
                <table className="data"><thead><tr><th><History size={12} className="inline" /> Detected</th><th>Type</th><th>Attribute</th><th>Old</th><th>New</th></tr></thead>
                  <tbody>{d.changes.map((c: any) => (
                    <tr key={c.id}><td className="text-[12px] whitespace-nowrap">{fmtDate(c.event_date ?? c.detected_at)}</td><td><Badge>{c.change_type}</Badge></td>
                      <td className="text-[12px]">{c.attribute}</td><td className="text-[12px] text-faint max-w-xs truncate" title={c.old_value}>{c.old_value ?? "—"}</td>
                      <td className="text-[12px] max-w-md truncate" title={c.new_value}>{c.new_value ?? "—"}</td></tr>))}</tbody></table>
              </Card>
            )}
            {tab === "graph" && (
              <Card>
                <div className="flex flex-wrap gap-2">
                  {d.edges.map((e: any, i: number) => (
                    <Badge key={i}>{e.rel} → {e.type === "product" ? <Link to={`/competitors/${e.other.split(":")[1]}`}>{e.name}</Link> : (e.name ?? e.other)} {e.weight !== 1 && <span className="num text-faint">×{e.weight}</span>}</Badge>
                  ))}
                </div>
                <Link to={`/graph?center=${encodeURIComponent(d.entity.id)}`} className="text-[12px] mt-3 inline-block">Open in Knowledge Graph →</Link>
              </Card>
            )}
          </div>
        );
      }}
    </Q>
  );
}

function Compare({ ids }: { ids: string }) {
  const q = useApi<any[]>(`/api/compare?ids=${ids}`);
  const ev = useEvidence();
  const doms = useMemo(() => DOMS, []);
  return (
    <div>
      <Link to="/competitors" className="text-[12px] inline-flex items-center gap-1 mb-2"><ArrowLeft size={12} />All competitors</Link>
      <PageHeader title="Side-by-side comparison" subtitle="Capability status per domain with the underlying records; scores on native scales." />
      <Q q={q}>
        {(ps) => (
          <div className="overflow-x-auto">
            <table className="data bg-panel border border-line rounded-xl">
              <thead><tr><th className="w-48">Dimension</th>{ps.map((p) => <th key={p.id}><Link to={`/competitors/${p.id}`}>{p.name}</Link></th>)}</tr></thead>
              <tbody>
                <tr><td className="text-dim">Vendor / region</td>{ps.map((p) => <td key={p.id}>{p.attrs.vendor} · {p.attrs.region}</td>)}</tr>
                <tr><td className="text-dim">Type</td>{ps.map((p) => <td key={p.id} className="text-[12px]">{p.attrs.product_type}</td>)}</tr>
                <tr><td className="text-dim">Pricing</td>{ps.map((p) => <td key={p.id} className="text-[12px]">{p.attrs.price ?? "—"}</td>)}</tr>
                <tr><td className="text-dim">Independent scores</td>{ps.map((p) => <td key={p.id} className="text-[12px]">{p.scores.map((s: any) => <div key={s.id}><span className="num font-medium">{s.display}</span> <span className="text-faint">{s.benchmark_id}</span></div>)}{!p.scores.length && "—"}</td>)}</tr>
                <tr><td className="text-dim">Events / reports (−)</td>{ps.map((p) => <td key={p.id} className="num">{p.events} / {p.feedback} ({p.feedback_negative})</td>)}</tr>
                {doms.map((dm) => (
                  <tr key={dm}>
                    <td className="text-dim">{DOMAIN_LABEL[dm]}</td>
                    {ps.map((p) => {
                      const st = p.attrs.domains?.[dm]?.status;
                      const recs = p.capabilities[dm] ?? [];
                      return (
                        <td key={p.id}>
                          <button className="text-left" onClick={() => ev({ kind: "capability", product: p.id, domain: dm, title: p.name })}>
                            <StatusPill status={st ?? "unknown"} />
                            <ul className="mt-1 space-y-0.5">{recs.slice(0, 3).map((r: any, i: number) => <li key={i} className="text-[11.5px] text-dim line-clamp-2">{r.topic}: {r.value}</li>)}</ul>
                          </button>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Q>
    </div>
  );
}
