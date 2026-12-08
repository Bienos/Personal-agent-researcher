import { AlertTriangle, MessagesSquare, X } from "lucide-react";
import { useEffect, useRef } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Chart } from "../components/Chart";
import { ExportButton } from "../components/Actions";
import { Badge, Button, Card, Input, PageHeader, Q, Select, SourceLink, Stat } from "../components/ui";
import { qs, useApi } from "../lib/api";
import { fmtDate } from "../lib/format";
import { useProducts } from "./a/ProductPicker";
import { POLARITY_COLOR } from "./a/shared";
import { VoiceClusters } from "./ops/Voice";

const POL = [{ k: "negative", v: -1 }, { k: "mixed", v: 0 }, { k: "positive", v: 1 }] as const;
const polColor = (p: number | null | undefined) => (p === -1 ? POLARITY_COLOR.negative : p === 1 ? POLARITY_COLOR.positive : POLARITY_COLOR.mixed);

function stacked(labels: string[], rows: { negative?: number; mixed?: number; positive?: number }[]) {
  return {
    tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
    grid: { left: 8, right: 16, top: 28, bottom: 8, containLabel: true },
    xAxis: { type: "value", minInterval: 1 },
    yAxis: { type: "category", data: labels, axisLabel: { fontSize: 10.5, width: 130, overflow: "truncate" } },
    series: POL.map((p) => ({ name: p.k, type: "bar", stack: "s", barMaxWidth: 14, itemStyle: { color: POLARITY_COLOR[p.k] }, data: rows.map((r) => r[p.k] ?? 0) })),
  };
}

