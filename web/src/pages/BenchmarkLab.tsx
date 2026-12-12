import { Gauge, Search } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ExportButton } from "../components/Actions";
import { Badge, Card, Input, Note, PageHeader, Q, Select, SourceLink, Tabs } from "../components/ui";
import { Fig, Hero } from "../components/viz";
import { useApi } from "../lib/api";
import { fmtDate } from "../lib/format";
import { AttrBlock, StudyTables } from "./a/AttrView";
import { EvalLab } from "./a/EvalLab";
import { useProducts } from "./a/ProductPicker";
import { Table } from "./a/shared";

type Tab = "leaderboards" | "methodology" | "studies" | "lab";

/** Upper bound of an evaluator's native scale, derived from its scale description. */
function scaleMax(scale: string, rows: any[]) {
  const m = scale.match(/(\d+)\s*[–-]\s*(\d+)/);
  if (m) return { min: Number(m[1]), max: Number(m[2]) };
  if (scale.includes("%")) return { min: 0, max: 100 };
  return { min: 0, max: Math.max(...rows.map((r) => r.ci_high ?? r.value ?? 0)) || 1 };
}

export default function BenchmarkLab() {
  const [tab, setTab] = useState<Tab>("leaderboards");
  const q = useApi<any>("/api/benchmarks");
  return (
    <div>
      <PageHeader icon={<Gauge size={18} />} title="Benchmark Lab"
        subtitle="External evaluator results, each on its own native scale, plus methodology caveats, specialist studies and DODDY's own Evaluation Lab."
        actions={<ExportButton dataset="scores" />} />
      <Tabs<Tab> value={tab} onChange={setTab} tabs={[
        { id: "leaderboards", label: "Leaderboards" }, { id: "methodology", label: "Methodology & caveats" },
        { id: "studies", label: "Specialist studies" }, { id: "lab", label: "Evaluation Lab" },
      ]} />
      {tab === "lab" ? <EvalLab /> : (
        <Q q={q} rows={10}>
          {(d) => (
            <>
              {tab === "leaderboards" && <Leaderboards d={d} />}
              {tab === "methodology" && <Methodology docs={d.documents.filter((x: any) => x.kind !== "study")} />}
              {tab === "studies" && <Studies docs={d.documents.filter((x: any) => x.kind === "study")} />}
            </>
          )}
        </Q>
      )}
    </div>
  );
}

function Leaderboards({ d }: { d: any }) {
  return (
    <div className="space-y-5">
      <Note><b>Never combined.</b> {d.policy} Different evaluators test different tasks, products, versions and conditions; a product's absence means it was not tested.</Note>
      <div className="space-y-6" data-testid="bench-kpis">
        <Hero value={d.leaderboards.length}>independent evaluators<div className="text-[12px] text-faint">each result stays on its own scale</div></Hero>
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-x-8 gap-y-5">
          {d.leaderboards.map((l: any) => <Fig key={l.id} n={l.rows.length} label={l.name} hint={`products tested · retrieved ${fmtDate(l.meta?.retrieved_at)}`} />)}
        </div>
      </div>
      <div className="grid xl:grid-cols-2 gap-4">
        {d.leaderboards.map((l: any) => <Leaderboard key={l.id} l={l} />)}
      </div>
    </div>
  );
}

