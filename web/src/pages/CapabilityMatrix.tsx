import { Grid3X3 } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { SavedViews } from "../components/Actions";
import { buildSpread, bucketOf, bucketStyle, CapLegend, CapSpread, STATUS_SHORT } from "../components/CapStatus";
import { useEvidence } from "../components/Evidence";
import { useApi } from "../lib/api";
import { DOMAIN_LABEL, STATUS_META } from "../lib/format";
import { Card, Input, Note, PageHeader, Q, Select } from "../components/ui";

const rivals = (d: any) => (d.products as any[]).filter((p) => !p.is_self).length;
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
            <Card title="Capability adoption across profiled competitors" subtitle={`Status of each domain across ${rivals(d)} profiled products (DODDY's own row excluded). Click a domain to sort the matrix by it.`}>
              <div className="mb-4"><CapLegend /></div>
              <CapSpread rows={buildSpread(d.domains, d.adoption)} active={f.sortDomain}
                onPick={(dom) => setF({ ...f, sortDomain: f.sortDomain === dom ? "" : dom })} />
              <p className="mt-4 text-[11.5px] text-faint leading-relaxed">
                “Not stated” also holds products with no record for the domain; it does not mean they lack it.
              </p>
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
                  <thead><tr><th className="sticky left-0 z-[2] bg-panel2">Product</th>{d.domains.map((x: string) => (
                    <th key={x} className="text-center !normal-case min-w-[92px]" aria-sort={f.sortDomain === x ? "ascending" : undefined}>
                      <button type="button" onClick={() => setF({ ...f, sortDomain: f.sortDomain === x ? "" : x })} aria-pressed={f.sortDomain === x}
                        title={`Sort by ${DOMAIN_LABEL[x]}`} className={f.sortDomain === x ? "text-ink font-semibold" : "hover:text-ink"}>{DOMAIN_LABEL[x]}{f.sortDomain === x ? " ↓" : ""}</button>
                    </th>))}</tr></thead>
                  <tbody>
                    {rows.map((p: any) => (
                      <tr key={p.id}>
                        <td className="sticky left-0 bg-panel z-[1] whitespace-nowrap">
                          <Link to={`/competitors/${p.slug}`} className={"link-ink hover:underline " + (p.is_self ? "font-semibold" : "")}>{p.name}</Link>
                          <div className="text-[11px] text-faint">{p.region} · {p.group}</div>
                        </td>
                        {d.domains.map((dm: string) => {
                          const s = p.domains[dm];
                          const m = s ? STATUS_META[s] : null, bk = bucketOf(s);
                          return (
                            <td key={dm} className="text-center p-1">
                              <button onClick={() => ev({ kind: "capability", product: p.slug, domain: dm, title: p.name })}
                                aria-label={`${p.name}, ${DOMAIN_LABEL[dm]}: ${m?.label ?? "no record"}`} title={m?.label ?? "No record yet"}
                                className="w-full h-7 rounded-md text-[10.5px] font-medium hover:brightness-110" style={bucketStyle(bk)}>
                                {bk === "none" ? <span className="px-1 rounded-sm bg-panel">{STATUS_SHORT[s] ?? s}</span> : s ? STATUS_SHORT[s] ?? s : "—"}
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
            <div className="flex flex-wrap items-center justify-between gap-3">
              <CapLegend noRecord />
              <span className="text-[11.5px] text-faint num">{rows.length} of {d.products.length} products shown</span>
            </div>
            <Note>DODDY's own row uses PAEval-style domains only if profiled; DODDY's implementation status per capability lives in DODDY Engineering. “—” = no record yet; unknown is not unsupported. The word in each cell is the exact status.</Note>
          </div>
        )}
      </Q>
    </div>
  );
}
