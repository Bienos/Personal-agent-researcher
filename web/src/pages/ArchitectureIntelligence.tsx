import { Boxes, ExternalLink, FileText, Layers, ShieldAlert, X } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useEvidence } from "../components/Evidence";
import { Badge, Button, Card, Input, Note, PageHeader, Q, Select, SourceLink } from "../components/ui";
import { Fig, Hero, PickBars } from "../components/viz";
import { useApi } from "../lib/api";
import { fmtDate } from "../lib/format";
import { groupBy, KV, SectionTitle } from "./b/common";

type Pattern = {
  id: string; area: string; name: string; summary: string; pros: string[]; cons: string[]; failure_modes: string[];
  query: string; maturity: string; source: string;
  evidence: { id: string; kind: string; title: string; url?: string; published?: string }[];
  doddy_components: { id: string; component: string }[];
};
type Component = { id: string; component: string; description: string; paths: string[]; tech: string[] };

const byCountThenName = (a: { value: number; label: string }, b: { value: number; label: string }) => b.value - a.value || a.label.localeCompare(b.label);

export default function ArchitectureIntelligence() {
  const arch = useApi<{ patterns: Pattern[]; note: string }>("/api/architecture");
  const doddy = useApi<any>("/api/doddy");
  const failures = useApi<any>("/api/failures");
  const [area, setArea] = useState("");
  const [text, setText] = useState("");
  const [selComp, setSelComp] = useState<string | null>(null);
  const [fm, setFm] = useState("");
  const ev = useEvidence();

  const fmName = useMemo(() => {
    const m: Record<string, string> = {};
    for (const f of failures.data?.modes ?? []) m[f.id] = f.name;
    return m;
  }, [failures.data]);
  const components: Component[] = doddy.data?.inventory?.architecture ?? [];
  const compById = useMemo(() => Object.fromEntries(components.map((c) => [c.id, c])), [components]);
  const nameOf = (id: string) => fmName[id] ?? id.replace(/_/g, " ");
  const anyFilter = !!(area || text || selComp || fm);
  const clearAll = () => { setArea(""); setText(""); setSelComp(null); setFm(""); };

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
            (!selComp || p.doddy_components.some((c) => c.id === selComp)) &&
            (!fm || p.failure_modes.includes(fm)));
          const groups = groupBy(filtered, (p) => p.area);
          const evidenceCount = new Set(d.patterns.flatMap((p) => p.evidence.map((e) => e.id))).size;
          const fmCovered = new Set(d.patterns.flatMap((p) => p.failure_modes)).size;

          // everything below is counted from the catalogue itself
          const areaRows = areas.map((a) => ({ key: a, label: a, value: d.patterns.filter((p) => p.area === a).length })).sort(byCountThenName);
          const fmCount: Record<string, number> = {};
          for (const p of d.patterns) for (const f of new Set(p.failure_modes)) fmCount[f] = (fmCount[f] ?? 0) + 1;
          const taxonomy: string[] = (failures.data?.modes ?? []).map((m: any) => m.id);
          const fmRows = [...new Set([...taxonomy, ...Object.keys(fmCount)])].map((id) => ({ key: id, label: nameOf(id), value: fmCount[id] ?? 0 })).sort(byCountThenName);
          const fmAddressed = fmRows.filter((r) => r.value > 0);
          const fmOpen = fmRows.filter((r) => r.value === 0);
          const compRows = components.map((c) => ({ key: c.id, label: c.component, value: d.patterns.filter((p) => p.doddy_components.some((x) => x.id === c.id)).length })).sort(byCountThenName);
          const compLinked = compRows.filter((r) => r.value > 0);
          const compOpen = compRows.filter((r) => r.value === 0);
          return (
            <div className="space-y-4">
              <div className="flex flex-wrap items-end gap-x-12 gap-y-6" data-testid="arch-kpis">
                <Hero value={d.patterns.length}>patterns<div className="text-[12px] text-faint">across {areas.length} {areas.length === 1 ? "area" : "areas"}, written by an analyst</div></Hero>
                <div className="grid grid-cols-3 gap-x-8 gap-y-5 flex-1 min-w-[260px]">
                  <Fig n={evidenceCount} label="evidence documents" hint="retrieved from the knowledge base" />
                  <Fig n={fmCovered} label="failure modes addressed" hint={failures.data ? `of ${taxonomy.length} in the taxonomy` : undefined} />
                  <Fig n={components.length || "—"} label="DODDY components"
                    hint={components.length ? `${compOpen.length} with no pattern${doddy.data?.commit ? ` · commit ${doddy.data.commit.slice(0, 8)}` : ""}` : "inventory unavailable"} />
                </div>
              </div>

              <div className="grid xl:grid-cols-2 gap-4 items-start">
                <Card title="Patterns by area" subtitle="How many catalogue patterns each area holds. Click a bar to filter the patterns below.">
                  <div data-testid="arch-areas"><PickBars wide="9rem" items={areaRows} active={area} onPick={(k) => setArea(area === k ? "" : k)} /></div>
                </Card>
                <Card title="Failure modes addressed" subtitle="How many patterns address each mode of the failure taxonomy. Click a bar to filter.">
                  {failures.data ? (
                    <div data-testid="arch-failure-modes">
                      <PickBars wide="15rem" items={fmAddressed} active={fm} onPick={(k) => setFm(fm === k ? "" : k)} />
                      {fmOpen.length > 0 && (
                        <>
                          <div className="mt-3 pt-3 border-t border-dashed border-line text-[11.5px] text-faint mb-1">
                            No pattern in the catalogue · {fmOpen.length} {fmOpen.length === 1 ? "mode" : "modes"}. A gap in the catalogue, not a statement that nothing helps.
                          </div>
                          <PickBars wide="15rem" items={fmOpen} active={fm} onPick={(k) => setFm(fm === k ? "" : k)} />
                        </>
                      )}
                    </div>
                  ) : <Note>The failure taxonomy is loading.</Note>}
                </Card>
              </div>

              <Card title={<span className="flex items-center gap-2"><Boxes size={14} />DODDY components</span>}
                subtitle="Components from the repository inventory, by how many catalogue patterns reference them. Click a component to filter the patterns."
                actions={selComp && <Button size="sm" onClick={() => setSelComp(null)}>Clear component filter</Button>}>
                <Q q={doddy} rows={5} isEmpty={(x) => !x?.inventory?.architecture?.length}
                  empty={<Note>DODDY inventory not available — run the doddy_ingest job from Research Ops.</Note>}>
                  {() => (
                    <div className="grid lg:grid-cols-5 gap-x-8 gap-y-4">
                      <div className="lg:col-span-3" data-testid="arch-components">
                        <PickBars wide="19rem" items={compLinked} active={selComp ?? ""} onPick={(k) => setSelComp(selComp === k ? null : k)} />
                        {compOpen.length > 0 && (
                          <>
                            <div className="mt-3 pt-3 border-t border-dashed border-line text-[11.5px] text-faint mb-1">
                              No pattern references these · {compOpen.length}. Either the catalogue has no pattern for them or the mapping is missing.
                            </div>
                            <PickBars wide="19rem" items={compOpen} active={selComp ?? ""} onPick={(k) => setSelComp(selComp === k ? null : k)} />
                          </>
                        )}
                      </div>
                      <div className="lg:col-span-2 text-[12.5px]">
                        {selComp && compById[selComp]
                          ? <ComponentDetail c={compById[selComp]} patterns={d.patterns.filter((p) => p.doddy_components.some((x) => x.id === selComp))} />
                          : <p className="text-faint">Select a component to see what it is, its technology, its paths and the patterns that touch it.</p>}
                      </div>
                    </div>
                  )}
                </Q>
              </Card>

              <div className="flex flex-wrap items-center gap-2">
                <Select label="Area" value={area} onChange={setArea} options={[{ value: "", label: "All areas" }, ...areas.map((a) => ({ value: a, label: a }))]} />
                <Input aria-label="Filter patterns" placeholder="Filter patterns…" value={text} onChange={(e) => setText(e.target.value)} className="w-64" />
                {selComp && <Badge>component: {compById[selComp]?.component ?? selComp}</Badge>}
                {fm && <Badge>failure mode: {nameOf(fm)}</Badge>}
                {anyFilter && <Button size="sm" variant="ghost" onClick={clearAll}><X size={12} />Clear filters</Button>}
                <span className="text-faint text-[12px]" data-testid="arch-count">{filtered.length} of {d.patterns.length} patterns</span>
              </div>

              {Object.keys(groups).length === 0 && <Card><Note>No patterns match the current filters.</Note></Card>}
              {Object.entries(groups).sort().map(([a, ps]) => (
                <section key={a}>
                  <h2 className="text-[12px] uppercase tracking-wide text-faint mb-2">{a} · {ps.length}</h2>
                  <div className="grid lg:grid-cols-2 gap-3">
                    {ps.map((p) => (
                      <PatternCard key={p.id} p={p} nameOf={nameOf} compById={compById}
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

function PatternCard({ p, nameOf, compById, onEvidence }: { p: Pattern; nameOf: (id: string) => string; compById: Record<string, Component>; onEvidence: () => void }) {
  return (
    <Card title={p.name} subtitle={<span>maturity: <span className="text-dim">{p.maturity}</span> · source: {p.source}</span>}
      actions={<Button size="sm" onClick={onEvidence}><FileText size={12} />Evidence ({p.evidence.length})</Button>}>
      <p className="text-[13px] mb-3">{p.summary}</p>
      <div className="grid sm:grid-cols-2 gap-3 mb-3">
        <div>
          <SectionTitle>Pros</SectionTitle>
          <ul className="space-y-0.5 text-[12.5px]">{p.pros.map((x) => <li key={x} className="flex gap-1.5"><span style={{ color: "var(--viz)" }} aria-hidden>+</span>{x}</li>)}</ul>
        </div>
        <div>
          <SectionTitle>Cons</SectionTitle>
          <ul className="space-y-0.5 text-[12.5px]">{p.cons.map((x) => <li key={x} className="flex gap-1.5"><span style={{ color: "var(--viz-neg)" }} aria-hidden>−</span>{x}</li>)}</ul>
        </div>
      </div>
      <div className="mb-2">
        <SectionTitle>Failure modes addressed</SectionTitle>
        <div className="flex flex-wrap gap-1">
          {p.failure_modes.map((f) => (
            <Link key={f} to={`/failures#${f}`} className="link-ink no-underline"><Badge>{nameOf(f)}</Badge></Link>
          ))}
        </div>
      </div>
      <div className="mb-2">
        <SectionTitle>Related DODDY components</SectionTitle>
        <div className="flex flex-wrap gap-1">
          {p.doddy_components.length === 0 && <span className="text-faint text-[12px]">none mapped</span>}
          {p.doddy_components.map((c) => (
            <Link key={c.id} to="/doddy" className="link-ink no-underline" title={compById[c.id]?.description}><Badge>{c.component}</Badge></Link>
          ))}
        </div>
      </div>
      <div>
        <SectionTitle>Top evidence</SectionTitle>
        <ul className="space-y-1">
          {p.evidence.slice(0, 3).map((e) => (
            <li key={e.id} className="text-[12px] flex flex-wrap items-baseline gap-1.5">
              <Badge>{e.kind}</Badge>
              <Link to={`/library?doc=${encodeURIComponent(e.id)}`} className="link-ink hover:underline">{e.title}</Link>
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
