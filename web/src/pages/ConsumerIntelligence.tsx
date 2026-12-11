import { AlertTriangle, MessagesSquare, X } from "lucide-react";
import { useEffect, useRef } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ExportButton } from "../components/Actions";
import { Badge, Button, Card, Input, PageHeader, Q, Select, SourceLink } from "../components/ui";
import { Dot, Fig, Hero, POLARITY_TOKEN, PolarityBars, PolarityLegend } from "../components/viz";
import { qs, useApi } from "../lib/api";
import { fmtDate } from "../lib/format";
import { useProducts } from "./a/ProductPicker";
import { VoiceClusters } from "./ops/Voice";

const POL = [{ k: "negative", v: -1 }, { k: "mixed", v: 0 }, { k: "positive", v: 1 }] as const;
const polToken = (p: number | null | undefined) => (p === -1 ? POLARITY_TOKEN.negative : p === 1 ? POLARITY_TOKEN.positive : POLARITY_TOKEN.mixed);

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
          const clusters = [...d.clusters].sort((a: any, b: any) => b.total - a.total);
          const prods = Object.entries(d.by_product as Record<string, any>).map(([k, v]) => ({ k, ...v, total: (v.negative ?? 0) + (v.mixed ?? 0) + (v.positive ?? 0) }))
            .sort((a, b) => b.total - a.total);
          const platforms = Object.entries(d.platforms as Record<string, number>).filter(([k]) => k !== "null");
          return (
            <div className="space-y-4">
              <div className="flex flex-wrap items-end gap-x-12 gap-y-6" data-testid="consumer-kpis">
                <Hero value={d.reports}>selected reports<div className="text-[12px] text-faint">collected by hand, not a sample</div></Hero>
                <div className="grid grid-cols-3 gap-x-8 gap-y-5 flex-1 min-w-[260px]">
                  <Fig n={Object.keys(d.by_product).length} label="products covered" />
                  <Fig n={d.clusters.length} label="themes" />
                  <Fig n={platforms.length} label="platforms" hint={platforms.map(([k, v]) => `${k} ${v}`).join(" · ")} />
                </div>
              </div>
              <div className="grid xl:grid-cols-2 gap-4">
                <Card title="Theme clusters" subtitle="Reports per theme, split by polarity. Click a row to filter the report list.">
                  <div className="mb-3"><PolarityLegend /></div>
                  <PolarityBars rows={clusters.map((c: any) => ({ key: c.theme, label: c.label, negative: c.negative ?? 0, mixed: c.mixed ?? 0, positive: c.positive ?? 0 }))}
                    active={f.theme} onPick={(k) => set({ theme: f.theme === k ? "" : k, focus: "" } as any)} />
                </Card>
                <Card title="Product sentiment" subtitle="Selected reports per product, split by polarity. Click a row to filter.">
                  <div className="mb-3"><PolarityLegend /></div>
                  <PolarityBars rows={prods.map((p) => ({ key: p.k, label: pname(p.k), negative: p.negative ?? 0, mixed: p.mixed ?? 0, positive: p.positive ?? 0 }))}
                    active={f.product} onPick={(k) => set({ product: f.product === k ? "" : k } as any)} />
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
                            style={{ borderLeft: `3px solid ${polToken(r.polarity)}` }}>
                            <div className="flex flex-wrap items-center gap-1.5 mb-1">
                              <span className="inline-flex items-center gap-1.5 text-[12px] font-medium"><Dot color={polToken(r.polarity)} />{r.sentiment ?? "unrated"}</span>
                              <Link to={`/competitors/${r.product_id}`} className="font-medium link-ink hover:underline">{pname(r.product_id)}</Link>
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
