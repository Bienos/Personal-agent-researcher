import { Globe2, X } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useEvidence } from "../components/Evidence";
import { ExportButton, SavedViews } from "../components/Actions";
import { Badge, Button, Card, Note, PageHeader, Q, Select } from "../components/ui";
import { BreadthScatter, HeatGrid, Hero, PickBars, ThresholdBars } from "../components/viz";
import { useApi } from "../lib/api";
import { DOMAIN_LABEL, REGION_LABEL } from "../lib/format";
import { DistList, SIGNAL_COLOR, slugOf, Table } from "./a/shared";

type MapPt = { id: string; name: string; region: string; group: string; breadth: number; evidence: number; events: number; feedback: number; scored: boolean };
type Filters = { region: string; group: string };

export default function MarketObservatory() {
  const q = useApi<any>("/api/market");
  const products = useApi<any[]>("/api/products");
  const [f, setF] = useState<Filters>({ region: "", group: "" });
  const nav = useNavigate();
  const ev = useEvidence();

  const typeOf = useMemo(() => {
    const m: Record<string, string> = {};
    for (const p of products.data ?? []) m[p.id] = p.type ?? "Unknown";
    return m;
  }, [products.data]);

  return (
    <div>
      <PageHeader icon={<Globe2 size={18} />} title="Market Observatory"
        subtitle="Structure of the personal-agent market: who is tracked, where they sit, how fast they ship and which capabilities are converging. Click any product to open its profile and sources."
        actions={<><SavedViews<Filters> workspace="market" state={f} onLoad={(s) => setF({ region: s.region ?? "", group: s.group ?? "" })} /><ExportButton dataset="products" /></>} />
      <Q q={q} rows={10}>
        {(d) => {
          const match = (p: { region?: string; group?: string }) => (!f.region || p.region === f.region) && (!f.group || p.group === f.group);
          const pts: MapPt[] = d.map.filter(match);
          const byId = Object.fromEntries((d.map as MapPt[]).map((p) => [p.id, p]));
          const byName = Object.fromEntries((d.map as MapPt[]).map((p) => [p.name, p]));
          const filtered = !!(f.region || f.group);
          const groups: string[] = Object.keys(d.by_group);
          const byType: Record<string, number> = {};
          for (const p of pts) { const t = typeOf[p.id] ?? "Unknown"; byType[t] = (byType[t] ?? 0) + 1; }
          const regionCounts: Record<string, number> = {};
          for (const p of (d.map as MapPt[]).filter((p) => !f.group || p.group === f.group)) regionCounts[p.region] = (regionCounts[p.region] ?? 0) + 1;
          const groupCounts: Record<string, number> = {};
          for (const p of (d.map as MapPt[]).filter((p) => !f.region || p.region === f.region)) groupCounts[p.group] = (groupCounts[p.group] ?? 0) + 1;
          const velocity = (d.velocity as any[]).filter((v) => !filtered || (byId[v.product_id] && match(byId[v.product_id])));
          const hm = { weeks: d.heatmap.weeks, rows: (d.heatmap.rows as any[]).filter((r) => !filtered || (byName[r.product] && match(byName[r.product]))) };

          const commod = (d.convergence as any[]).filter((c) => c.signal === "commoditising").length;
          const diff = (d.convergence as any[]).filter((c) => c.signal === "differentiating").length;
          const unk = d.by_region.UNK ?? 0, known = Object.keys(d.by_region).filter((r) => r !== "UNK").length;
          const regionItems = Object.entries(regionCounts).filter(([k]) => k !== "UNK").sort((a, b) => b[1] - a[1])
            .map(([k, v]) => ({ key: k, label: REGION_LABEL[k] ?? k, value: v }));
          if (regionCounts.UNK) regionItems.push({ key: "UNK", label: REGION_LABEL.UNK, value: regionCounts.UNK, gap: true } as any);
          const groupItems = Object.entries(groupCounts).sort((a, b) => b[1] - a[1]).map(([k, v]) => ({ key: k, label: k, value: v }));
          const Fig = ({ n, label, hint }: { n: React.ReactNode; label: string; hint?: string }) => (
            <div><div className="text-[34px] leading-none font-semibold tracking-[-0.03em] num">{n}</div><div className="mt-1.5 text-[13px] text-dim">{label}</div>{hint && <div className="text-[11.5px] text-faint">{hint}</div>}</div>
          );

          return (
            <div className="space-y-4">
              <div className="flex flex-wrap items-end gap-x-12 gap-y-6" data-testid="market-kpis">
                <Hero value={d.products}>products tracked{filtered && <div className="text-[12px] text-faint">{pts.length} match the filters</div>}</Hero>
                <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-5 gap-x-8 gap-y-5 flex-1 min-w-[300px]">
                  <Fig n={d.profiled} label="profiled in depth" hint={`${Math.round((d.profiled / d.products) * 100)}% of tracked`} />
                  <Fig n={d.scored} label="carry an evaluator score" hint="at least one public benchmark" />
                  <Fig n={d.active_30d} label="active in the last 30 days" hint="products with dated events" />
                  <Fig n={known} label="regions recorded" hint={`${unk} products have none`} />
                  <Fig n={commod} label="commoditising domains" hint={`${diff} differentiating`} />
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <Select label="Region" value={f.region} onChange={(v) => setF({ ...f, region: v })}
                  options={[{ value: "", label: "All regions" }, ...Object.keys(d.by_region).map((r) => ({ value: r, label: `${r} (${d.by_region[r]})` }))]} />
                <Select label="Group" value={f.group} onChange={(v) => setF({ ...f, group: v })}
                  options={[{ value: "", label: "All groups" }, ...groups.map((g) => ({ value: g, label: `${g} (${d.by_group[g]})` }))]} />
                {filtered && <Button size="sm" variant="ghost" onClick={() => setF({ region: "", group: "" })}><X size={12} />Clear</Button>}
              </div>

              <div className="grid xl:grid-cols-3 gap-4">
                <Card className="xl:col-span-2" title="Breadth against evidence" subtitle="One dot per product; size shows dated events. Products outside the filter turn gray and stay where they are. Click a dot for the product profile.">
                  {d.map.length ? <BreadthScatter pts={d.map as MapPt[]} on={match} onPick={(id) => nav(`/competitors/${slugOf(id)}`)} domains={(d.convergence as any[]).length}
                    ariaLabel={`Scatter of ${d.map.length} products: capability breadth against evidence records, dot size by dated events`} /> : <Note>No products tracked yet.</Note>}
                  <div className="text-[11.5px] text-faint mt-2 leading-relaxed">Breadth counts domains with documented or independently observed support; it is not a quality score. Low evidence means less is known, not that a product is weak. Columns are wider where more products sit, and dots with equal values are nudged apart so all stay visible: the column is the exact breadth.</div>
                </Card>
                <div className="space-y-4">
                  <Card title="Where products are based" subtitle="Products per region, as recorded. Click to filter.">
                    <PickBars items={regionItems} active={f.region} onPick={(k) => setF({ ...f, region: f.region === k ? "" : k })} />
                    {regionCounts.UNK ? <div className="mt-3 text-[11.5px] text-faint leading-relaxed">“Not recorded” is a gap in the data, not a region. Any share by country covers only products where a region is recorded.</div> : null}
                  </Card>
                  <Card title="Groups" subtitle="From the product catalogue. Click to filter.">
                    <PickBars stacked items={groupItems} active={f.group} onPick={(k) => setF({ ...f, group: f.group === k ? "" : k })} />
                  </Card>
                </div>
              </div>

              <div className="grid xl:grid-cols-3 gap-4">
                <Card className="xl:col-span-2" title="Capability convergence" subtitle="Share of profiled products documenting or showing support, per domain (all products). Click a row for the definition.">
                  <ThresholdBars lo={0.25} hi={0.6} loLabel="25% and below: differentiating" hiLabel="60% and above: commoditising"
                    rows={[...(d.convergence as any[])].sort((a, b) => b.share - a.share).map((r) => ({ key: r.domain, label: DOMAIN_LABEL[r.domain] ?? r.domain, share: r.share, tag: r.signal }))}
                    onRow={(k) => { const r = (d.convergence as any[]).find((x) => x.domain === k); if (r) ev({ kind: "custom", title: `Convergence · ${DOMAIN_LABEL[r.domain] ?? r.domain}`, body: <ConvergenceDetail r={r} /> }); }} />
                  <div className="mt-3 text-[11.5px] text-faint">
                    {(["differentiating", "contested", "commoditising"] as const).map((k) => `${(d.convergence as any[]).filter((c) => c.signal === k).length} ${k}`).join(" · ")}. Share = products documenting or verifying support ÷ profiled products.
                  </div>
                </Card>
                <Card title="By product type" subtitle={filtered ? "within current filters" : "vendor/evaluator-stated type labels"}>
                  <div className="max-h-[370px] overflow-y-auto scroll-thin pr-1"><DistList data={byType} color="var(--viz)" /></div>
                </Card>
              </div>

              <Card title="Event heatmap" subtitle="Dated events per product per week, the most active products. Click a name to open its timeline.">
                {hm.rows.length ? (
                  <HeatGrid weeks={d.heatmap.weeks} partialWeek={d.heatmap.partial_week} unit="event"
                    rows={(hm.rows as any[]).map((r) => ({ id: r.product_id ? slugOf(r.product_id) : r.product, label: r.product, counts: r.counts }))}
                    onRow={(id) => nav(`/evolution?products=${encodeURIComponent(id)}`)} ariaLabel={`Heatmap of dated events: ${hm.rows.length} products by ${d.heatmap.weeks.length} weeks`} />
                ) : <Note>No events for products in this filter.</Note>}
              </Card>
              <Card title="Release velocity" subtitle="Dated vendor events. Acceleration = last-30d count ÷ average 30d count in the prior 60d.">
                  <div className="max-h-[420px] overflow-y-auto scroll-thin">
                    <Table head={["Product", "30d", "90d", "Mix", "Accel."]}>
                      {velocity.map((v) => (
                        <tr key={v.product_id}>
                          <td><Link to={`/competitors/${slugOf(v.product_id)}`} className="hover:underline font-medium">{v.product}</Link></td>
                          <td className="num">{v.events_30d}</td>
                          <td className="num">{v.events_90d}</td>
                          <td><div className="flex flex-wrap gap-1">{Object.entries(v.by_kind).map(([k, n]) => <Badge key={k}>{k} {String(n)}</Badge>)}</div></td>
                          <td className="num" title={v.events_90d === v.events_30d ? "All events fall in the last 30 days — no baseline" : undefined}>
                            {v.acceleration === null || v.acceleration === undefined ? <span className="text-faint" title="No events before the last 30 days are tracked, so there is no baseline">—</span> :
                              <span className={v.acceleration > 2 ? "text-emerald-500" : v.acceleration < 0.75 ? "text-red-500" : ""}>{v.acceleration.toFixed(1)}×</span>}
                          </td>
                        </tr>
                      ))}
                    </Table>
                    {!velocity.length && <Note>No dated events for products in this filter.</Note>}
                  </div>
                </Card>
            </div>
          );
        }}
      </Q>
    </div>
  );
}

function ConvergenceDetail({ r }: { r: any }) {
  return (
    <div className="space-y-3 text-[13px]">
      <div className="flex gap-2 items-center"><Badge color={SIGNAL_COLOR[r.signal]}>{r.signal}</Badge><span className="num">{(r.share * 100).toFixed(0)}% share</span></div>
      <ul className="space-y-1">
        <li><b className="num">{r.supported}</b> of <b className="num">{r.profiled}</b> profiled products document or independently show support.</li>
        <li><b className="num">{r.partial_or_limited}</b> products have partial, limited or conditional support.</li>
        <li><b className="num">{r.recent_gains}</b> products gained support recently.</li>
      </ul>
      <Note>Signal rule: share ≥ 60% → commoditising (table stakes), ≤ 25% → differentiating, otherwise contested. Unknown/undisclosed is not counted as unsupported.</Note>
      <Link to="/capabilities" className="text-accent hover:underline">Open the capability matrix for per-product records and sources →</Link>
    </div>
  );
}
