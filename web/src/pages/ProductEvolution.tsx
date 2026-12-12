import { History, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ExportButton } from "../components/Actions";
import { Badge, Card, CategoryPill, Input, Note, PageHeader, Q, SourceLink, Tabs, Tag } from "../components/ui";
import { CountBar, Dot, Fig, fmtDay, HeatGrid, Hero, ThresholdBars } from "../components/viz";
import { qs, useApi } from "../lib/api";
import { DOMAIN_LABEL, fmtDate } from "../lib/format";
import { Predictions } from "./a/Predictions";
import { ProductMultiPicker } from "./a/ProductPicker";
import { slugOf, Table } from "./a/shared";

const KIND_META: Record<string, { label: string; color: string; confirmed: boolean }> = {
  milestone: { label: "Vendor milestone", color: "var(--viz)", confirmed: true },
  release: { label: "Vendor release", color: "var(--viz-soft)", confirmed: true },
  news: { label: "Reported (news)", color: "var(--viz-gray)", confirmed: false },
};

type Tab = "timeline" | "velocity" | "convergence" | "predictions";

export default function ProductEvolution() {
  const [sp, setSp] = useSearchParams();
  const products = (sp.get("products") ?? "").split(",").filter(Boolean);
  const since = sp.get("since") ?? "";
  const set = (k: string, v: string) => { const n = new URLSearchParams(sp); if (v) n.set(k, v); else n.delete(k); setSp(n, { replace: true }); };
  const [tab, setTab] = useState<Tab>("timeline");
  const [kinds, setKinds] = useState<Record<string, boolean>>({ milestone: true, release: true, news: true });
  const [text, setText] = useState("");
  const q = useApi<any>(`/api/evolution?${qs({ products: products.join(","), since })}`, { placeholderData: (p: any) => p });
  const nav = useNavigate();

  return (
    <div>
      <PageHeader icon={<History size={18} />} title="Product Evolution"
        subtitle="Dated product events with sources. Vendor milestones and releases are shown as confirmed; news coverage is shown separately as reported. Predictions are explicitly labelled and scored once resolved."
        actions={<ExportButton dataset="changes" />} />
      <Tabs<Tab> value={tab} onChange={setTab} tabs={[
        { id: "timeline", label: "Timeline" }, { id: "velocity", label: "Velocity & heatmap" },
        { id: "convergence", label: "Convergence" }, { id: "predictions", label: "Predictions" },
      ]} />
      {tab === "predictions" ? <Predictions /> : (
        <Q q={q} rows={10}>
          {(d) => (
            <>
              {tab === "timeline" && <Timeline d={d} products={products} since={since} set={set} kinds={kinds} setKinds={setKinds} text={text} setText={setText} />}
              {tab === "velocity" && (
                <div className="space-y-4">
                  <Card title="Event heatmap" subtitle={`Dated events per product per week, ${d.heatmap.rows.length} most active products. Click a name to open that product's timeline.`}>
                    {d.heatmap.weeks.length === 0 ? <Note>No dated events in the window.</Note> : <>
                      <HeatGrid weeks={d.heatmap.weeks} partialWeek={d.heatmap.partial_week} unit="event"
                        rows={(d.heatmap.rows as any[]).map((r) => ({ id: slugOf(r.product_id), label: r.product, counts: r.counts }))}
                        onRow={(id) => { set("products", id); setTab("timeline"); }}
                        ariaLabel={`Heatmap of dated events: ${d.heatmap.rows.length} products by ${d.heatmap.weeks.length} weeks`} />
                      <p className="mt-3 text-[11.5px] text-faint">
                        {d.heatmap.partial_week ? `The dashed column (week of ${fmtDay(d.heatmap.partial_week)}) is still open, so its counts can still grow. ` : ""}
                        Empty cells mean no dated event was found, not that nothing happened.
                      </p>
                    </>}
                  </Card>
                  <Card title="Velocity ranking" subtitle="Acceleration = events in the last 30 days ÷ the monthly average over the 60 days before. A product with no earlier events has no baseline, so it shows — instead of a ratio. Arrows mark above 2× and below 0.75×.">
                    <div className="max-h-[560px] overflow-y-auto scroll-thin">
                      <Table head={["#", "Product", <span key="30" className="block text-right">30d</span>, "90d", "Accel.", "Mix"]}>
                        {(d.velocity as any[]).map((v, i) => (
                          <tr key={v.product_id}>
                            <td className="num text-faint">{i + 1}</td>
                            <td><button className="hover:underline text-left font-medium" onClick={() => { set("products", slugOf(v.product_id)); setTab("timeline"); }}>{v.product}</button></td>
                            <td><CountBar v={v.events_30d} max={Math.max(1, ...(d.velocity as any[]).map((x) => x.events_30d))} label="events in the last 30 days" /></td>
                            <td className="num">{v.events_90d}</td>
                            <td className="num">{v.acceleration === null || v.acceleration === undefined ? <span className="text-faint" title="No events before the last 30 days are tracked, so there is no baseline">—</span> :
                              <span style={{ color: v.acceleration > 2 ? "var(--viz)" : v.acceleration < 0.75 ? "var(--viz-neg)" : undefined }} title={v.acceleration > 2 ? "speeding up" : v.acceleration < 0.75 ? "slowing down" : "about the same pace"}>{v.acceleration > 2 ? "↑ " : v.acceleration < 0.75 ? "↓ " : ""}{v.acceleration.toFixed(1)}×</span>}
                              {v.events_90d === v.events_30d && <span className="text-faint" title="no events in prior 60d"> *</span>}</td>
                            <td><div className="flex flex-wrap gap-1">{Object.entries(v.by_kind).map(([k, n]) => <Badge key={k} color={KIND_META[k]?.color}>{k} {String(n)}</Badge>)}</div></td>
                          </tr>
                        ))}
                      </Table>
                    </div>
                    <div className="text-[11px] text-faint mt-1">* all events within the last 30 days. Click a product to see its timeline.</div>
                  </Card>
                </div>
              )}
              {tab === "convergence" && (
                <Card title="Capability convergence" subtitle="Share of profiled products that document or show support per domain. Commoditising domains become table stakes; differentiating domains are where few compete. Click a row to open the capability matrix.">
                  <ThresholdBars lo={0.25} hi={0.6} loLabel="25% and below: differentiating" hiLabel="60% and above: commoditising"
                    rows={[...(d.convergence as any[])].sort((a, b) => b.share - a.share).map((r) => ({ key: r.domain, label: DOMAIN_LABEL[r.domain] ?? r.domain, share: r.share, tag: r.signal }))}
                    onRow={() => nav("/capabilities")} />
                  <div className="mt-3 text-[11.5px] text-faint">
                    {(["differentiating", "contested", "commoditising"] as const).map((k) => `${(d.convergence as any[]).filter((c) => c.signal === k).length} ${k}`).join(" · ")}. Share = products documenting or verifying support ÷ profiled products; unknown is not counted as unsupported.
                  </div>
                  <Table className="mt-3" head={["Domain", "Supported", "Partial/limited", "Profiled", "Recent gains", "Signal"]}>
                    {(d.convergence as any[]).map((c) => (
                      <tr key={c.domain}><td>{DOMAIN_LABEL[c.domain] ?? c.domain}</td><td className="num">{c.supported}</td><td className="num">{c.partial_or_limited}</td>
                        <td className="num">{c.profiled}</td><td className="num">{c.recent_gains}</td><td>{c.signal}</td></tr>
                    ))}
                  </Table>
                </Card>
              )}
            </>
          )}
        </Q>
      )}
    </div>
  );
}

