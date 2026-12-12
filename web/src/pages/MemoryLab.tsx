import { Brain, FlaskConical, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { BookmarkButton } from "../components/Actions";
import { bucketOf, buildSpread, CAP_BUCKETS, CapLegend, CapSpread } from "../components/CapStatus";
import { useEvidence } from "../components/Evidence";
import { Badge, Button, Card, CategoryPill, Empty, Input, Note, PageHeader, Q, Select, SourceLink, StatusPill, Tabs } from "../components/ui";
import { Dot, Fig, Hero, PickBars, POLARITY_TOKEN } from "../components/viz";
import { useApi } from "../lib/api";
import { fmtDate, STATUS_META } from "../lib/format";
import { parseJsonList, TableWrap } from "./b/common";

type Topic = "memory" | "proactive";
const rank = (s: string) => STATUS_META[s]?.rank ?? 9;
const polToken = (p: number | null | undefined) => (p && p < 0 ? POLARITY_TOKEN.negative : p && p > 0 ? POLARITY_TOKEN.positive : POLARITY_TOKEN.mixed);

export default function MemoryLab() {
  const [tab, setTab] = useState<Topic>("memory");
  return (
    <div>
      <PageHeader icon={<Brain size={18} />} title="Memory & Proactivity Lab"
        subtitle="How products document long-term memory and proactive behaviour, what research says, what users report, and how to test it in the Evaluation Lab." />
      <Tabs tabs={[{ id: "memory", label: "Memory" }, { id: "proactive", label: "Proactivity" }]} value={tab} onChange={setTab} />
      <TopicView key={tab} topic={tab} />
    </div>
  );
}

function TopicView({ topic }: { topic: Topic }) {
  const q = useApi<any>(`/api/topics/${topic}`);
  const [status, setStatus] = useState("");
  const [track, setTrack] = useState("");
  return (
    <Q q={q} rows={8}>
      {(d) => {
        const statusCounts: Record<string, number> = {};
        for (const r of d.records) statusCounts[r.status ?? "unknown"] = (statusCounts[r.status ?? "unknown"] ?? 0) + 1;
        const products = Object.keys(d.status_by_product ?? {}).length;
        const strong = (statusCounts.verified ?? 0) + (statusCounts.documented ?? 0);
        const keys = Object.keys(statusCounts).sort((a, b) => rank(a) - rank(b));
        const stated = keys.filter((k) => bucketOf(k) !== "none");
        const unstated = keys.filter((k) => bucketOf(k) === "none");
        const bucketColor = (k: string) => CAP_BUCKETS.find((b) => b.id === bucketOf(k))?.color;
        const bar = (k: string, i = 0) => ({ key: k, label: STATUS_META[k]?.label ?? k, value: statusCounts[k], ...(bucketOf(k) === "none" ? (i === 0 ? { gap: true } : { hatch: true }) : { color: bucketColor(k) }) });
        const slugByName: Record<string, string> = {};
        for (const r of d.records) slugByName[r.name] = String(r.entity_id).replace(/^product:/, "");
        return (
          <div className="space-y-4">
            <div className="flex flex-wrap items-end gap-x-12 gap-y-6" data-testid="memory-kpis">
              <Hero value={d.records.length}>capability records<div className="text-[12px] text-faint">{products} products</div></Hero>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-x-8 gap-y-5 flex-1 min-w-[260px]">
                <Fig n={strong} label="documented or verified" hint={`${statusCounts.verified ?? 0} independently observed`} />
                <Fig n={d.papers.length} label="research papers" hint={`${Object.keys(d.paper_tracks ?? {}).length} tracks`} />
                <Fig n={d.feedback.length} label="user reports" hint="selected public reports" />
                <Fig n={d.lab_tasks.length} label="lab tasks" hint={`${d.patterns.length} related patterns`} />
              </div>
            </div>
            <div className="grid xl:grid-cols-2 gap-4 items-start">
              <Card title="Status of the records" subtitle="Current capability records by evidence status. Click a bar to filter the table below. Unknown is not unsupported.">
                <div data-testid="memory-status">
                  <PickBars wide="12rem" active={status} onPick={(k) => setStatus(status === k ? "" : k)}
                    items={[...stated.map((k) => bar(k)), ...unstated.map((k, i) => bar(k, i))]} />
                </div>
              </Card>
              <Card title="Products by documentation" subtitle={`The ${Math.min(12, products)} of ${products} products with the most documented or verified records.`}>
                <div className="mb-3"><CapLegend /></div>
                <div data-testid="memory-products">
                  <ProductSpread byProduct={d.status_by_product ?? {}} slugByName={slugByName} />
                </div>
              </Card>
            </div>
            <RecordsTable records={d.records} topic={topic} status={status} setStatus={setStatus} />
            <Papers papers={d.papers} tracks={d.paper_tracks ?? {}} track={track} setTrack={setTrack} />
            <div className="grid lg:grid-cols-2 gap-4">
              <Feedback items={d.feedback} />
              <div className="space-y-4">
                <LabTasks tasks={d.lab_tasks} />
                <Patterns patterns={d.patterns} />
              </div>
            </div>
          </div>
        );
      }}
    </Q>
  );
}

function ProductSpread({ byProduct, slugByName }: { byProduct: Record<string, Record<string, number>>; slugByName: Record<string, string> }) {
  const rows = useMemo(() => buildSpread(Object.keys(byProduct), byProduct)
    .sort((a, b) => b.doc - a.doc || b.total - a.total || a.dom.localeCompare(b.dom)).slice(0, 12), [byProduct]);
  if (!rows.length) return <Empty title="No products" />;
  return <CapSpread rows={rows} labelOf={(k) => k} hrefOf={(k) => (slugByName[k] ? `/competitors/${slugByName[k]}` : undefined)} />;
}

function RecordsTable({ records, topic, status, setStatus }: { records: any[]; topic: Topic; status: string; setStatus: (s: string) => void }) {
  const [tier, setTier] = useState("");
  const [text, setText] = useState("");
  const ev = useEvidence();
  const tiers = [...new Set(records.map((r) => r.tier).filter(Boolean))].sort();
  const statuses = [...new Set(records.map((r) => r.status ?? "unknown"))].sort((a, b) => rank(a) - rank(b));
  const t = text.toLowerCase();
  const rows = records.filter((r) => (!status || (r.status ?? "unknown") === status) && (!tier || r.tier === tier) &&
    (!t || `${r.name} ${r.attribute} ${r.value}`.toLowerCase().includes(t)))
    .sort((a, b) => rank(a.status) - rank(b.status) || a.name.localeCompare(b.name));
  return (
    <Card pad={false} title={`Per-product ${topic === "memory" ? "memory" : "proactivity / autonomy"} records`}
      subtitle="Click a row's evidence button to open all observations and sources for that product's domain"
      actions={<span className="text-faint text-[12px]" data-testid="memory-count">{rows.length} of {records.length}</span>}>
      <div className="flex flex-wrap gap-2 items-center px-4 py-2.5 border-b border-line">
        <Input aria-label="Filter records" placeholder="Filter product, capability, text…" value={text} onChange={(e) => setText(e.target.value)} className="w-64" />
        <Select label="Status" value={status} onChange={setStatus} options={[{ value: "", label: "All" }, ...statuses.map((s) => ({ value: s, label: STATUS_META[s]?.label ?? s }))]} />
        <Select label="Tier" value={tier} onChange={setTier} options={[{ value: "", label: "All" }, ...tiers.map((s) => ({ value: s, label: s }))]} />
      </div>
      <TableWrap maxH="max-h-[480px]">
        {rows.length === 0 ? <Empty title="No records match" /> : (
          <table className="data">
            <thead><tr><th>Product</th><th>Capability</th><th>Status</th><th>Tier</th><th>Value</th><th>Sources</th><th>As of</th><th /></tr></thead>
            <tbody>
              {rows.map((r, i) => {
                const slug = String(r.entity_id).replace(/^product:/, "");
                const [dom, cap] = String(r.attribute).replace(/^capability:/, "").split("/");
                return (
                  <tr key={i}>
                    <td className="whitespace-nowrap"><Link to={`/competitors/${slug}`} className="link-ink hover:underline">{r.name}</Link></td>
                    <td className="min-w-[160px]">{cap ?? dom}</td>
                    <td><StatusPill status={r.status} /></td>
                    <td><Badge>{r.tier ?? "—"}</Badge><div className="mt-1"><CategoryPill category={r.category} /></div></td>
                    <td className="text-[12.5px] min-w-[280px] max-w-[460px]">{r.value}</td>
                    <td className="text-[12px]">
                      {(r.source_urls ?? []).slice(0, 3).map((u: string) => <div key={u}><SourceLink url={u} /></div>)}
                      {(r.source_urls ?? []).length > 3 && <span className="text-faint">+{r.source_urls.length - 3}</span>}
                    </td>
                    <td className="num text-[12px] whitespace-nowrap">{fmtDate(r.as_of)}</td>
                    <td><Button size="sm" variant="ghost" onClick={() => ev({ kind: "capability", product: slug, domain: dom, title: r.name })}>Evidence</Button></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </TableWrap>
    </Card>
  );
}

function Papers({ papers, tracks, track, setTrack }: { papers: any[]; tracks: Record<string, number>; track: string; setTrack: (t: string) => void }) {
  const [text, setText] = useState("");
  const [limit, setLimit] = useState(30);
  const t = text.toLowerCase();
  const list = useMemo(() => papers.filter((p) => (!track || p.track === track) && (!t || `${p.title} ${p.authors ?? ""}`.toLowerCase().includes(t))), [papers, track, t]);
  const tr = Object.entries(tracks).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  return (
    <Card title="Research papers by track" subtitle="Click a bar to filter. Counts are papers in the knowledge base for this topic; the list shows the most recent retrieved set.">
      <div className="grid lg:grid-cols-5 gap-x-8 gap-y-4">
        <div className="lg:col-span-2" data-testid="memory-tracks">
          {tr.length
            ? <PickBars wide="11rem" active={track} onPick={(k) => { setTrack(track === k ? "" : k); setLimit(30); }} items={tr.map(([k, v]) => ({ key: k, label: k, value: v }))} />
            : <Empty title="No tracks" />}
        </div>
        <div className="lg:col-span-3">
          <div className="flex flex-wrap gap-2 items-center mb-2">
            <div className="relative">
              <Search size={13} className="absolute left-2 top-2.5 text-faint" />
              <Input aria-label="Search papers" placeholder="Search titles / authors" value={text} onChange={(e) => { setText(e.target.value); setLimit(30); }} className="pl-7 w-64" />
            </div>
            <Select label="Track" value={track} onChange={(v) => { setTrack(v); setLimit(30); }} options={[{ value: "", label: "All tracks" }, ...tr.map(([k]) => ({ value: k, label: k }))]} />
            <span className="text-faint text-[12px]" data-testid="memory-papers">{list.length} papers</span>
          </div>
          <ul className="divide-y divide-line max-h-[420px] overflow-y-auto scroll-thin">
            {list.slice(0, limit).map((p) => (
              <li key={p.id} className="py-1.5 flex items-start gap-2">
                <div className="flex-1 min-w-0">
                  <Link to={`/library?doc=${encodeURIComponent(p.id)}`} className="text-[13px] link-ink hover:underline">{p.title}</Link>
                  <div className="text-[11.5px] text-faint truncate">{fmtDate(p.published)} · {p.track ?? "—"} · {(p.authors ?? "").split("|").slice(0, 3).join(", ")}</div>
                </div>
                <SourceLink url={p.url} />
                <BookmarkButton type="document" id={p.id} label={p.title} />
              </li>
            ))}
            {list.length === 0 && <li><Empty title="No papers match" /></li>}
          </ul>
          {list.length > limit && <Button size="sm" className="mt-2" onClick={() => setLimit(limit + 50)}>Show more ({list.length - limit} remaining)</Button>}
        </div>
      </div>
    </Card>
  );
}

function Feedback({ items }: { items: any[] }) {
  return (
    <Card title="User reports" subtitle="Selected public reports; anecdotal and not representative">
      {items.length === 0 ? <Empty title="No user reports for this topic" /> : (
        <ul className="space-y-2.5 max-h-[520px] overflow-y-auto scroll-thin">
          {items.map((f) => (
            <li key={f.id} className="border border-line rounded-lg p-2.5" style={{ borderLeft: `3px solid ${polToken(f.polarity)}` }}>
              <div className="flex flex-wrap items-center gap-1.5 mb-1">
                <span className="inline-flex items-center gap-1.5 text-[12px] font-medium"><Dot color={polToken(f.polarity)} />{f.sentiment ?? "unrated"}</span>
                {f.product_id && <Link to={`/competitors/${f.product_id}`} className="link-ink text-[12px] font-medium hover:underline">{f.product_id}</Link>}
                {f.date && <span className="text-faint text-[11.5px]">{fmtDate(f.date)}</span>}
              </div>
              <div className="font-medium text-[13px]">{f.topic}</div>
              <div className="text-dim text-[12.5px]">{f.summary}</div>
              <SourceLink url={f.url} />
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function LabTasks({ tasks }: { tasks: any[] }) {
  return (
    <Card title={<span className="flex items-center gap-1.5"><FlaskConical size={13} />Evaluation Lab tasks</span>}
      actions={<Link to="/benchmarks" className="text-[12px]">Open Benchmark Lab →</Link>}>
      {tasks.length === 0 ? <Empty title="No lab tasks for this category" /> : (
        <ul className="space-y-2.5">
          {tasks.map((t) => (
            <li key={t.id} className="border border-line rounded-lg p-2.5">
              <div className="flex flex-wrap items-center gap-1.5 mb-1">
                <span className="font-medium">{t.title}</span>
                <Badge>{t.metric_focus}</Badge>
                {t.longitudinal ? <Badge>longitudinal</Badge> : null}
                {t.sensitive ? <Badge title="needs a controlled (mocks-only) executor"><Dot color="var(--viz-neg)" />sensitive</Badge> : null}
              </div>
              <div className="text-[12.5px]"><span className="text-faint">Prompt: </span>{t.prompt}</div>
              <div className="text-[12.5px]"><span className="text-faint">Success: </span>{t.success_criteria}</div>
              <div className="text-[12px] text-faint mt-1">Environment: {t.environment}</div>
              <div className="flex flex-wrap gap-1 mt-1">
                {parseJsonList(t.failure_modes).map((f) => <Link key={f} to={`/failures#${f}`} className="link-ink no-underline"><Badge>{f.replace(/_/g, " ")}</Badge></Link>)}
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Patterns({ patterns }: { patterns: any[] }) {
  return (
    <Card title="Related architecture patterns" actions={<Link to="/architecture" className="text-[12px]">Architecture Intelligence →</Link>}>
      {patterns.length === 0 ? <Empty title="No related patterns" /> : (
        <ul className="space-y-2">
          {patterns.map((p) => (
            <li key={p.id}>
              <div className="flex flex-wrap items-center gap-1.5"><span className="font-medium">{p.name}</span><Badge>{p.area}</Badge></div>
              <div className="text-dim text-[12.5px]">{p.summary}</div>
              <div className="text-faint text-[11.5px]">maturity: {p.maturity}</div>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-3"><Note>Patterns are an analyst catalogue of general approaches, not claims about any competitor's internals.</Note></div>
    </Card>
  );
}
