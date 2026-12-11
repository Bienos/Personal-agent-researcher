import { ArrowUpDown, Users } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ExportButton, SavedViews } from "../components/Actions";
import { useApi } from "../lib/api";
import { DOMAIN_LABEL, fmtDate, REGION_LABEL, STATUS_META } from "../lib/format";
import { bucketOf, CapLegend, CapPip } from "../components/CapStatus";
import { CountBar } from "../components/viz";
import { Badge, Button, Card, Input, PageHeader, Q, Select } from "../components/ui";

type Sort = "name" | "breadth" | "evidence" | "events" | "feedback";
const DOMS = ["autonomy", "execution", "communication", "integrations", "memory", "interaction", "work", "transactions", "collaboration", "reliability", "privacy_security"];

export default function CompetitorExplorer() {
  const q = useApi<any[]>("/api/products");
  const [f, setF] = useState({ text: "", region: "", group: "", scored: "", sort: "evidence" as Sort, profiled: "1" });
  const [sel, setSel] = useState<string[]>([]);
  const nav = useNavigate();
  const data = useMemo(() => {
    const ps = (q.data ?? []).filter((p) =>
      (!f.text || (p.name + " " + p.vendor + " " + p.type).toLowerCase().includes(f.text.toLowerCase())) &&
      (!f.region || p.region === f.region) && (!f.group || p.group === f.group) &&
      (!f.scored || (f.scored === "1" ? Object.keys(p.scores).length > 0 : Object.keys(p.scores).length === 0)) &&
      (!f.profiled || String(Number(!!p.profiled)) === f.profiled));
    const breadth = (p: any) => Object.values(p.domains).filter((s) => s === "verified" || s === "documented").length;
    const key: Record<Sort, (p: any) => any> = { name: (p) => p.name.toLowerCase(), breadth, evidence: (p) => p.fact_count, events: (p) => p.events, feedback: (p) => p.feedback };
    return [...ps].sort((a, b) => (f.sort === "name" ? (key.name(a) < key.name(b) ? -1 : 1) : key[f.sort](b) - key[f.sort](a)));
  }, [q.data, f]);
  const opts = (k: string) => [{ value: "", label: "All" }, ...[...new Set((q.data ?? []).map((p) => p[k]).filter(Boolean))].sort().map((v) => ({ value: v, label: v }))];
  const maxOf = (k: "fact_count" | "events") => Math.max(1, ...(q.data ?? []).map((p) => Number(p[k]) || 0));
  const toggle = (slug: string) => setSel((s) => (s.includes(slug) ? s.filter((x) => x !== slug) : s.length >= 5 ? s : [...s, slug]));
  return (
    <div>
      <PageHeader icon={<Users size={18} />} title="Competitor Explorer"
        subtitle="Living profiles for every tracked personal agent: positioning, pricing, capability coverage, evidence, scores, history and user feedback."
        actions={<><ExportButton dataset="products" /><Button variant="primary" disabled={sel.length < 2} onClick={() => nav(`/competitors/${sel[0]}?compare=${sel.join(",")}`)}>Compare {sel.length || ""}</Button></>} />
      <Card pad={false}>
        <div className="flex flex-wrap gap-2 items-center p-3 border-b border-line">
          <Input placeholder="Filter by name, vendor, type…" value={f.text} onChange={(e) => setF({ ...f, text: e.target.value })} aria-label="Filter products" className="w-64" />
          <Select label="Region" value={f.region} onChange={(v) => setF({ ...f, region: v })} options={opts("region")} />
          <Select label="Group" value={f.group} onChange={(v) => setF({ ...f, group: v })} options={opts("group")} />
          <Select label="Scored" value={f.scored} onChange={(v) => setF({ ...f, scored: v })} options={[{ value: "", label: "Any" }, { value: "1", label: "Has independent score" }, { value: "0", label: "No score" }]} />
          <Select label="Profiled" value={f.profiled} onChange={(v) => setF({ ...f, profiled: v })} options={[{ value: "", label: "All" }, { value: "1", label: "Profiled" }, { value: "0", label: "Score only" }]} />
          <Select label={<ArrowUpDown size={12} />} value={f.sort} onChange={(v) => setF({ ...f, sort: v as Sort })}
            options={[{ value: "evidence", label: "Most evidence" }, { value: "breadth", label: "Capability breadth" }, { value: "events", label: "Most events" }, { value: "feedback", label: "Most feedback" }, { value: "name", label: "Name" }]} />
          <div className="ml-auto"><SavedViews workspace="competitors" state={f} onLoad={(s) => setF(s as any)} /></div>
        </div>
        <Q q={q} rows={10}>
          {() => (
            <>
            <div className="overflow-x-auto max-h-[70vh] scroll-thin">
              <table className="data">
                <thead>
                  <tr>
                    <th className="w-8"><span className="sr-only">Select</span></th><th>Product</th><th>Type</th><th>Region</th>
                    <th title="Capability domains: documented/verified">Capability coverage</th><th>Independent scores</th><th className="text-right">Records</th>
                    <th className="text-right">Events</th><th className="text-right">Reports (−)</th><th>Last event</th>
                  </tr>
                </thead>
                <tbody>
                  {data.map((p) => (
                    <tr key={p.id} className={p.is_self ? "bg-accent-soft/40" : ""}>
                      <td><input type="checkbox" aria-label={`Select ${p.name} for comparison`} checked={sel.includes(p.slug)} onChange={() => toggle(p.slug)} /></td>
                      <td className="min-w-[150px]">
                        <Link to={`/competitors/${p.slug}`} className="font-medium link-ink hover:underline">{p.name}</Link>
                        {p.is_self && <Badge className="ml-1.5" color="#0284c7">us</Badge>}
                        <div className="text-[11.5px] text-faint">{p.vendor}</div>
                      </td>
                      <td className="text-[12px] text-dim max-w-[150px]">{p.type}</td>
                      <td title={REGION_LABEL[p.region] ?? p.region}>{p.region}</td>
                      <td>
                        <div className="flex items-center gap-2">
                          <div className="flex gap-[2px]" role="img" aria-label={`${DOMS.filter((d) => bucketOf(p.domains[d]) === "doc").length} of ${DOMS.length} domains documented or verified`}>
                            {DOMS.map((d) => {
                              const s = p.domains[d] ?? null;
                              return <CapPip key={d} status={s} title={`${DOMAIN_LABEL[d]}: ${s ? STATUS_META[s]?.label ?? s : "no record"}`} />;
                            })}
                          </div>
                          <span className="num text-[11.5px] text-dim" title="domains documented or verified, of the 11 shown">{DOMS.filter((d) => bucketOf(p.domains[d]) === "doc").length}/{DOMS.length}</span>
                        </div>
                      </td>
                      <td className="text-[12px]">
                        {Object.entries(p.scores).map(([k, v]: any) => <div key={k} className="whitespace-nowrap"><span className="text-faint">{k}:</span> <span className="num">{v.display}</span></div>)}
                      </td>
                      <td><CountBar v={p.fact_count} max={maxOf("fact_count")} label="records" /></td>
                      <td><CountBar v={p.events} max={maxOf("events")} label="dated events" /></td>
                      <td className="text-right num">{p.feedback ? `${p.feedback} (${p.feedback_negative})` : "—"}</td>
                      <td className="text-[12px] whitespace-nowrap">{fmtDate(p.last_event)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="p-3 space-y-2">
              <CapLegend noRecord />
              <div className="text-[11.5px] text-faint">{data.length} products shown. Each square is one of the 11 capability domains; hover for the exact status. A hatched square is a gap in the profile and an empty one means no record: unknown is not unsupported. Bars are scaled to the largest value among all products. Select 2–5 products to compare.</div>
            </div>
            </>
          )}
        </Q>
      </Card>
    </div>
  );
}