function Timeline({ d, products, since, set, kinds, setKinds, text, setText }: {
  d: any; products: string[]; since: string; set: (k: string, v: string) => void;
  kinds: Record<string, boolean>; setKinds: (k: Record<string, boolean>) => void; text: string; setText: (s: string) => void;
}) {
  const items = useMemo(() => (d.timeline as any[]).filter((e) => kinds[e.group] !== false &&
    (!text || `${e.title} ${e.summary} ${e.product}`.toLowerCase().includes(text.toLowerCase()))), [d.timeline, kinds, text]);
  const counts: Record<string, number> = {};
  for (const e of d.timeline as any[]) counts[e.group] = (counts[e.group] ?? 0) + 1;
  const byMonth: Record<string, any[]> = {};
  for (const e of items) (byMonth[(e.date ?? "undated").slice(0, 7)] ??= []).push(e);

  return (
    <div className="space-y-4">
      <div className="space-y-5" data-testid="tl-kpis">
        <Hero value={items.length}>events in view<div className="text-[12px] text-faint">{d.timeline.length} before the kind and text filters</div></Hero>
        <div className="grid grid-cols-3 gap-x-8 max-w-2xl">
          <Fig n={counts.milestone ?? 0} label="milestones" hint="vendor-confirmed" />
          <Fig n={counts.release ?? 0} label="releases" hint="vendor-confirmed" />
          <Fig n={counts.news ?? 0} label="news reports" hint="third-party, unconfirmed" />
        </div>
      </div>
      <Card pad>
        <div className="flex flex-wrap items-center gap-3">
          <ProductMultiPicker value={products} onChange={(v) => set("products", v.join(","))} />
          <label className="inline-flex items-center gap-1.5 text-[12.5px] text-dim">Since
            <Input type="date" value={since} onChange={(e) => set("since", e.target.value)} aria-label="Since date" />
          </label>
          <label className="inline-flex items-center gap-1.5 text-[12.5px] text-dim"><Search size={13} />
            <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="Filter text" aria-label="Filter timeline text" />
          </label>
          <div className="flex gap-2" role="group" aria-label="Event kinds">
            {Object.entries(KIND_META).map(([k, m]) => (
              <label key={k} className="inline-flex items-center gap-1 text-[12.5px]">
                <input type="checkbox" checked={kinds[k] !== false} onChange={(e) => setKinds({ ...kinds, [k]: e.target.checked })} />
                <Dot color={m.color} />{m.label}
              </label>
            ))}
          </div>
        </div>
      </Card>
      {!items.length ? <Note>No dated events match these filters.</Note> : (
        <div className="space-y-5">
          {Object.entries(byMonth).map(([month, evs]) => (
            <section key={month}>
              <h3 className="text-[11.5px] uppercase tracking-wide text-faint mb-2 sticky top-0 bg-bg py-1 z-10">{month === "undated" ? "Undated" : new Date(month + "-01T00:00:00Z").toLocaleDateString("en-GB", { month: "long", year: "numeric" })} · {evs.length}</h3>
              <ol className="relative border-l border-line ml-2 space-y-2">
                {evs.map((e, i) => {
                  const m = KIND_META[e.group] ?? { label: e.group, color: "var(--viz-gray)", confirmed: false };
                  return (
                    <li key={i} className="ml-4">
                      <span className="absolute -left-[5px] mt-2 w-2.5 h-2.5 rounded-full" style={{ background: m.confirmed ? m.color : "transparent", border: `2px solid ${m.color}` }} aria-hidden />
                      <div className={`rounded-lg p-3 bg-panel border ${m.confirmed ? "border-line" : "border-dashed border-faint"}`}>
                        <div className="flex flex-wrap items-center gap-1.5 mb-1">
                          <span className="num text-[12px] text-faint w-24">{fmtDate(e.date)}</span>
                          <Tag mark={m.color} title={m.confirmed ? "Confirmed by the vendor (official source)" : "Reported by third parties; not vendor-confirmed"}>{m.label}</Tag>
                          <CategoryPill category={e.category} />
                          <Link to={`/competitors/${slugOf(e.product_id)}`} className="font-medium hover:underline">{e.product}</Link>
                          {e.tag && <Badge>{e.tag}</Badge>}
                        </div>
                        <div className="font-medium text-[13px]">{e.title}</div>
                        {e.summary && <div className="text-dim text-[12.5px] mt-0.5">{e.summary}</div>}
                        {e.scope && <div className="text-faint text-[11.5px] mt-1">Scope: {e.scope}</div>}
                        {e.links?.length > 0 && (
                          <div className="flex flex-wrap gap-3 mt-1.5">
                            {e.links.map((l: [string, string], j: number) => <SourceLink key={j} url={l[0]} label={l[1]?.replace(/\s*↗$/, "")} />)}
                          </div>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ol>
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
