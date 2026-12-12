import { Bookmark, Download, Eye, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ExportButton } from "../components/Actions";
import { Badge, Button, Card, Empty, Input, Note, PageHeader, Q, Select } from "../components/ui";
import { Fig, Hero } from "../components/viz";
import { useApi, useApiMutation } from "../lib/api";
import { fmtDate } from "../lib/format";
import { groupBy, MutationError, TableWrap } from "./b/common";

/** Where each saved-view workspace lives, so a view can be opened in context. */
const WORKSPACE_ROUTE: Record<string, string> = {
  library: "/library", capabilities: "/capabilities", competitors: "/competitors", market: "/market", evolution: "/evolution",
  consumers: "/consumers", failures: "/failures", opportunities: "/opportunities", benchmarks: "/benchmarks", graph: "/graph",
  economics: "/economics", "open-source": "/open-source", strategy: "/strategy", "research-ops": "/research-ops",
};

const DATASETS: [string, string][] = [
  ["products", "Tracked products and their attributes"],
  ["observations", "All capability/attribute records incl. history (temporal)"],
  ["changes", "Detected changes between ingests"],
  ["scores", "Benchmark scores"],
  ["feedback", "Selected public user reports"],
  ["sources", "Source registry with quality ratings"],
  ["findings", "Research findings with sources"],
  ["opportunities", "Opportunity radar items and factors"],
  ["decisions", "Decision journal"],
  ["eval_runs", "Evaluation Lab runs"],
];

function targetLink(type: string, id: string): string | null {
  switch (type) {
    case "product": return `/competitors/${id.replace(/^product:/, "")}`;
    case "document": case "paper": case "study": return `/library?doc=${encodeURIComponent(id)}`;
    case "opportunity": return `/opportunities`;
    case "recommendation": case "doddy": return `/doddy`;
    case "failure_mode": return `/failures#${id}`;
    case "decision": return `/strategy`;
    case "entity": return `/graph?center=${encodeURIComponent(id)}`;
    default: return id.includes(":") ? `/graph?center=${encodeURIComponent(id)}` : null;
  }
}

function Totals() {
  const b = useApi<any[]>("/api/bookmarks"), v = useApi<any[]>("/api/views");
  if (!b.data) return null;
  const types = new Set(b.data.map((x) => x.target_type)).size;
  return (
    <div className="flex flex-wrap items-end gap-x-12 gap-y-5 mb-5" data-testid="bookmarks-kpis">
      <Hero value={b.data.length}>bookmarks<div className="text-[12px] text-faint">{b.data.length ? `across ${types} record type${types === 1 ? "" : "s"}` : "none saved yet"}</div></Hero>
      <div className="grid grid-cols-2 gap-x-8">
        <Fig n={v.data?.length ?? "…"} label="saved views" hint={v.data?.length ? `in ${new Set(v.data.map((x) => x.workspace)).size} workspace${new Set(v.data.map((x) => x.workspace)).size === 1 ? "" : "s"}` : "none saved yet"} />
        <Fig n={DATASETS.length} label="dataset exports" hint="CSV or JSON" />
      </div>
    </div>
  );
}

export default function Bookmarks() {
  return (
    <div>
      <PageHeader icon={<Bookmark size={18} />} title="Bookmarks & Exports"
        subtitle="Records you bookmarked across workspaces, saved filter views, and raw dataset exports for offline analysis." />
      <Totals />
      <div className="space-y-4">
        <BookmarkList />
        <SavedViewList />
        <Card title={<span className="flex items-center gap-1.5"><Download size={13} />Dataset exports</span>}
          subtitle="Full tables as CSV or JSON, straight from the database (no filtering).">
          <div className="grid md:grid-cols-2 gap-x-6 gap-y-2">
            {DATASETS.map(([k, desc]) => (
              <div key={k} className="flex items-center justify-between gap-3 border-b border-line pb-2">
                <div><div className="num text-[12.5px] font-medium">{k}</div><div className="text-faint text-[11.5px]">{desc}</div></div>
                <ExportButton dataset={k} />
              </div>
            ))}
          </div>
          <div className="mt-3"><Note>Exports include evidence categories, tiers and source URLs where the table has them — keep them when sharing so claims stay traceable.</Note></div>
        </Card>
      </div>
    </div>
  );
}