export default function ConsumerIntelligence() {
  const [sp, setSp] = useSearchParams();
  const f = { product: sp.get("product") ?? "", theme: sp.get("theme") ?? "", polarity: sp.get("polarity") ?? "", failure: sp.get("failure") ?? "", q: sp.get("q") ?? "" };
  const focus = sp.get("focus");
  const set = (patch: Partial<typeof f>) => { const n = new URLSearchParams(sp); for (const [k, v] of Object.entries(patch)) { if (v) n.set(k, v); else n.delete(k); } setSp(n, { replace: true }); };
  const cq = useApi<any>("/api/consumer");
  const fq = useApi<any[]>(`/api/feedback?${qs(f)}`, { placeholderData: (p: any) => p });
  const failures = useApi<any>("/api/failures");
  const { bySlug } = useProducts();
  const pname = (s: string) => bySlug[s]?.name ?? s;
  const filtered = Object.values(f).some(Boolean);

  const focusRef = useRef<HTMLLIElement | null>(null);
  useEffect(() => { if (focus && focusRef.current) focusRef.current.scrollIntoView({ behavior: "smooth", block: "center" }); }, [focus, fq.data]);

  return (
    <div>
      <PageHeader icon={<MessagesSquare size={18} />} title="Consumer Intelligence"
        subtitle="What users report about personal agents: complaint themes, product sentiment, switching behaviour and feature requests. Every item links to the original post."
        actions={<ExportButton dataset="feedback" />} />
      <div role="note" className="mb-4 flex items-start gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-[12.5px]">
        <AlertTriangle size={15} className="text-amber-500 mt-0.5 shrink-0" />
        <div><b>Selected reports, not a survey.</b> {cq.data?.caveat ?? "Reports are manually selected and not statistically representative."} Counts show what was collected, not prevalence among users. Self-reports are unverified.</div>
      </div>
      <div className="mb-4"><VoiceClusters /></div>
      <Q q={cq} rows={8}>
        {(d) => {
          const clusters = [...d.clusters].sort((a: any, b: any) => a.total - b.total);
          const prods = Object.entries(d.by_product as Record<string, any>).map(([k, v]) => ({ k, ...v, total: (v.negative ?? 0) + (v.mixed ?? 0) + (v.positive ?? 0) }))
            .sort((a, b) => a.total - b.total);
          return (
            <div className="space-y-4">
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                <Stat label="Selected reports" value={d.reports} />
                <Stat label="Products covered" value={Object.keys(d.by_product).length} />
                <Stat label="Themes" value={d.clusters.length} />
                <Stat label="Platforms" value={Object.keys(d.platforms).filter((k) => k !== "null").length}
                  hint={Object.entries(d.platforms).filter(([k]) => k !== "null").map(([k, v]) => `${k} ${v}`).join(" · ")} />
              </div>
              <div className="grid xl:grid-cols-2 gap-4">
                <Card title="Theme clusters" subtitle="Reports per theme by polarity. Click a bar to filter the report list.">
                  <Chart option={stacked(clusters.map((c: any) => c.label), clusters)} height={Math.max(280, clusters.length * 22 + 40)} ariaLabel="Theme clusters by sentiment"
                    onEvents={{ click: (p: any) => { const c = clusters[p.dataIndex]; if (c) set({ theme: f.theme === c.theme ? "" : c.theme, focus: "" } as any); } }} />
                </Card>
                <Card title="Product sentiment" subtitle="Selected reports per product by polarity. Click to filter.">
                  <Chart option={stacked(prods.map((p) => pname(p.k)), prods)} height={Math.max(280, prods.length * 24 + 40)} ariaLabel="Sentiment by product"
                    onEvents={{ click: (p: any) => { const r = prods[p.dataIndex]; if (r) set({ product: f.product === r.k ? "" : r.k } as any); } }} />
                </Card>
              </div>

              <div className="grid xl:grid-cols-3 gap-4">
                <Card className="xl:col-span-2" title="Reports" subtitle={fq.data ? `${fq.data.length} matching` : undefined}
                  actions={filtered ? <Button size="sm" variant="ghost" onClick={() => set({ product: "", theme: "", polarity: "", failure: "", q: "" })}><X size={12} />Clear filters</Button> : undefined}>
                  <div className="flex flex-wrap gap-2 mb-3">
                    <Select label="Product" value={f.product} onChange={(v) => set({ product: v })}
                      options={[{ value: "", label: "All" }, ...Object.keys(d.by_product).map((k) => ({ value: k, label: pname(k) }))]} />
                    <Select label="Theme" value={f.theme} onChange={(v) => set({ theme: v })}
                      options={[{ value: "", label: "All" }, ...d.clusters.map((c: any) => ({ value: c.theme, label: c.label }))]} />
                    <Select label="Polarity" value={f.polarity} onChange={(v) => set({ polarity: v })}
                      options={[{ value: "", label: "All" }, ...POL.map((p) => ({ value: String(p.v), label: p.k }))]} />
                    <Select label="Failure" value={f.failure} onChange={(v) => set({ failure: v })}
                      options={[{ value: "", label: "All" }, ...(failures.data?.modes ?? []).map((m: any) => ({ value: m.id, label: m.name }))]} />
                    <Input aria-label="Search reports" placeholder="Search topic/summary" defaultValue={f.q}
                      onKeyDown={(e) => { if (e.key === "Enter") set({ q: (e.target as HTMLInputElement).value }); }}
                      onBlur={(e) => e.target.value !== f.q && set({ q: e.target.value })} />
                  </div>
                  <Q q={fq} rows={6} isEmpty={(r) => !r.length}>
                    {(items) => (
                      <ul className="space-y-2 max-h-[720px] overflow-y-auto scroll-thin pr-1">
                        {items.map((r) => (
                          <li key={r.id} id={`fb-${r.id}`} ref={r.id === focus ? focusRef : undefined}
                            className={`border rounded-lg p-3 ${r.id === focus ? "border-accent ring-2 ring-accent/40 bg-accent-soft" : "border-line"}`}
                            style={{ borderLeft: `3px solid ${polColor(r.polarity)}` }}>
                            <div className="flex flex-wrap items-center gap-1.5 mb-1">
                              <Badge color={polColor(r.polarity)}>{r.sentiment ?? "unrated"}</Badge>
                              <Link to={`/competitors/${r.product_id}`} className="font-medium hover:underline">{pname(r.product_id)}</Link>
                              {r.platform && <Badge>{r.platform}{r.community ? ` · ${r.community}` : ""}</Badge>}
                              <span className="text-[11.5px] text-faint">{r.date ? fmtDate(r.date) : `date not visible · checked ${fmtDate(r.checked_at)}`}</span>
                              <SourceLink url={r.url} />
                            </div>
                            <div className="font-medium text-[13px]">{r.topic}</div>
                            <div className="text-dim text-[12.5px] mt-0.5">{r.summary}</div>
                            {(r.context || r.evidence) && <div className="text-faint text-[11.5px] mt-1">{[r.context, r.evidence, r.relationship].filter(Boolean).join(" ")}</div>}
                            <div className="flex flex-wrap gap-1 mt-1.5">
                              {r.themes?.map((t: string) => <button key={t} onClick={() => set({ theme: t })} className="text-[11px] px-1.5 rounded bg-panel2 hover:bg-line">#{t}</button>)}
                              {r.failure_modes?.map((t: string) => <Link key={t} to={`/failures#${t}`} className="text-[11px] px-1.5 rounded border border-red-500/40 text-red-500 hover:bg-red-500/10">failure: {t}</Link>)}
                            </div>
                          </li>
                        ))}
                      </ul>
                    )}
                  </Q>
                </Card>
                <div className="space-y-4">
                  <ItemList title="Switching behaviour" subtitle="Reports of users moving between products" items={d.switching} pname={pname} />
                  <ItemList title="Feature requests & unmet needs" subtitle="Requests and praised capabilities users ask for" items={d.requests} pname={pname} />
                </div>
              </div>
            </div>
          );
        }}
      </Q>
    </div>
  );
}

function ItemList({ title, subtitle, items, pname }: { title: string; subtitle: string; items: any[]; pname: (s: string) => string }) {
  return (
    <Card title={title} subtitle={subtitle}>
      {!items?.length ? <div className="text-dim text-[12.5px]">No reports tagged yet.</div> : (
        <ul className="space-y-2.5">
          {items.map((r) => (
            <li key={r.id} className="text-[12.5px]">
              <div className="flex flex-wrap items-center gap-1.5">
                <Link to={`?focus=${encodeURIComponent(r.id)}`} className="font-medium hover:underline">{r.topic}</Link>
              </div>
              <div className="text-dim">{r.summary}</div>
              <div className="flex flex-wrap gap-2 items-center mt-0.5 text-[11.5px] text-faint">
                <span>{pname(r.product_id)}</span>{r.sentiment && <span>· {r.sentiment}</span>}<SourceLink url={r.url} />
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