function Leaderboard({ l }: { l: any }) {
  const scale: string = l.rows[0]?.scale ?? l.meta?.metric ?? "";
  const batches = Array.from(new Set(l.rows.map((r: any) => r.batch).filter(Boolean))) as string[];
  const [batch, setBatch] = useState(batches[0] ?? "");
  const rows = [...l.rows].filter((r) => !batch || r.batch === batch).sort((a, b) => (b.value ?? -1) - (a.value ?? -1));
  const { min, max } = scaleMax(scale, rows);
  const posn = (v: number) => `${Math.max(0, Math.min(100, ((v - min) / (max - min || 1)) * 100))}%`;
  const hasCI = rows.some((r) => r.ci_low !== null);
  return (
    <Card title={l.name} subtitle={<>Scale: <b>{scale}</b>{l.meta?.sample && <> · sample: {l.meta.sample}</>}</>}
      actions={<SourceLink url={l.meta?.url} label="source" />}>
      {batches.length > 1 && (
        <div className="mb-2"><Select label="Batch (not comparable across batches)" value={batch} onChange={setBatch} options={batches.map((b) => ({ value: b, label: b }))} /></div>
      )}
      <div className="max-h-[460px] overflow-y-auto scroll-thin">
        <Table head={["#", "Product", `Score (${scale.split(" ")[0]})`, hasCI ? "95% interval" : "", "Coverage", ""]}>
          {rows.map((r, i) => (
            <tr key={r.id}>
              <td className="num text-faint">{r.rank ?? i + 1}</td>
              <td className="min-w-[9rem]"><Link to={`/competitors/${r.product_id}`} className="hover:underline font-medium">{r.product ?? r.product_id}</Link></td>
              <td className="min-w-[10rem]">
                <div className="flex items-center gap-2">
                  <span className="num w-12 text-right font-semibold">{r.display ?? r.value}</span>
                  <div className="relative flex-1 h-2 rounded-full" style={{ background: "var(--line)" }} aria-hidden>
                    {r.ci_low !== null && r.ci_high !== null && <div className="absolute top-0 h-2 rounded-full" style={{ left: posn(r.ci_low), width: `calc(${posn(r.ci_high)} - ${posn(r.ci_low)})`, background: "color-mix(in srgb, var(--viz) 38%, transparent)" }} />}
                    {r.value !== null && <div className="absolute -top-0.5 w-1 h-3 rounded" style={{ left: `calc(${posn(r.value)} - 2px)`, background: "var(--viz)" }} />}
                  </div>
                </div>
              </td>
              <td className="num text-dim whitespace-nowrap">{r.ci_low !== null ? `${r.ci_low}–${r.ci_high}` : hasCI ? "—" : ""}</td>
              <td className="text-dim text-[11.5px] min-w-[6.5rem]">{r.coverage ?? "—"}</td>
              <td className="whitespace-nowrap"><SourceLink url={r.url} label="src" /></td>
            </tr>
          ))}
        </Table>
      </div>
      <div className="text-[11px] text-faint mt-2">Retrieved {fmtDate(l.meta?.retrieved_at)} · {l.meta?.metric}{hasCI ? " · shaded = interval; overlapping intervals mean the ranking is not resolved" : " · no intervals published"} · the track runs from {min} to {max}, this evaluator's own scale</div>
    </Card>
  );
}

function Methodology({ docs }: { docs: any[] }) {
  if (!docs.length) return <Note>No methodology documents.</Note>;
  return (
    <div className="grid xl:grid-cols-2 gap-4 items-start">
      {docs.map((d) => (
        <Card key={d.id} title={d.title} subtitle={<>{d.kind} · {d.published ? fmtDate(d.published) : "date n/a"}</>} actions={<SourceLink url={d.url} />}>
          {d.summary && <p className="text-[12.5px] mb-3">{d.summary}</p>}
          {Object.keys(d.attrs ?? {}).length ? <AttrBlock attrs={d.attrs} /> : !d.summary && <div className="text-dim text-[12.5px]">See source for methodology.</div>}
        </Card>
      ))}
    </div>
  );
}

function Studies({ docs }: { docs: any[] }) {
  const { bySlug } = useProducts();
  const [level, setLevel] = useState("");
  const [text, setText] = useState("");
  const levels = Array.from(new Set(docs.map((d) => d.attrs?.level).filter(Boolean))) as string[];
  const shown = docs.filter((d) => (!level || d.attrs?.level === level) && (!text || `${d.title} ${d.summary}`.toLowerCase().includes(text.toLowerCase())));
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2 items-center">
        <Select label="Level" value={level} onChange={setLevel} options={[{ value: "", label: `All (${docs.length})` }, ...levels.map((l) => ({ value: l, label: `${l.replace(/_/g, " ")} (${docs.filter((d) => d.attrs?.level === l).length})` }))]} />
        <label className="inline-flex items-center gap-1.5 text-[12.5px] text-dim"><Search size={13} /><Input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search studies" aria-label="Search studies" /></label>
        <span className="text-[12px] text-faint">{shown.length} shown · studies are single-source evidence with stated limits; not leaderboard scores.</span>
      </div>
      <div className="grid xl:grid-cols-2 gap-4 items-start">
        {shown.map((d) => (
          <Card key={d.id} title={d.title} subtitle={<>{fmtDate(d.published)} · {(d.attrs?.level ?? "study").replace(/_/g, " ")}</>} actions={<SourceLink url={d.url} />}>
            <div className="space-y-2.5 text-[12.5px]">
              <div className="flex flex-wrap gap-1">{(d.attrs?.product_ids ?? []).map((p: string) => <Link key={p} to={`/competitors/${p}`}><Badge>{bySlug[p]?.name ?? p}</Badge></Link>)}
                {(d.attrs?.languages ?? []).map((l: string) => <Badge key={l}>{l}</Badge>)}</div>
              {d.summary && <p>{d.summary}</p>}
              <StudyTables tables={d.attrs?.tables} />
              <details>
                <summary className="cursor-pointer text-dim">Method, sample & limits</summary>
                <div className="mt-2"><AttrBlock attrs={d.attrs ?? {}} skip={["tables", "product_ids", "languages", "level"]} /></div>
              </details>
            </div>
          </Card>
        ))}
      </div>
    </div>
  );
}
