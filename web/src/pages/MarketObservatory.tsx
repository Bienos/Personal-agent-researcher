import { Globe2, X } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Chart } from "../components/Chart";
import { useEvidence } from "../components/Evidence";
import { ExportButton, SavedViews } from "../components/Actions";
import { Badge, Button, Card, Note, PageHeader, Q, Select, Stat } from "../components/ui";
import { useApi } from "../lib/api";
import { DOMAIN_LABEL, PALETTE } from "../lib/format";
import { convergenceOption, DistList, heatmapOption, SIGNAL_COLOR, SignalLegend, slugOf, Table } from "./a/shared";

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

          const mapOption = {
            grid: { left: 44, right: 24, top: 36, bottom: 32, containLabel: true },
            tooltip: {
              trigger: "item",
              formatter: (p: any) => {
                const m: MapPt = p.data.raw;
                return `<b>${m.name}</b><br/>${m.group} · ${m.region}<br/>capability breadth: ${m.breadth}<br/>evidence records: ${m.evidence}<br/>dated events: ${m.events}<br/>user reports: ${m.feedback}${m.scored ? "<br/>has external benchmark scores" : ""}<br/><i>click to open profile</i>`;
              },
            },
            xAxis: { type: "value", name: "capability breadth (domains supported)", nameLocation: "middle", nameGap: 24, minInterval: 1, min: -0.5, max: (v: any) => Math.ceil(v.max) },
            yAxis: { type: "log", name: "evidence records (log)", nameLocation: "middle", nameGap: 36, min: 1 },
            series: groups.map((g, i) => ({
              name: g, type: "scatter",
              itemStyle: { color: PALETTE[i % PALETTE.length], opacity: 0.8, borderColor: "rgba(0,0,0,0.25)" },
              emphasis: { focus: "series", label: { show: true, formatter: (p: any) => p.data.raw.name, position: "top", fontSize: 11 } },
              data: pts.filter((p) => p.group === g).map((p) => ({
                value: [p.breadth + (Math.sin(p.name.length * 7.3) * 0.18), Math.max(1, p.evidence)], raw: p,
                symbolSize: 6 + Math.sqrt(p.events) * 4,
              })),
            })),
          };

          return (
            <div className="space-y-4">
              <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
                <Stat label="Products tracked" value={d.products} hint={filtered ? `${pts.length} match filters` : "all groups"} />
                <Stat label="Fully profiled" value={d.profiled} hint={`${Math.round((d.profiled / d.products) * 100)}% of tracked`} />
                <Stat label="Externally scored" value={d.scored} hint="≥1 public benchmark" />
                <Stat label="Regions" value={Object.keys(d.by_region).length} hint={`${d.by_region.UNK ?? 0} region unknown`} />
                <Stat label="Active · 30d" value={(d.velocity as any[]).filter((v) => v.events_30d > 0).length} hint="products with dated events" />
                <Stat label="Commoditising domains" value={(d.convergence as any[]).filter((c) => c.signal === "commoditising").length}
                  hint={`${(d.convergence as any[]).filter((c) => c.signal === "differentiating").length} differentiating`} />
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <Select label="Region" value={f.region} onChange={(v) => setF({ ...f, region: v })}
                  options={[{ value: "", label: "All regions" }, ...Object.keys(d.by_region).map((r) => ({ value: r, label: `${r} (${d.by_region[r]})` }))]} />
                <Select label="Group" value={f.group} onChange={(v) => setF({ ...f, group: v })}
                  options={[{ value: "", label: "All groups" }, ...groups.map((g) => ({ value: g, label: `${g} (${d.by_group[g]})` }))]} />
                {filtered && <Button size="sm" variant="ghost" onClick={() => setF({ region: "", group: "" })}><X size={12} />Clear</Button>}
              </div>

              <div className="grid xl:grid-cols-3 gap-4">
                <Card className="xl:col-span-2" title="Market map" subtitle="x = capability breadth · y = evidence records · bubble size = dated events · colour = group. Click a bubble for the product profile.">
                  {pts.length ? <Chart option={mapOption} height={420} ariaLabel="Market map scatter of products by capability breadth and evidence count"
                    onEvents={{ click: (p: any) => p.data?.raw && nav(`/competitors/${slugOf(p.data.raw.id)}`) }} />
                    : <Note>No products match these filters.</Note>}
                  <div className="text-[11px] text-faint mt-1">Breadth counts domains with documented or independently observed support; it is not a quality score. Low evidence means less is known, not that a product is weak. Horizontal jitter (±0.2) is added to separate overlapping points.</div>
                </Card>
                <div className="space-y-4">
                  <Card title="By region" subtitle="click to filter"><DistList data={regionCounts} active={f.region} onPick={(k) => setF({ ...f, region: f.region === k ? "" : k })} /></Card>
                  <Card title="By group" subtitle="click to filter"><DistList data={groupCounts} active={f.group} color="#a78bfa" onPick={(k) => setF({ ...f, group: f.group === k ? "" : k })} /></Card>
                </div>
              </div>

              <div className="grid xl:grid-cols-2 gap-4">
                <Card title="Capability convergence" subtitle="Share of profiled products documenting or showing support, per domain (all products). Click a bar for the definition."
                  actions={<SignalLegendInline />}>
                  <Chart option={convergenceOption(d.convergence)} height={340} ariaLabel="Capability convergence by domain"
                    onEvents={{ click: (p: any) => {
                      const rows = [...d.convergence].sort((a: any, b: any) => a.share - b.share);
                      const r = rows[p.dataIndex];
                      if (r) ev({ kind: "custom", title: `Convergence · ${DOMAIN_LABEL[r.domain] ?? r.domain}`, body: <ConvergenceDetail r={r} /> });
                    } }} />
                  <SignalLegend />
                </Card>
                <Card title="By product type" subtitle={filtered ? "within current filters" : "vendor/evaluator-stated type labels"}>
                  <div className="max-h-[370px] overflow-y-auto scroll-thin pr-1"><DistList data={byType} color="#34d399" /></div>
                </Card>
              </div>

              <div className="grid xl:grid-cols-5 gap-4">
                <Card className="xl:col-span-2" title="Release velocity" subtitle="Dated vendor events. Acceleration = last-30d count ÷ average 30d count in the prior 60d.">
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
                <Card className="xl:col-span-3" title="Event heatmap" subtitle="Dated events per product per week (top products by activity). Open Product Evolution for the underlying sources.">
                  {hm.rows.length ? <Chart option={heatmapOption(hm)} height={Math.max(260, hm.rows.length * 16 + 80)} ariaLabel="Heatmap of dated events by product and week"
                    onEvents={{ click: (p: any) => { const r = [...hm.rows].reverse()[p.value?.[1]]; const m = r && byName[r.product]; if (m) nav(`/evolution?products=${encodeURIComponent(slugOf(m.id))}`); } }} />
                    : <Note>No events for products in this filter.</Note>}
                </Card>
              </div>
            </div>
          );
        }}
      </Q>
    </div>
  );
}

function SignalLegendInline() {
  return <span className="text-[11px] text-faint hidden md:inline">thresholds 25% / 60%</span>;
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
