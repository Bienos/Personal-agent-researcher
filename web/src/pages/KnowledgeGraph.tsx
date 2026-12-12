import { Crosshair, ExternalLink, Network, RotateCcw, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Chart, chartTokens, useThemeName } from "../components/Chart";
import { Badge, Button, Card, Empty, Input, Note, PageHeader, Q, Select } from "../components/ui";
import { Fig, Hero } from "../components/viz";
import { qs, useApi } from "../lib/api";
import { groupBy, KV, SectionTitle } from "./b/common";

type GNode = { id: string; type: string; name: string };
type GEdge = { src: string; dst: string; rel: string; weight: number };

/** Nine node types, five looks: colour says the kind of thing, the shape says it again, and the type is always written.
 *  Market things are blue, the capability they share is light blue, DODDY's own is ink, a gap or a failure is red, evidence is gray. */
type Look = { token: "viz" | "soft" | "ink" | "neg" | "gray"; symbol: "circle" | "triangle" | "diamond" | "rect" };
const TYPE_LOOK: Record<string, Look> = {
  product: { token: "viz", symbol: "circle" }, company: { token: "gray", symbol: "circle" }, capability: { token: "soft", symbol: "circle" },
  doddy_capability: { token: "ink", symbol: "circle" }, doddy_gap: { token: "neg", symbol: "triangle" }, failure_mode: { token: "neg", symbol: "diamond" },
  paper: { token: "gray", symbol: "rect" }, benchmark: { token: "gray", symbol: "rect" }, study: { token: "gray", symbol: "rect" },
};
const FALLBACK: Look = { token: "gray", symbol: "circle" };
const CSS_OF: Record<Look["token"], string> = { viz: "var(--viz)", soft: "var(--viz-soft)", ink: "var(--ink)", neg: "var(--viz-neg)", gray: "var(--viz-gray)" };
const lookOf = (t: string) => TYPE_LOOK[t] ?? FALLBACK;
const TYPE_LABEL: Record<string, string> = {
  product: "Product", company: "Company", capability: "Capability domain", doddy_capability: "DODDY capability",
  doddy_gap: "DODDY gap", failure_mode: "Failure mode", paper: "Paper", benchmark: "Benchmark", study: "Study",
};
/** A small swatch in the node's colour and shape, for chips and lists. */
function TypeMark({ type }: { type: string }) {
  const l = lookOf(type), c = CSS_OF[l.token];
  const clip = l.symbol === "triangle" ? "polygon(50% 0, 100% 100%, 0 100%)" : l.symbol === "diamond" ? "polygon(50% 0, 100% 50%, 50% 100%, 0 50%)" : undefined;
  return <span aria-hidden className="inline-block w-2.5 h-2.5 shrink-0" style={{ background: c, borderRadius: l.symbol === "circle" ? "50%" : l.symbol === "rect" ? 2 : 0, clipPath: clip }} />;
}
const RELS = ["made_by", "has_capability", "in_domain", "exhibits_failure", "missing", "evaluated_by"];

function nodeLink(n: GNode): { to: string; label: string } | null {
  const [t, ...rest] = n.id.split(":");
  const key = rest.join(":");
  if (t === "product") return { to: `/competitors/${key}`, label: key === "doddy" ? "Open DODDY profile" : "Open competitor profile" };
  if (t === "doddy_capability" || t === "doddy_gap") return { to: "/doddy", label: "Open DODDY Engineering" };
  if (t === "failure_mode") return { to: `/failures#${key}`, label: "Open Failure Atlas" };
  if (t === "capability") return { to: "/capabilities", label: "Open Capability Matrix" };
  if (["paper", "study", "benchmark", "repo", "methodology", "discovered", "arxiv"].includes(t)) return { to: `/library?doc=${encodeURIComponent(n.id)}`, label: "Open in Research Library" };
  return null;
}

