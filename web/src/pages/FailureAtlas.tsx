import { Bug, ChevronDown, ChevronRight, FlaskConical } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { Badge, Card, Note, PageHeader, Q, SourceLink } from "../components/ui";
import { Fig, Hero } from "../components/viz";
import { useApi } from "../lib/api";
import { useProducts } from "./a/ProductPicker";

type Mode = {
  id: string; name: string; reports: number; lab_observations?: number; products: Record<string, number>;
  root_causes?: string[]; mitigations?: string[]; regression_tests?: string[];
  examples?: { id: string; topic: string; product_id: string; sentiment?: string; summary?: string; url?: string }[];
};

export default function FailureAtlas() {
  const q = useApi<{ taxonomy_version: string; modes: Mode[] }>("/api/failures");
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
          const modes = [...d.modes].sort((a, b) => b.reports - a.reports);
          const max = Math.max(1, ...modes.map((m) => m.reports));
          const total = modes.reduce((s, m) => s + m.reports, 0);
          const lab = modes.reduce((s, m) => s + (m.lab_observations ?? 0), 0);
          const seen = modes.filter((m) => m.reports > 0);
          const unseen = modes.filter((m) => m.reports === 0);
          const row = (m: Mode, i: number) => (
            <ModeItem key={m.id} m={m} i={i} max={max} isOpen={!!open[m.id]} pname={pname}
              onToggle={() => setOpen((o) => ({ ...o, [m.id]: !o[m.id] }))} />
          );
          return (
            <div className="space-y-4">
              <div className="flex flex-wrap items-end gap-x-12 gap-y-6" data-testid="failure-kpis">
                <Hero value={total}>report tags<div className="text-[12px] text-faint">a report can carry several failure modes</div></Hero>
                <div className="grid grid-cols-3 gap-x-8 gap-y-5 flex-1 min-w-[260px]">
                  <Fig n={modes.length} label="failure modes" hint={`taxonomy ${d.taxonomy_version}`} />
                  <Fig n={seen.length} label="with a report" hint={unseen.length ? `${unseen.length} with none yet` : "every mode has one"} />
                  <Fig n={lab} label="lab observations" hint={lab ? "from Evaluation Lab runs" : "no lab runs recorded yet"} />
                </div>
              </div>

              <Card title="Reports per failure mode" subtitle="Bars are report tags per mode, on one scale. Open a mode for its root causes, mitigations and example reports.">
                <ul className="space-y-0.5" data-testid="failure-modes">
                  {seen.map((m, i) => row(m, i))}
                </ul>
                {unseen.length > 0 && (
                  <>
                    <div className="mt-3 pt-3 border-t border-dashed border-line text-[11.5px] text-faint mb-1">
                      No selected report yet · {unseen.length} {unseen.length === 1 ? "mode" : "modes"}. An empty bar means none was collected, not that the failure does not happen.
                    </div>
                    <ul className="space-y-0.5">{unseen.map((m, i) => row(m, seen.length + i))}</ul>
                  </>
                )}
              </Card>
              <Note>Root causes, mitigations and regression tests come from the failure taxonomy (engineering guidance), not from vendor disclosures. Report counts come from manually selected public reports.</Note>
            </div>
          );
        }}
      </Q>
    </div>
  );
}

function ModeItem({ m, i, max, isOpen, onToggle, pname }: { m: Mode; i: number; max: number; isOpen: boolean; onToggle: () => void; pname: (s: string) => string }) {
  const prods = Object.entries(m.products).sort((a, b) => b[1] - a[1]);
  const lab = m.lab_observations ?? 0;
  return (
    <li id={`fm-${m.id}`} className="scroll-mt-4">
      <button type="button" aria-expanded={isOpen} onClick={onToggle}
        aria-label={`${m.name}: ${m.reports} ${m.reports === 1 ? "report" : "reports"}, ${prods.length} ${prods.length === 1 ? "product" : "products"}`}
        className={`w-full text-left rounded-md px-1.5 py-1.5 grid items-center gap-x-3 gap-y-1 hover:bg-panel2 ${isOpen ? "bg-panel2" : ""} grid-cols-[1rem_minmax(0,1fr)_auto] sm:grid-cols-[1rem_minmax(0,13rem)_minmax(0,1fr)_2rem] md:grid-cols-[1rem_minmax(0,15rem)_6.5rem_minmax(0,1fr)_2rem]`}>
        <span className="text-faint">{isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</span>
        <span className="min-w-0 text-[13px] font-medium">{m.name}</span>
        <span className="hidden md:block sm:order-3 text-faint text-[11.5px] whitespace-nowrap">{prods.length} {prods.length === 1 ? "product" : "products"}{lab > 0 ? ` · ${lab} lab` : ""}</span>
        <span className="num text-right text-[13px] font-semibold sm:order-5">{m.reports}</span>
        <span className="block col-span-3 sm:col-span-1 sm:order-4 border-l border-line h-3" aria-hidden>
          {m.reports === 0
            ? <span className="block h-3 viz-growx" style={{ width: "1.5rem", border: "1px dashed var(--faint)", borderLeft: 0, borderRadius: "0 4px 4px 0", ["--d" as string]: `${0.1 + i * 0.03}s` }} />
            : <span className="block h-3 viz-growx" style={{ width: `${(100 * m.reports) / max}%`, background: "var(--viz)", borderRadius: "0 4px 4px 0", ["--d" as string]: `${0.1 + i * 0.03}s` }} />}
        </span>
      </button>
      {isOpen && (
        <div className="ml-6 mr-1.5 mb-3 mt-1 pl-4 border-l border-line grid md:grid-cols-3 gap-4 text-[12.5px]">
          <Col title="Root causes" items={m.root_causes} />
          <Col title="Mitigations" items={m.mitigations} />
          <Col title="Regression tests" items={m.regression_tests} />
          <div className="md:col-span-3">
            <h4 className="text-[11px] uppercase tracking-wide text-faint mb-1">Products affected (reports)</h4>
            <div className="flex flex-wrap gap-1.5">
              {prods.length ? prods.map(([s, n]) => <Link key={s} to={`/consumers?product=${s}&failure=${m.id}`} className="link-ink no-underline"><Badge>{pname(s)} · {n}</Badge></Link>) : <span className="text-dim">none reported</span>}
            </div>
          </div>
          <div className="md:col-span-3">
            <h4 className="text-[11px] uppercase tracking-wide text-faint mb-1 flex items-center gap-2">Example reports
              {m.reports > 0 && <Link to={`/consumers?failure=${m.id}`} className="normal-case">all {m.reports} →</Link>}</h4>
            {m.examples?.length ? (
              <ul className="space-y-1.5">
                {m.examples.map((e) => (
                  <li key={e.id} className="border-l-2 border-line pl-2">
                    <div className="flex flex-wrap gap-2 items-center"><Link to={`/consumers?focus=${encodeURIComponent(e.id)}`} className="font-medium link-ink hover:underline">{e.topic}</Link>
                      <span className="text-faint text-[11.5px]">{pname(e.product_id)}{e.sentiment ? ` · ${e.sentiment}` : ""}</span><SourceLink url={e.url} /></div>
                    <div className="text-dim">{e.summary}</div>
                  </li>
                ))}
              </ul>
            ) : <span className="text-dim">No example reports.</span>}
          </div>
          <div className="md:col-span-3 flex items-center gap-2 text-[12px] text-dim">
            <FlaskConical size={13} /> Lab observations: <b className="num">{lab}</b>
            <Link to="/benchmarks">record a lab run →</Link>
          </div>
        </div>
      )}
    </li>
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
