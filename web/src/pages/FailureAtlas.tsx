import { Bug, ChevronDown, ChevronRight, FlaskConical } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { Chart } from "../components/Chart";
import { Badge, Bar, Card, Note, PageHeader, Q, SourceLink, Stat } from "../components/ui";
import { useApi } from "../lib/api";
import { useProducts } from "./a/ProductPicker";

export default function FailureAtlas() {
  const q = useApi<any>("/api/failures");
  const { bySlug } = useProducts();
  const loc = useLocation();
  const [open, setOpen] = useState<Record<string, boolean>>({});
  useEffect(() => {
    const id = loc.hash.slice(1);
    if (!id) return;
    setOpen((o) => ({ ...o, [id]: true }));
    setTimeout(() => document.getElementById(`fm-${id}`)?.scrollIntoView({ behavior: "smooth", block: "start" }), 150);
  }, [loc.hash, q.data]);
  const pname = (s: string) => bySlug[s]?.name ?? s;

  return (
    <div>
      <PageHeader icon={<Bug size={18} />} title="Failure Atlas"
        subtitle="Failure modes of personal agents ranked by selected user reports, with root causes, mitigations and regression tests. Counts reflect collected reports, not failure rates." />
      <Q q={q} rows={10} isEmpty={(d) => !d.modes.length}>
        {(d) => {
          const modes = [...d.modes].sort((a: any, b: any) => b.reports - a.reports);
          const max = Math.max(1, ...modes.map((m: any) => m.reports));
          const total = modes.reduce((s: number, m: any) => s + m.reports, 0);
          const lab = modes.reduce((s: number, m: any) => s + (m.lab_observations ?? 0), 0);
          const chartRows = [...modes].reverse();
          return (
            <div className="space-y-4">
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                <Stat label="Failure modes" value={modes.length} hint={`taxonomy ${d.taxonomy_version}`} />
                <Stat label="Report tags" value={total} hint="a report can carry several modes" />
                <Stat label="Modes with reports" value={modes.filter((m: any) => m.reports > 0).length} />
                <Stat label="Lab observations" value={lab} hint={lab ? "from Evaluation Lab runs" : "no lab runs recorded yet"} tone={lab ? undefined : "warn"} />
              </div>
              <div className="grid xl:grid-cols-5 gap-4">
                <Card className="xl:col-span-2" title="Reports per failure mode" subtitle="Click a bar to expand the mode">
                  <Chart height={Math.max(300, modes.length * 22 + 30)} ariaLabel="Bar chart of failure modes by number of reports"
                    option={{
                      tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
                      grid: { left: 8, right: 30, top: 30, bottom: 8, containLabel: true },
                      xAxis: { type: "value", minInterval: 1 },
                      yAxis: { type: "category", data: chartRows.map((m: any) => m.name), axisLabel: { fontSize: 10.5, width: 150, overflow: "truncate" } },
                      series: [
                        { name: "user reports", type: "bar", barMaxWidth: 14, data: chartRows.map((m: any) => m.reports), itemStyle: { color: "#f87171", borderRadius: [0, 3, 3, 0] }, label: { show: true, position: "right", fontSize: 10, textBorderWidth: 0 } },
                        { name: "lab observations", type: "bar", barMaxWidth: 14, data: chartRows.map((m: any) => m.lab_observations ?? 0), itemStyle: { color: "#38bdf8" } },
                      ],
                    }}
                    onEvents={{ click: (p: any) => { const m = chartRows[p.dataIndex]; if (m) { setOpen((o) => ({ ...o, [m.id]: true })); document.getElementById(`fm-${m.id}`)?.scrollIntoView({ behavior: "smooth" }); } } }} />
                </Card>
                <div className="xl:col-span-3 space-y-2">
                  {modes.map((m: any, i: number) => {
                    const isOpen = !!open[m.id];
                    const prods = Object.entries(m.products as Record<string, number>).sort((a, b) => b[1] - a[1]);
                    return (
                      <section key={m.id} id={`fm-${m.id}`} className="bg-panel border border-line rounded-xl scroll-mt-4">
                        <button type="button" aria-expanded={isOpen} onClick={() => setOpen({ ...open, [m.id]: !isOpen })}
                          className="w-full grid grid-cols-[1.5rem_minmax(0,1fr)_6rem_3rem] items-center gap-2 px-3 py-2.5 text-left hover:bg-panel2 rounded-xl">
                          {isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                          <span className="min-w-0"><span className="num text-faint mr-2">{i + 1}</span><span className="font-medium">{m.name}</span>
                            <span className="text-faint text-[11.5px] ml-2 hidden sm:inline">{prods.length} products</span></span>
                          <Bar value={m.reports} max={max} color="#f87171" />
                          <span className="num text-right">{m.reports}</span>
                        </button>
                        {isOpen && (
                          <div className="px-4 pb-4 pt-1 grid md:grid-cols-3 gap-4 text-[12.5px]">
                            <Col title="Root causes" items={m.root_causes} />
                            <Col title="Mitigations" items={m.mitigations} />
                            <Col title="Regression tests" items={m.regression_tests} />
                            <div className="md:col-span-3">
                              <h4 className="text-[11px] uppercase tracking-wide text-faint mb-1">Products affected (reports)</h4>
                              <div className="flex flex-wrap gap-1.5">
                                {prods.length ? prods.map(([s, n]) => <Link key={s} to={`/consumers?product=${s}&failure=${m.id}`}><Badge>{pname(s)} · {n}</Badge></Link>) : <span className="text-dim">none reported</span>}
                              </div>
                            </div>
                            <div className="md:col-span-3">
                              <h4 className="text-[11px] uppercase tracking-wide text-faint mb-1 flex items-center gap-2">Example reports
                                <Link to={`/consumers?failure=${m.id}`} className="normal-case text-accent hover:underline">all {m.reports} →</Link></h4>
                              {m.examples?.length ? (
                                <ul className="space-y-1.5">
                                  {m.examples.map((e: any) => (
                                    <li key={e.id} className="border-l-2 border-line pl-2">
                                      <div className="flex flex-wrap gap-2 items-center"><Link to={`/consumers?focus=${encodeURIComponent(e.id)}`} className="font-medium hover:underline">{e.topic}</Link>
                                        <span className="text-faint text-[11.5px]">{pname(e.product_id)} · {e.sentiment}</span><SourceLink url={e.url} /></div>
                                      <div className="text-dim">{e.summary}</div>
                                    </li>
                                  ))}
                                </ul>
                              ) : <span className="text-dim">No example reports.</span>}
                            </div>
                            <div className="md:col-span-3 flex items-center gap-2 text-[12px] text-dim">
                              <FlaskConical size={13} /> Lab observations: <b className="num">{m.lab_observations ?? 0}</b>
                              <Link to="/benchmarks" className="text-accent hover:underline">record a lab run →</Link>
                            </div>
                          </div>
                        )}
                      </section>
                    );
                  })}
                  <Note>Root causes, mitigations and regression tests come from the failure taxonomy (engineering guidance), not from vendor disclosures. Report counts come from manually selected public reports.</Note>
                </div>
              </div>
            </div>
          );
        }}
      </Q>
    </div>
  );
}

function Col({ title, items }: { title: string; items?: string[] }) {
  return (
    <div>
      <h4 className="text-[11px] uppercase tracking-wide text-faint mb-1">{title}</h4>
      {items?.length ? <ul className="list-disc pl-4 space-y-0.5">{items.map((x) => <li key={x}>{x}</li>)}</ul> : <span className="text-dim">—</span>}
    </div>
  );
}