export default function KnowledgeGraph() {
  const [sp, setSp] = useSearchParams();
  const center = sp.get("center") ?? "";
  const depth = sp.get("depth") ?? "1";
  const [rels, setRels] = useState<string[]>([]);
  const [selected, setSelected] = useState<string | null>(center || null);
  const [hidden, setHidden] = useState<string[]>([]);

  useEffect(() => { setSelected(center || null); }, [center]);

  const path = `/api/graph?${qs({ center: center || undefined, depth: center ? depth : undefined, rels: center && rels.length ? rels.join(",") : undefined })}`;
  const g = useApi<{ nodes: GNode[]; edges: GEdge[] }>(path, { placeholderData: (p: any) => p } as any);

  const setCenter = (id: string | null) => {
    const n = new URLSearchParams(sp);
    if (id) n.set("center", id); else n.delete("center");
    setSp(n);
  };

  return (
    <div>
      <PageHeader icon={<Network size={18} />} title="Knowledge Graph"
        subtitle="Products, companies, capability domains, failure modes and DODDY capabilities/gaps as one graph. Click a node to inspect it; double-click or use “Centre” to expand around it." />
      <div className="flex flex-wrap items-center gap-2 mb-3">
        <CenterSearch onPick={(id) => setCenter(id)} />
        <Select label="Depth" value={depth} onChange={(v) => { const n = new URLSearchParams(sp); n.set("depth", v); setSp(n); }}
          options={[{ value: "1", label: "1 hop" }, { value: "2", label: "2 hops" }]} />
        {center && <Button size="sm" onClick={() => setCenter(null)}><RotateCcw size={12} />Overview</Button>}
        {center && <Badge>centre: {center}</Badge>}
        {g.isFetching && <span className="text-faint text-[12px]">loading…</span>}
      </div>
      <div className="flex flex-wrap items-center gap-1.5 mb-3" role="group" aria-label="Relationship filter">
        <span className="text-[12px] text-dim mr-1">Relationships:</span>
        {[...new Set([...RELS, ...(g.data?.edges ?? []).map((e) => e.rel), ...rels])].map((r) => {
          const on = rels.length === 0 || rels.includes(r);
          return (
            <button key={r} aria-pressed={rels.includes(r)}
              onClick={() => setRels(rels.includes(r) ? rels.filter((x) => x !== r) : [...rels, r])}
              className={`px-2 py-0.5 rounded-md border text-[11.5px] ${rels.includes(r) ? "border-accent text-ink bg-accent-soft" : on ? "border-line text-dim" : "border-line text-faint"}`}>
              {r.replace(/_/g, " ")}
            </button>
          );
        })}
        {rels.length > 0 && <button className="text-[11.5px] text-accent ml-1" onClick={() => setRels([])}>all</button>}
      </div>

      <Q q={g} rows={10} isEmpty={(d) => !d.nodes.length}
        empty={<Card><Empty title="No graph data for this selection">The chosen entity may not be connected in the graph. Return to the overview.</Empty></Card>}>
        {(d) => {
          const edges = d.edges.filter((e) => !rels.length || rels.includes(e.rel));
          const used = new Set(edges.flatMap((e) => [e.src, e.dst]));
          if (center) used.add(center);
          const nodes = d.nodes.filter((n) => (!rels.length || used.has(n.id)) && !hidden.includes(n.type));
          const nodeIds = new Set(nodes.map((n) => n.id));
          const vEdges = edges.filter((e) => nodeIds.has(e.src) && nodeIds.has(e.dst));
          const types = [...new Set(d.nodes.map((n) => n.type))];
          const sel = d.nodes.find((n) => n.id === selected) ?? null;
          return (
            <div className="grid xl:grid-cols-[1fr_340px] gap-4">
              <Card pad={false} title={`${nodes.length} nodes · ${vEdges.length} edges`}
                subtitle={center ? `Neighbourhood of ${center} (depth ${depth})` : "Overview — core relationships across all products (capped at 400 nodes)"}
                actions={
                  <div className="flex flex-wrap gap-1">
                    {types.map((t) => (
                      <button key={t} onClick={() => setHidden(hidden.includes(t) ? hidden.filter((x) => x !== t) : [...hidden, t])}
                        aria-pressed={!hidden.includes(t)} title={hidden.includes(t) ? "Show type" : "Hide type"}
                        className={`inline-flex items-center gap-1.5 text-[11px] px-1.5 py-0.5 rounded border border-line ${hidden.includes(t) ? "opacity-40" : ""}`}>
                        <TypeMark type={t} />{TYPE_LABEL[t] ?? t}<span className="num text-faint">{d.nodes.filter((n) => n.type === t).length}</span>
                      </button>
                    ))}
                  </div>
                }>
                <GraphChart nodes={nodes} edges={vEdges} center={center}
                  onClick={(id) => setSelected(id)} onDbl={(id) => setCenter(id)} />
              </Card>
              <NodePanel node={sel} edges={d.edges} nodes={d.nodes} isCenter={sel?.id === center}
                onCenter={(id) => setCenter(id)} onSelect={setSelected} />
            </div>
          );
        }}
      </Q>
      <div className="mt-3"><Note>Edges come from ingested capability records (has_capability weight ≥1 = documented/verified in overview), product metadata, classified user reports (exhibits_failure) and the DODDY inventory (missing). Absence of an edge means no record, not absence of the capability.</Note></div>
    </div>
  );
}

