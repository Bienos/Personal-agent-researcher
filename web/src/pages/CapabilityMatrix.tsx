import { Grid3X3 } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { SavedViews } from "../components/Actions";
import { Chart } from "../components/Chart";
import { useEvidence } from "../components/Evidence";
import { useApi } from "../lib/api";
import { DOMAIN_LABEL, STATUS_META } from "../lib/format";
import { Card, Input, Note, PageHeader, Q, Select } from "../components/ui";

const ORDER = ["verified", "documented", "partial", "limited", "planned", "stale", "unsupported", "undisclosed", "unknown"];

export default function CapabilityMatrix() {
  const q = useApi<any>("/api/capabilities");
  const ev = useEvidence();
  const [f, setF] = useState({ text: "", group: "", region: "", sortDomain: "", minStatus: "" });
  const rows = useMemo(() => {
    if (!q.data) return [];
    let ps = q.data.products.filter((p: any) =>
      (!f.text || p.name.toLowerCase().includes(f.text.toLowerCase())) && (!f.group || p.group === f.group) && (!f.region || p.region === f.region));
    const rank = (s?: string | null) => (s ? STATUS_META[s]?.rank ?? 9 : 10);
    if (f.minStatus) ps = ps.filter((p: any) => f.sortDomain ? rank(p.domains[f.sortDomain]) <= rank(f.minStatus) : true);
    if (f.sortDomain) ps = [...ps].sort((a: any, b: any) => rank(a.domains[f.sortDomain]) - rank(b.domains[f.sortDomain]));
    else ps = [...ps].sort((a: any, b: any) => (b.is_self ? 1 : 0) - (a.is_self ? 1 : 0) ||
      Object.values(b.domains).filter((s: any) => s === "verified" || s === "documented").length - Object.values(a.domains).filter((s: any) => s === "verified" || s === "documented").length);
    return ps;
  }, [q.data, f]);
  const opts = (k: string) => [{ value: "", label: "All" }, ...[...new Set((q.data?.products ?? []).map((p: any) => p[k]).filter(Boolean))].sort().map((v: any) => ({ value: v, label: v }))];
  return (
    <div>
      <PageHeader icon={<Grid3X3 size={18} />} title="Capability Matrix"
        subtitle="Documented and observed capabilities by domain. Coverage, not quality: 'documented' means the vendor says it exists. Click any cell for evidence." />
      <Q q={q} rows={10}>
        {(d) => (
          <div className="space-y-4">
            <Card title="Capability adoption across profiled competitors" subtitle="Share of products per status, by domain">
              <Chart height={300} ariaLabel="Stacked bar chart of capability status share per domain" option={{
                tooltip: { trigger: "axis", axisPointer: { type: "shadow" } }, legend: { bottom: 0 }, grid: { bottom: 40 },
                xAxis: { type: "category", data: d.domains.map((x: string) => DOMAIN_LABEL[x]), axisLabel: { interval: 0, rotate: 25, fontSize: 10 } },
                yAxis: { type: "value", name: "products" },
                series: ORDER.map((s) => ({ name: STATUS_META[s].label, type: "bar", stack: "s", itemStyle: { color: STATUS_META[s].color },
                  data: d.domains.map((dm: string) => d.adoption[dm]?.[s] ?? 0) })),
              }} />
            </Card>
            <Card pad={false}>
              <div className="flex flex-wrap gap-2 items-center p-3 border-b border-line">
                <Input placeholder="Filter products…" value={f.text} onChange={(e) => setF({ ...f, text: e.target.value })} aria-label="Filter products" className="w-52" />
                <Select label="Group" value={f.group} onChange={(v) => setF({ ...f, group: v })} options={opts("group")} />
                <Select label="Region" value={f.region} onChange={(v) => setF({ ...f, region: v })} options={opts("region")} />
                <Select label="Sort by domain" value={f.sortDomain} onChange={(v) => setF({ ...f, sortDomain: v })}
                  options={[{ value: "", label: "Breadth" }, ...d.domains.map((x: string) => ({ value: x, label: DOMAIN_LABEL[x] }))]} />
                <Select label="At least" value={f.minStatus} onChange={(v) => setF({ ...f, minStatus: v })}
                  options={[{ value: "", label: "Any status" }, ...ORDER.map((s) => ({ value: s, label: STATUS_META[s].label }))]} />
                <div className="ml-auto"><SavedViews workspace="capabilities" state={f} onLoad={(s) => setF(s as any)} /></div>
              </div>
              <div className="overflow-auto max-h-[70vh] scroll-thin">
                <table className="data">
                  <thead><tr><th className="sticky left-0 z-[2] bg-panel2">Product</th>{d.domains.map((x: string) => <th key={x} className="text-center !normal-case min-w-[92px]">{DOMAIN_LABEL[x]}</th>)}</tr></thead>
                  <tbody>
                    {rows.map((p: any) => (
                      <tr key={p.id}>
                        <td className="sticky left-0 bg-panel z-[1] whitespace-nowrap">
                          <Link to={`/competitors/${p.slug}`} className={p.is_self ? "font-semibold" : ""}>{p.name}</Link>
                          <div className="text-[11px] text-faint">{p.region} · {p.group}</div>
                        </td>
                        {d.domains.map((dm: string) => {
                          const s = p.domains[dm];
                          const m = s ? STATUS_META[s] : null;
                          return (
                            <td key={dm} className="text-center p-1">
                              <button onClick={() => ev({ kind: "capability", product: p.slug, domain: dm, title: p.name })}
                                aria-label={`${p.name}, ${DOMAIN_LABEL[dm]}: ${m?.label ?? "no record"}`} title={m?.label ?? "No record yet"}
                                className="w-full h-7 rounded-md text-[10.5px] font-medium border"
                                style={m ? { background: m.color + "26", borderColor: m.color + "66", color: m.color } : { borderColor: "var(--line)", color: "var(--faint)" }}>
                                {m ? m.label.split(" ")[0] : "—"}
                              </button>
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
            <Note>DODDY's own row uses PAEval-style domains only if profiled; DODDY's implementation status per capability lives in DODDY Engineering. "—" = no record yet; unknown is not unsupported.</Note>
          </div>
        )}
      </Q>
    </div>
  );
}
