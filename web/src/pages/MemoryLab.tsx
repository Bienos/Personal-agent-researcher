import { Brain, FlaskConical, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Chart } from "../components/Chart";
import { useEvidence } from "../components/Evidence";
import { BookmarkButton } from "../components/Actions";
import { Badge, Button, Card, CategoryPill, Empty, Input, Note, PageHeader, Q, Select, SourceLink, Stat, StatusPill, Tabs } from "../components/ui";
import { useApi } from "../lib/api";
import { fmtDate, PALETTE, STATUS_META } from "../lib/format";
import { parseJsonList, TableWrap } from "./b/common";

type Topic = "memory" | "proactive";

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
  return (
    <Q q={q} rows={8}>
      {(d) => {
        const statusCounts: Record<string, number> = {};
        for (const r of d.records) statusCounts[r.status ?? "unknown"] = (statusCounts[r.status ?? "unknown"] ?? 0) + 1;
        const products = Object.keys(d.status_by_product ?? {}).length;
        const strong = (statusCounts.verified ?? 0) + (statusCounts.documented ?? 0);
        return (
          <div className="space-y-4">
            <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
              <Stat label="Capability records" value={d.records.length} hint={`${products} products`} />
              <Stat label="Documented or verified" value={strong} hint={`${statusCounts.verified ?? 0} independently observed`} />
              <Stat label="Research papers" value={d.papers.length} hint={`${Object.keys(d.paper_tracks ?? {}).length} tracks`} />
              <Stat label="User reports" value={d.feedback.length} hint="selected public reports" />
              <Stat label="Lab tasks" value={d.lab_tasks.length} hint={`${d.patterns.length} related patterns`} />
            </div>
            <RecordsTable records={d.records} topic={topic} />
            <div className="grid lg:grid-cols-2 gap-4">
              <Card title="Status distribution" subtitle="Current capability records by evidence status (unknown ≠ unsupported)">
                <StatusChart counts={statusCounts} />
              </Card>
              <Card title="Products by strongest status" subtitle="Per-product record counts, stacked by status (top 20 by records)">
                <ProductStatusChart byProduct={d.status_by_product ?? {}} />
              </Card>
            </div>
            <Papers papers={d.papers} tracks={d.paper_tracks ?? {}} />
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

function RecordsTable({ records, topic }: { records: any[]; topic: Topic }) {
  const [status, setStatus] = useState("");
  const [tier, setTier] = useState("");
  const [text, setText] = useState("");
  const ev = useEvidence();
  const tiers = [...new Set(records.map((r) => r.tier).filter(Boolean))].sort();
  const statuses = [...new Set(records.map((r) => r.status ?? "unknown"))].sort((a, b) => (STATUS_META[a]?.rank ?? 9) - (STATUS_META[b]?.rank ?? 9));
  const t = text.toLowerCase();
  const rows = records.filter((r) => (!status || (r.status ?? "unknown") === status) && (!tier || r.tier === tier) &&
    (!t || `${r.name} ${r.attribute} ${r.value}`.toLowerCase().includes(t)))
    .sort((a, b) => (STATUS_META[a.status]?.rank ?? 9) - (STATUS_META[b.status]?.rank ?? 9) || a.name.localeCompare(b.name));
  return (
    <Card pad={false} title={`Per-product ${topic === "memory" ? "memory" : "proactivity / autonomy"} records`}
      subtitle="Click a row's evidence button to open all observations and sources for that product's domain"
      actions={<span className="text-faint text-[12px]">{rows.length} of {records.length}</span>}>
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
                    <td className="whitespace-nowrap"><Link to={`/competitors/${slug}`}>{r.name}</Link></td>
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

function StatusChart({ counts }: { counts: Record<string, number> }) {
  const keys = Object.keys(counts).sort((a, b) => (STATUS_META[a]?.rank ?? 9) - (STATUS_META[b]?.rank ?? 9));
  if (!keys.length) return <Empty title="No records" />;
  return (
    <Chart height={240} ariaLabel="Capability record count by status"
      option={{
        tooltip: { trigger: "axis" },
        xAxis: { type: "value" },
        yAxis: { type: "category", data: keys.map((k) => STATUS_META[k]?.label ?? k), inverse: true },
        series: [{ type: "bar", data: keys.map((k) => ({ value: counts[k], itemStyle: { color: STATUS_META[k]?.color ?? "#64748b" } })), barMaxWidth: 18, label: { show: true, position: "right" } }],
      }} />
  );
}

function ProductStatusChart({ byProduct }: { byProduct: Record<string, Record<string, number>> }) {
  const prods = Object.entries(byProduct)
    .map(([p, c]) => ({ p, c, n: Object.values(c).reduce((a, b) => a + b, 0), best: Math.min(...Object.keys(c).map((s) => STATUS_META[s]?.rank ?? 9)) }))
    .sort((a, b) => a.best - b.best || b.n - a.n).slice(0, 20);
  const statuses = [...new Set(prods.flatMap((x) => Object.keys(x.c)))].sort((a, b) => (STATUS_META[a]?.rank ?? 9) - (STATUS_META[b]?.rank ?? 9));
  if (!prods.length) return <Empty title="No products" />;
  return (
    <Chart height={Math.max(240, prods.length * 18 + 60)} ariaLabel="Per-product records stacked by status"
      option={{
        tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
        legend: { top: 0 },
        grid: { top: 30 },
        xAxis: { type: "value", minInterval: 1 },
        yAxis: { type: "category", data: prods.map((x) => x.p.length > 28 ? x.p.slice(0, 27) + "…" : x.p), inverse: true, axisLabel: { fontSize: 10 } },
        series: statuses.map((s) => ({
          type: "bar", stack: "s", name: STATUS_META[s]?.label ?? s, itemStyle: { color: STATUS_META[s]?.color ?? "#64748b" },
          data: prods.map((x) => x.c[s] ?? 0), barMaxWidth: 14,
        })),
      }} />
  );
}

function Papers({ papers, tracks }: { papers: any[]; tracks: Record<string, number> }) {
  const [track, setTrack] = useState("");
  const [text, setText] = useState("");
  const [limit, setLimit] = useState(30);
  const t = text.toLowerCase();
  const list = useMemo(() => papers.filter((p) => (!track || p.track === track) && (!t || `${p.title} ${p.authors ?? ""}`.toLowerCase().includes(t))), [papers, track, t]);
  const tr = Object.entries(tracks).sort((a, b) => b[1] - a[1]);
  return (
    <Card title="Research papers by track" subtitle="Click a bar to filter. Counts are papers in the knowledge base for this topic; list shows the most recent retrieved set.">
      <div className="grid lg:grid-cols-5 gap-4">
        <div className="lg:col-span-2">
          {tr.length ? (
            <Chart height={Math.max(200, tr.length * 26 + 40)} ariaLabel="Paper count by research track"
              onEvents={{ click: (e: any) => setTrack(track === e.name ? "" : e.name) }}
              option={{
                tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
                xAxis: { type: "value" },
                yAxis: { type: "category", data: tr.map(([k]) => k), inverse: true },
                series: [{ type: "bar", data: tr.map(([k, v], i) => ({ value: v, itemStyle: { color: track && track !== k ? "#64748b55" : PALETTE[i % PALETTE.length] } })), barMaxWidth: 16, label: { show: true, position: "right" } }],
              }} />
          ) : <Empty title="No tracks" />}
        </div>
        <div className="lg:col-span-3">
          <div className="flex flex-wrap gap-2 items-center mb-2">
            <div className="relative">
              <Search size={13} className="absolute left-2 top-2.5 text-faint" />
              <Input aria-label="Search papers" placeholder="Search titles / authors" value={text} onChange={(e) => { setText(e.target.value); setLimit(30); }} className="pl-7 w-64" />
            </div>
            <Select label="Track" value={track} onChange={(v) => { setTrack(v); setLimit(30); }} options={[{ value: "", label: "All tracks" }, ...tr.map(([k]) => ({ value: k, label: k }))]} />
            <span className="text-faint text-[12px]">{list.length} papers</span>
          </div>
          <ul className="divide-y divide-line max-h-[420px] overflow-y-auto scroll-thin">
            {list.slice(0, limit).map((p) => (
              <li key={p.id} className="py-1.5 flex items-start gap-2">
                <div className="flex-1 min-w-0">
                  <Link to={`/library?doc=${encodeURIComponent(p.id)}`} className="text-[13px] hover:underline">{p.title}</Link>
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
            <li key={f.id} className="border border-line rounded-lg p-2.5">
              <div className="flex flex-wrap items-center gap-1.5 mb-1">
                {f.product_id && <Link to={`/competitors/${f.product_id}`}><Badge>{f.product_id}</Badge></Link>}
                <Badge color={f.polarity > 0 ? "#16a34a" : f.polarity < 0 ? "#dc2626" : "#d97706"}>{f.sentiment ?? "—"}</Badge>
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
                {t.longitudinal ? <Badge color="#7c3aed">longitudinal</Badge> : null}
                {t.sensitive ? <Badge color="#dc2626">sensitive</Badge> : null}
              </div>
              <div className="text-[12.5px]"><span className="text-faint">Prompt: </span>{t.prompt}</div>
              <div className="text-[12.5px]"><span className="text-faint">Success: </span>{t.success_criteria}</div>
              <div className="text-[12px] text-faint mt-1">Environment: {t.environment}</div>
              <div className="flex flex-wrap gap-1 mt-1">
                {parseJsonList(t.failure_modes).map((f) => <Link key={f} to={`/failures#${f}`} className="no-underline"><Badge color="#d97706">{f.replace(/_/g, " ")}</Badge></Link>)}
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