function CenterSearch({ onPick }: { onPick: (id: string) => void }) {
  const [text, setText] = useState("");
  const [deb, setDeb] = useState("");
  const [open, setOpen] = useState(false);
  useEffect(() => { const h = setTimeout(() => setDeb(text.trim()), 250); return () => clearTimeout(h); }, [text]);
  const s = useApi<any>(deb.length >= 2 ? `/api/search?${qs({ q: deb, types: "product,doddy", limit: 12 })}` : null);
  return (
    <div className="relative">
      <Search size={13} className="absolute left-2 top-2.5 text-faint" />
      <Input aria-label="Search entity to centre on" placeholder="Centre on product / DODDY capability…" value={text}
        onChange={(e) => { setText(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)} className="pl-7 w-80" />
      {open && deb.length >= 2 && (
        <div className="absolute z-20 mt-1 w-[420px] max-h-80 overflow-y-auto scroll-thin bg-panel border border-line rounded-lg shadow-lg" role="listbox">
          {s.isLoading && <div className="p-2 text-faint text-[12px]">Searching…</div>}
          {s.error && <div className="p-2 text-red-500 text-[12px]">{String((s.error as any).message)}</div>}
          {s.data?.results?.length === 0 && <div className="p-2 text-faint text-[12px]">No matches</div>}
          {s.data?.results?.map((r: any) => (
            <button key={r.doc_id} role="option" aria-selected={false} onMouseDown={(e) => e.preventDefault()}
              onClick={() => { onPick(r.doc_id); setOpen(false); setText(r.title); }}
              className="w-full text-left px-2.5 py-1.5 hover:bg-panel2 border-b border-line last:border-0">
              <div className="flex items-center gap-1.5 text-[12.5px]"><Badge>{r.doc_id.split(":")[0]}</Badge><span className="font-medium">{r.title}</span></div>
              {r.snippet && <div className="text-faint text-[11px] truncate">{r.snippet}</div>}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function GraphChart({ nodes, edges, center, onClick, onDbl }: {
  nodes: GNode[]; edges: GEdge[]; center: string; onClick: (id: string) => void; onDbl: (id: string) => void;
}) {
  const theme = useThemeName();
  const option = useMemo(() => {
    const tk = chartTokens();
    const colour = (t: string) => ({ viz: tk.viz, soft: tk.soft, ink: tk.ink, neg: tk.neg, gray: tk.gray }[lookOf(t).token]);
    const deg: Record<string, number> = {};
    for (const e of edges) { deg[e.src] = (deg[e.src] ?? 0) + 1; deg[e.dst] = (deg[e.dst] ?? 0) + 1; }
    const types = [...new Set(nodes.map((n) => n.type))];
    const big = nodes.length > 150;
    return {
      tooltip: { formatter: (p: any) => p.dataType === "edge" ? `${p.data.rel}` : `<b>${escape(p.data.name)}</b><br/>${TYPE_LABEL[p.data.t] ?? p.data.t} · ${deg[p.data.id] ?? 0} links` },
      legend: { show: false },
      series: [{
        type: "graph", layout: "force", roam: true, draggable: true,
        force: { repulsion: big ? 60 : 160, edgeLength: big ? [20, 60] : [50, 120], gravity: big ? 0.12 : 0.08, friction: 0.2 },
        categories: types.map((t) => ({ name: t, itemStyle: { color: colour(t) } })),
        data: nodes.map((n) => ({
          id: n.id, name: n.name, t: n.type, category: types.indexOf(n.type), symbol: lookOf(n.type).symbol,
          symbolSize: n.id === center ? 26 : Math.min(26, 6 + Math.sqrt(deg[n.id] ?? 0) * 3),
          label: { show: n.id === center || (!big && (deg[n.id] ?? 0) >= 3) || n.type === "capability" || n.type === "failure_mode" },
        })),
        links: edges.map((e) => ({ source: e.src, target: e.dst, rel: e.rel, lineStyle: { type: e.rel === "missing" ? "dashed" : "solid" } })),
        label: { position: "right", fontSize: 10, color: tk.dim },
        lineStyle: { color: tk.gray, opacity: 0.45, width: 1 },
        emphasis: { focus: "adjacency", lineStyle: { width: 2, opacity: 0.9 } },
      }],
    };
    // selection is shown in the side panel; excluding it here keeps the force layout stable on click
  }, [nodes, edges, center, theme]);
  return (
    <Chart option={option} height={620} ariaLabel="Force-directed knowledge graph"
      onEvents={{
        click: (e: any) => { if (e.dataType === "node") onClick(e.data.id); },
        dblclick: (e: any) => { if (e.dataType === "node") onDbl(e.data.id); },
      }} />
  );
}

function NodePanel({ node, edges, nodes, isCenter, onCenter, onSelect }: {
  node: GNode | null; edges: GEdge[]; nodes: GNode[]; isCenter: boolean; onCenter: (id: string) => void; onSelect: (id: string) => void;
}) {
  if (!node) return <Card title="Node details"><Empty title="Select a node">Click any node in the graph, or search for an entity to centre on.</Empty></Card>;
  const byId = Object.fromEntries(nodes.map((n) => [n.id, n]));
  const mine = edges.filter((e) => e.src === node.id || e.dst === node.id);
  const grouped = groupBy(mine, (e) => `${e.src === node.id ? "→" : "←"} ${e.rel}`);
  const link = nodeLink(node);
  return (
    <Card title={node.name} subtitle={<span className="inline-flex items-center gap-1.5"><TypeMark type={node.type} />{TYPE_LABEL[node.type] ?? node.type}</span>}>
      <div className="space-y-3">
        <KV k="ID"><span className="num text-[11.5px] break-all">{node.id}</span></KV>
        <KV k="Links (loaded)">{mine.length}</KV>
        <div className="flex flex-wrap gap-2">
          {!isCenter && <Button size="sm" onClick={() => onCenter(node.id)}><Crosshair size={12} />Centre &amp; expand</Button>}
          {link && <Link to={link.to} className="inline-flex items-center gap-1 text-[12px] px-2 py-1 border border-line rounded-lg no-underline hover:bg-panel2">{link.label}<ExternalLink size={11} /></Link>}
        </div>
        <div className="max-h-[440px] overflow-y-auto scroll-thin space-y-2.5">
          {Object.entries(grouped).sort().map(([k, es]) => (
            <div key={k}>
              <SectionTitle>{k} ({es.length})</SectionTitle>
              <ul className="space-y-0.5">
                {es.slice(0, 60).map((e) => {
                  const other = e.src === node.id ? e.dst : e.src;
                  const o = byId[other];
                  return (
                    <li key={other + e.rel} className="flex items-center gap-1.5 text-[12.5px]">
                      <TypeMark type={o?.type ?? ""} />
                      <button className="text-left hover:underline truncate" onClick={() => onSelect(other)}>{o?.name ?? other}</button>
                      {e.weight !== 1 && <span className="num text-faint text-[10.5px]">w{e.weight}</span>}
                    </li>
                  );
                })}
                {es.length > 60 && <li className="text-faint text-[11.5px]">+{es.length - 60} more</li>}
              </ul>
            </div>
          ))}
          {mine.length === 0 && <div className="text-faint text-[12px]">No edges loaded for this node in the current view. Centre on it to load its neighbourhood.</div>}
        </div>
      </div>
    </Card>
  );
}

function escape(s: string) {
  return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c] as string));
}
