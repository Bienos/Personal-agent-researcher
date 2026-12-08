import { Boxes, ExternalLink, FileText, Layers, ShieldAlert } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Chart } from "../components/Chart";
import { useEvidence } from "../components/Evidence";
import { Badge, Button, Card, Input, Note, PageHeader, Q, Select, SourceLink, Stat } from "../components/ui";
import { useApi } from "../lib/api";
import { fmtDate, PALETTE } from "../lib/format";
import { groupBy, KV, SectionTitle } from "./b/common";

type Pattern = {
  id: string; area: string; name: string; summary: string; pros: string[]; cons: string[]; failure_modes: string[];
  query: string; maturity: string; source: string;
  evidence: { id: string; kind: string; title: string; url?: string; published?: string }[];
  doddy_components: { id: string; component: string }[];
};
type Component = { id: string; component: string; description: string; paths: string[]; tech: string[] };

export default function ArchitectureIntelligence() {
  const arch = useApi<{ patterns: Pattern[]; note: string }>("/api/architecture");
  const doddy = useApi<any>("/api/doddy");
  const failures = useApi<any>("/api/failures");
  const [area, setArea] = useState("");
  const [text, setText] = useState("");
  const [selComp, setSelComp] = useState<string | null>(null);
  const ev = useEvidence();

  const fmName = useMemo(() => {
    const m: Record<string, string> = {};
    for (const f of failures.data?.modes ?? []) m[f.id] = f.name;
    return m;
  }, [failures.data]);
  const components: Component[] = doddy.data?.inventory?.architecture ?? [];
  const compById = useMemo(() => Object.fromEntries(components.map((c) => [c.id, c])), [components]);

  return (
    <div>
      <PageHeader icon={<Layers size={18} />} title="Architecture Intelligence"
        subtitle="Engineering patterns for personal agents, the failure modes they address, retrieved research evidence and where they touch DODDY's own components." />
      <div className="mb-4">
        <Note>
          <ShieldAlert size={12} className="inline mr-1 -mt-0.5" />
          {arch.data?.note ?? "Pattern descriptions are an analyst catalogue of general engineering approaches."} Patterns describe
          public, general approaches — they are <b>not</b> claims about how any specific competitor is built internally.
        </Note>
      </div>

      <Q q={arch} rows={8} isEmpty={(d) => !d.patterns.length} empty={<Card><Note>No architecture patterns available.</Note></Card>}>
        {(d) => {
          const areas = [...new Set(d.patterns.map((p) => p.area))].sort();
          const t = text.toLowerCase();
          const filtered = d.patterns.filter((p) => (!area || p.area === area) &&
            (!t || `${p.name} ${p.summary} ${p.pros.join(" ")} ${p.cons.join(" ")}`.toLowerCase().includes(t)) &&
            (!selComp || p.doddy_components.some((c) => c.id === selComp)));
          const groups = groupBy(filtered, (p) => p.area);
          const evidenceCount = new Set(d.patterns.flatMap((p) => p.evidence.map((e) => e.id))).size;
          const fmCovered = new Set(d.patterns.flatMap((p) => p.failure_modes)).size;
          return (
            <div className="space-y-4">
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                <Stat label="Patterns" value={d.patterns.length} hint={`${areas.length} areas`} />
                <Stat label="Evidence documents" value={evidenceCount} hint="retrieved from knowledge base" />
                <Stat label="Failure modes addressed" value={fmCovered} hint={failures.data ? `of ${failures.data.modes.length} in taxonomy` : undefined} />
                <Stat label="DODDY components" value={components.length || "—"} hint={doddy.data?.commit ? `commit ${doddy.data.commit.slice(0, 8)}` : "inventory unavailable"} />
              </div>

              <Card title={<span className="flex items-center gap-2"><Boxes size={14} />DODDY component map</span>}
                subtitle="DODDY components from the repository inventory (outer ring) linked to catalogue patterns that reference them (inner ring). Click a component to filter patterns."
                actions={selComp && <Button size="sm" onClick={() => setSelComp(null)}>Clear component filter</Button>}>
                <Q q={doddy} rows={5} isEmpty={(x) => !x?.inventory?.architecture?.length}
                  empty={<Note>DODDY inventory not available — run the doddy_ingest job from Research Ops.</Note>}>
                  {() => (
                    <div className="grid lg:grid-cols-3 gap-4">
                      <div className="lg:col-span-2">
                        <ComponentGraph components={components} patterns={d.patterns} selected={selComp} onSelect={setSelComp} />
                      </div>
                      <div className="text-[12.5px]">
                        {selComp && compById[selComp] ? (
                          <ComponentDetail c={compById[selComp]} patterns={d.patterns.filter((p) => p.doddy_components.some((x) => x.id === selComp))} />
                        ) : (
                          <div className="space-y-1 max-h-[420px] overflow-y-auto scroll-thin">
                            <SectionTitle>Components ({components.length})</SectionTitle>
                            {components.map((c) => {
                              const n = d.patterns.filter((p) => p.doddy_components.some((x) => x.id === c.id)).length;
                              return (
                                <button key={c.id} onClick={() => setSelComp(c.id)}
                                  className="w-full text-left flex items-center justify-between gap-2 px-2 py-1 rounded hover:bg-panel2">
                                  <span className="truncate">{c.component}</span>
                                  <span className="num text-faint text-[11px]">{n} pattern{n === 1 ? "" : "s"}</span>
                                </button>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                </Q>
              </Card>

              <div className="flex flex-wrap items-center gap-2">
                <Select label="Area" value={area} onChange={setArea} options={[{ value: "", label: "All areas" }, ...areas.map((a) => ({ value: a, label: a }))]} />
                <Input aria-label="Filter patterns" placeholder="Filter patterns…" value={text} onChange={(e) => setText(e.target.value)} className="w-64" />
                {selComp && <Badge color={PALETTE[0]}>component: {compById[selComp]?.component ?? selComp}</Badge>}
                <span className="text-faint text-[12px]">{filtered.length} of {d.patterns.length} patterns</span>
              </div>

              {Object.keys(groups).length === 0 && <Card><Note>No patterns match the current filters.</Note></Card>}
              {Object.entries(groups).sort().map(([a, ps]) => (
                <section key={a}>
                  <h2 className="text-[12px] uppercase tracking-wide text-faint mb-2">{a} · {ps.length}</h2>
                  <div className="grid lg:grid-cols-2 gap-3">
                    {ps.map((p) => (
                      <PatternCard key={p.id} p={p} fmName={fmName} compById={compById}
                        onEvidence={() => ev({
                          kind: "custom", title: `Evidence · ${p.name}`,
                          body: <EvidenceList p={p} />,
                        })} />
                    ))}
                  </div>
                </section>
              ))}
            </div>
          );
        }}
      </Q>
    </div>
  );
}

function PatternCard({ p, fmName, compById, onEvidence }: { p: Pattern; fmName: Record<string, string>; compById: Record<string, Component>; onEvidence: () => void }) {
  return (
    <Card title={p.name} subtitle={<span>maturity: <span className="text-dim">{p.maturity}</span> · source: {p.source}</span>}
      actions={<Button size="sm" onClick={onEvidence}><FileText size={12} />Evidence ({p.evidence.length})</Button>}>
      <p className="text-[13px] mb-3">{p.summary}</p>
      <div className="grid sm:grid-cols-2 gap-3 mb-3">
        <div>
          <SectionTitle>Pros</SectionTitle>
          <ul className="space-y-0.5 text-[12.5px]">{p.pros.map((x) => <li key={x} className="flex gap-1.5"><span className="text-emerald-500">+</span>{x}</li>)}</ul>
        </div>
        <div>
          <SectionTitle>Cons</SectionTitle>
          <ul className="space-y-0.5 text-[12.5px]">{p.cons.map((x) => <li key={x} className="flex gap-1.5"><span className="text-red-500">−</span>{x}</li>)}</ul>
        </div>
      </div>
      <div className="mb-2">
        <SectionTitle>Failure modes addressed</SectionTitle>
        <div className="flex flex-wrap gap-1">
          {p.failure_modes.map((f) => (
            <Link key={f} to={`/failures#${f}`} className="no-underline"><Badge color="#d97706">{fmName[f] ?? f.replace(/_/g, " ")}</Badge></Link>
          ))}
        </div>
      </div>
      <div className="mb-2">
        <SectionTitle>Related DODDY components</SectionTitle>
        <div className="flex flex-wrap gap-1">
          {p.doddy_components.length === 0 && <span className="text-faint text-[12px]">none mapped</span>}
          {p.doddy_components.map((c) => (
            <Link key={c.id} to="/doddy" className="no-underline" title={compById[c.id]?.description}><Badge color="#0284c7">{c.component}</Badge></Link>
          ))}
        </div>
      </div>
      <div>
        <SectionTitle>Top evidence</SectionTitle>
        <ul className="space-y-1">
          {p.evidence.slice(0, 3).map((e) => (
            <li key={e.id} className="text-[12px] flex flex-wrap items-baseline gap-1.5">
              <Badge>{e.kind}</Badge>
              <Link to={`/library?doc=${encodeURIComponent(e.id)}`} className="hover:underline">{e.title}</Link>
              <span className="text-faint">{fmtDate(e.published)}</span>
            </li>
          ))}
          {p.evidence.length === 0 && <li className="text-faint text-[12px]">No documents retrieved for query “{p.query}”.</li>}
        </ul>
      </div>
    </Card>
  );
}

function EvidenceList({ p }: { p: Pattern }) {
  return (
    <div className="space-y-3">
      <Note>Retrieved from the knowledge base with the query “{p.query}”. Retrieval relevance is not a claim that the paper validates the pattern.</Note>
      {p.evidence.map((e) => (
        <div key={e.id} className="border border-line rounded-lg p-3">
          <div className="flex flex-wrap items-center gap-1.5 mb-1"><Badge>{e.kind}</Badge><span className="text-faint text-[11.5px]">{fmtDate(e.published)}</span></div>
          <div className="font-medium text-[13px]">{e.title}</div>
          <div className="flex gap-3 mt-1 text-[12px]">
            <Link to={`/library?doc=${encodeURIComponent(e.id)}`}>Open in library</Link>
            <SourceLink url={e.url} />
          </div>
        </div>
      ))}
      {p.evidence.length === 0 && <div className="text-dim">No evidence documents retrieved.</div>}
    </div>
  );
}

function ComponentDetail({ c, patterns }: { c: Component; patterns: Pattern[] }) {
  return (
    <div className="space-y-2">
      <div className="font-semibold text-[13.5px]">{c.component}</div>
      <p className="text-dim">{c.description}</p>
      <KV k="Tech"><div className="flex flex-wrap gap-1">{c.tech.map((t) => <Badge key={t}>{t}</Badge>)}</div></KV>
      <KV k="Paths"><ul className="num text-[11.5px] space-y-0.5">{c.paths.map((p) => <li key={p} className="break-all">{p}</li>)}</ul></KV>
      <KV k="Patterns">{patterns.length ? patterns.map((p) => p.name).join(" · ") : <span className="text-faint">none in catalogue</span>}</KV>
      <Link to="/doddy" className="inline-flex items-center gap-1 text-[12px]">DODDY Engineering <ExternalLink size={11} /></Link>
    </div>
  );
}

function ComponentGraph({ components, patterns, selected, onSelect }: { components: Component[]; patterns: Pattern[]; selected: string | null; onSelect: (id: string | null) => void }) {
  const option = useMemo(() => {
    const areas = [...new Set(patterns.map((p) => p.area))].sort();
    const compIds = new Set(components.map((c) => c.id));
    const nodes: any[] = [
      ...components.map((c) => {
        const deg = patterns.filter((p) => p.doddy_components.some((x) => x.id === c.id)).length;
        return {
          id: `c:${c.id}`, name: c.component, category: 0, symbolSize: 12 + deg * 3, value: deg,
          itemStyle: selected === c.id ? { borderColor: "#f59e0b", borderWidth: 3 } : undefined,
          label: { show: true, fontSize: 10 },
          tooltip: { formatter: `<b>${esc(c.component)}</b><br/>${esc(c.description.slice(0, 180))}…<br/>${deg} linked patterns` },
        };
      }),
      ...patterns.map((p) => ({
        id: `p:${p.id}`, name: p.name, category: 1 + areas.indexOf(p.area), symbol: "diamond", symbolSize: 10,
        label: { show: false }, tooltip: { formatter: `<b>${esc(p.name)}</b><br/>area: ${esc(p.area)}` },
      })),
    ];
    const links = patterns.flatMap((p) => p.doddy_components.filter((c) => compIds.has(c.id)).map((c) => ({ source: `p:${p.id}`, target: `c:${c.id}` })));
    return {
      tooltip: {},
      legend: { data: ["DODDY component", ...areas.map((a) => `pattern · ${a}`)], top: 0, itemWidth: 10, itemHeight: 8 },
      series: [{
        type: "graph", layout: "circular", circular: { rotateLabel: true }, top: 70, bottom: 40, left: 90, right: 90, roam: true, draggable: false,
        data: nodes, links,
        categories: [{ name: "DODDY component", itemStyle: { color: PALETTE[0] } }, ...areas.map((a, i) => ({ name: `pattern · ${a}`, itemStyle: { color: PALETTE[(i + 1) % PALETTE.length] } }))],
        lineStyle: { color: "source", opacity: 0.35, curveness: 0.25 },
        emphasis: { focus: "adjacency", lineStyle: { width: 2, opacity: 0.9 } },
        label: { position: "right", color: "inherit" },
      }],
    };
  }, [components, patterns, selected]);
  return (
    <Chart option={option} height={440} ariaLabel="Graph linking DODDY components to architecture patterns"
      onEvents={{ click: (e: any) => { if (e.dataType === "node" && String(e.data.id).startsWith("c:")) { const id = e.data.id.slice(2); onSelect(selected === id ? null : id); } } }} />
  );
}

function esc(s: string) {
  return s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c] as string));
}