function BookmarkList() {
  const q = useApi<any[]>("/api/bookmarks");
  const del = useApiMutation("DELETE", (b: { id: number }) => `/api/bookmarks/${b.id}`, ["/api/bookmarks"]);
  const [type, setType] = useState("");
  const [text, setText] = useState("");
  return (
    <Card pad={false} title={`Bookmarks${q.data ? ` (${q.data.length})` : ""}`}
      actions={q.data && q.data.length > 0 && (
        <div className="flex gap-2">
          <Input aria-label="Filter bookmarks" placeholder="Filter…" value={text} onChange={(e) => setText(e.target.value)} className="w-44" />
          <Select label="Type" value={type} onChange={setType} options={[{ value: "", label: "All" }, ...[...new Set(q.data.map((b) => b.target_type))].map((t) => ({ value: t, label: t }))]} />
        </div>
      )}>
      <div className="px-4 pt-2"><MutationError error={del.error} /></div>
      <Q q={q} rows={4} isEmpty={(d) => !d.length}
        empty={<Empty title="No bookmarks yet">Use the bookmark icon on documents, papers, repos and other records to collect them here.</Empty>}>
        {(d) => {
          const t = text.toLowerCase();
          const list = d.filter((b) => (!type || b.target_type === type) && (!t || `${b.label ?? ""} ${b.target_id} ${b.note ?? ""}`.toLowerCase().includes(t)));
          return (
            <TableWrap>
              <table className="data">
                <thead><tr><th>Item</th><th>Type</th><th>Note</th><th>Saved</th><th /></tr></thead>
                <tbody>
                  {list.map((b) => {
                    const to = targetLink(b.target_type, b.target_id);
                    return (
                      <tr key={b.id}>
                        <td className="min-w-[280px]">
                          {to ? <Link to={to} className="font-medium">{b.label || b.target_id}</Link> : <span className="font-medium">{b.label || b.target_id}</span>}
                          <div className="num text-faint text-[11px] break-all">{b.target_id}</div>
                        </td>
                        <td><Badge>{b.target_type}</Badge></td>
                        <td className="text-[12.5px] text-dim max-w-[320px]">{b.note || <span className="text-faint">—</span>}</td>
                        <td className="text-[12px] whitespace-nowrap">{fmtDate(b.created_at)}</td>
                        <td><Button size="sm" variant="ghost" disabled={del.isPending} onClick={() => del.mutate({ id: b.id })}><Trash2 size={12} /><span className="sr-only">Delete bookmark {b.label || b.target_id}</span></Button></td>
                      </tr>
                    );
                  })}
                  {list.length === 0 && <tr><td colSpan={5}><Empty title="No bookmarks match" /></td></tr>}
                </tbody>
              </table>
            </TableWrap>
          );
        }}
      </Q>
    </Card>
  );
}

function SavedViewList() {
  const q = useApi<any[]>("/api/views");
  const del = useApiMutation("DELETE", (b: { id: number }) => `/api/views/${b.id}`, ["/api/views"]);
  return (
    <Card title={`Saved views${q.data ? ` (${q.data.length})` : ""}`} subtitle="Filter states saved from workspaces. Load them from the “Saved views” menu in each workspace.">
      <MutationError error={del.error} />
      <Q q={q} rows={3} isEmpty={(d) => !d.length} empty={<Empty title="No saved views">Save a filter state from a workspace header to see it here.</Empty>}>
        {(d) => (
          <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-3">
            {Object.entries(groupBy(d, (v) => v.workspace)).sort().map(([ws, vs]) => (
              <div key={ws} className="border border-line rounded-lg">
                <div className="flex items-center justify-between px-3 py-2 border-b border-line bg-panel2 rounded-t-lg">
                  <span className="font-medium text-[12.5px]">{ws}</span>
                  {WORKSPACE_ROUTE[ws] && <Link to={WORKSPACE_ROUTE[ws]} className="text-[12px] inline-flex items-center gap-1"><Eye size={11} />Open workspace</Link>}
                </div>
                <ul className="divide-y divide-line">
                  {vs.map((v) => (
                    <li key={v.id} className="px-3 py-2 flex items-start gap-2">
                      <div className="flex-1 min-w-0">
                        <div className="text-[13px]">{v.name}</div>
                        <div className="num text-faint text-[11px] truncate" title={JSON.stringify(v.state)}>
                          {Object.entries(v.state ?? {}).filter(([, x]) => x !== "" && x !== null && !(Array.isArray(x) && !x.length)).map(([k, x]) => `${k}=${Array.isArray(x) ? x.join(",") : typeof x === "object" ? JSON.stringify(x) : x}`).join(" · ") || "no filters"}
                        </div>
                        <div className="text-faint text-[11px]">{fmtDate(v.created_at)}</div>
                      </div>
                      <Button size="sm" variant="ghost" disabled={del.isPending} onClick={() => del.mutate({ id: v.id })}><Trash2 size={12} /><span className="sr-only">Delete view {v.name}</span></Button>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        )}
      </Q>
    </Card>
  );
}
