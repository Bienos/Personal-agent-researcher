import { Bot, RefreshCw } from "lucide-react";
import { useMemo, useState } from "react";
import { Badge, Button, Card, CategoryPill, Input, Note, PageHeader, Q, Select, SourceLink, Stat } from "../components/ui";
import { useApi, useApiMutation } from "../lib/api";
import { fmtAgo, fmtDate } from "../lib/format";
import { Drawer, MutationError, TableWrap } from "./b/common";

type Quote = { text: string; url: string; testimonial?: boolean };
type Cell = { stated: boolean; value: any; quotes: Quote[]; testimonial_only?: boolean; category: string; as_of?: string; since?: string; source_urls: string[] };
type Company = { id: string; slug: string; name: string; maker?: string; kind?: string; pages: string[]; coverage?: { url: string; status: string; detail?: string }[] | null; cells: Record<string, Cell>; changes: number; stated: number };
type Dim = { id: string; label: string; description: string };
type Matrix = { title: string; selection: string; discovered_via: string[]; dimensions: Dim[]; companies: Company[]; last_observed?: string; note: string };

const SHORT: Record<string, string> = {
  describe_to_build: "Describe → set up", visual_builder: "Visual builder", lives_in_chat: "In Slack / Teams", integrations: "Integrations",
  triggers: "Schedules / triggers", memory: "Memory", browser_computer: "Browser / computer", mcp: "MCP", human_approval: "Approvals",
  self_host_open: "Self-host / OSS", model_choice: "Several models", compliance: "Certifications", free_start: "Free start",
  entry_price: "Lowest plan", lifecycle: "Lifecycle",
};

function valueText(dim: string, c?: Cell): string {
  if (!c) return "·";
  if (!c.stated) return "—";
  if (dim === "integrations" && typeof c.value === "number") return `${c.value.toLocaleString()}+`;
  if (dim === "entry_price" && c.value) return `${c.value.currency}${c.value.amount % 1 ? c.value.amount.toFixed(2) : c.value.amount}/${c.value.per === "month" ? "mo" : c.value.per}`;
  if (dim === "lifecycle") return "notice";
  return c.testimonial_only ? "✓*" : "✓";
}

function parseChange(v?: string | null): string {
  if (!v) return "—";
  const m = v.match(/^\[(\w+)\] (.*)$/s);
  try {
    const o = JSON.parse(m ? m[2] : v);
    const head = o.stated ? "stated" : "not stated";
    const val = o.value == null ? "" : typeof o.value === "object" ? ` ${o.value.currency ?? ""}${o.value.amount ?? ""}${o.value.per ? "/" + o.value.per : ""}` : ` ${o.value}`;
    const q = o.quotes?.[0]?.text ? ` — “${String(o.quotes[0].text).slice(0, 90)}”` : "";
    return head + val + q;
  } catch { return v.slice(0, 120); }
}

export default function AgentBuilders() {
  const q = useApi<Matrix>("/api/landscapes/agent_builders");
  const ch = useApi<{ items: any[] }>("/api/landscapes/agent_builders/changes?limit=40");
  const refresh = useApiMutation("POST", () => "/api/landscapes/agent_builders/refresh", ["/api/jobs"]);
  const [text, setText] = useState("");
  const [need, setNeed] = useState("");
  const [sel, setSel] = useState<{ co: Company; dim: Dim } | null>(null);

  return (
    <div>
      <PageHeader icon={<Bot size={18} />} title="Agent Builders"
        subtitle="Viktor and platforms where you create AI agents, compared only on what each vendor's own pages state."
        actions={<Button size="sm" onClick={() => refresh.mutate({})} disabled={refresh.isPending}>
          <RefreshCw size={14} /> {refresh.isPending ? "Queuing…" : "Re-read vendor pages"}</Button>} />
      {refresh.data ? <div className="mb-3 text-[12.5px] text-dim" role="status">Queued as job #{(refresh.data as any).id}; the worker re-reads every page (robots.txt honoured) and logs what changed.</div> : null}
      <MutationError error={refresh.error} />
      <Q q={q} rows={10}>
        {(d) => {
          const t = text.toLowerCase();
          const rows = d.companies.filter((c) => (!t || `${c.name} ${c.maker ?? ""} ${c.kind ?? ""}`.toLowerCase().includes(t))
            && (!need || c.cells[need]?.stated));
          const notices = d.companies.filter((c) => c.cells.lifecycle?.stated);
          const read = d.companies.filter((c) => Object.keys(c.cells).length);
          return (
            <div className="space-y-4">
              <Note>
                {d.note} <b>Selection:</b> {d.selection}{" "}
                Found via {d.discovered_via.map((u, i) => <span key={u}>{i ? ", " : ""}<SourceLink url={u} /></span>)}.
              </Note>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                <Stat label="Companies" value={d.companies.length} hint={`${read.length} read so far`} />
                <Stat label="Statements quoted" value={d.companies.reduce((a, c) => a + c.stated, 0)} hint={`across ${d.dimensions.length} dimensions`} />
                <Stat label="Lifecycle notices" value={notices.length} tone={notices.length ? "warn" : undefined} hint="shutdown, wind-down or rename" />
                <Stat label="Last observed" value={d.last_observed ? fmtAgo(d.last_observed) : "never"} hint={d.last_observed ? fmtDate(d.last_observed) : "queue a refresh"} />
              </div>
              {notices.length > 0 && (
                <Card title="Lifecycle notices" subtitle="Quoted from the company's own page">
                  <ul className="space-y-2 text-[13px]">
                    {notices.map((c) => (
                      <li key={c.id}><b>{c.name}</b>: “{c.cells.lifecycle.quotes[0]?.text}” <SourceLink url={c.cells.lifecycle.quotes[0]?.url} /></li>
                    ))}
                  </ul>
                </Card>
              )}
              <Card pad={false} title="Comparison" subtitle="✓ stated on the vendor's pages · ✓* only in a customer quote on those pages · — not stated on the pages checked · · not read yet. Select a cell for the quotes."
                actions={<div className="flex gap-2 items-end">
                  <Input aria-label="Filter companies" placeholder="Filter companies…" value={text} onChange={(e) => setText(e.target.value)} />
                  <Select label="Must state" value={need} onChange={setNeed} options={[{ value: "", label: "anything" }, ...d.dimensions.map((x) => ({ value: x.id, label: SHORT[x.id] ?? x.label }))]} />
                </div>}>
                <TableWrap>
                  <table className="data" data-testid="builder-matrix">
                    <thead><tr><th className="sticky left-0 bg-panel z-10">Company</th>
                      {d.dimensions.map((x) => <th key={x.id} title={x.description} className="text-center whitespace-nowrap">{SHORT[x.id] ?? x.label}</th>)}</tr></thead>
                    <tbody>{rows.map((c) => (
                      <tr key={c.id}>
                        <td className="sticky left-0 bg-panel z-10 min-w-[180px]">
                          <div className="font-medium">{c.name}</div>
                          <div className="text-[11.5px] text-faint">{c.kind}{c.changes ? ` · ${c.changes} change${c.changes > 1 ? "s" : ""} logged` : ""}</div>
                        </td>
                        {d.dimensions.map((x) => {
                          const cell = c.cells[x.id];
                          const v = valueText(x.id, cell);
                          return (
                            <td key={x.id} className="text-center p-0">
                              <button type="button" onClick={() => setSel({ co: c, dim: x })}
                                aria-label={`${c.name}, ${x.label}: ${!cell ? "not read yet" : cell.stated ? "stated" : "not stated on pages checked"}`}
                                className={`w-full px-2 py-1.5 num hover:bg-panel2 ${!cell || !cell.stated ? "text-faint" : x.id === "lifecycle" ? "text-amber-500 font-medium" : "text-emerald-600 dark:text-emerald-400"}`}>
                                {v}
                              </button>
                            </td>
                          );
                        })}
                      </tr>))}
                    </tbody>
                  </table>
                </TableWrap>
              </Card>
              <Card title="What changed" subtitle="Each refresh compares the vendor pages with the last observation; old values are kept.">
                <Q q={ch} rows={4}>
                  {(cd) => !cd.items.length ? <div className="text-[13px] text-dim">No changes yet. Changes appear after the second refresh that finds different wording, prices or status.</div> : (
                    <ul className="space-y-1.5 text-[12.5px]">
                      {cd.items.map((x, i) => (
                        <li key={i}><span className="text-faint">{fmtDate(x.detected_at)}</span> · <b>{x.name}</b> · {SHORT[x.key.split(":")[1]] ?? x.key} · <Badge>{x.change_type}</Badge>{" "}
                          {x.change_type === "changed" ? <span>{parseChange(x.old_value)} → {parseChange(x.new_value)}</span> : <span>{parseChange(x.new_value)}</span>}</li>
                      ))}
                    </ul>)}
                </Q>
              </Card>
              <CellDrawer sel={sel} onClose={() => setSel(null)} />
            </div>
          );
        }}
      </Q>
    </div>
  );
}

function pageLabel(u: string): string {
  try { const x = new URL(u); return x.host.replace(/^www\./, "") + (x.pathname === "/" ? "" : x.pathname.replace(/\/$/, "")); } catch { return u; }
}

function CellDrawer({ sel, onClose }: { sel: { co: Company; dim: Dim } | null; onClose: () => void }) {
  const cell = useMemo(() => sel?.co.cells[sel.dim.id], [sel]);
  return (
    <Drawer open={!!sel} onClose={onClose} title={sel ? `${sel.co.name} · ${sel.dim.label}` : ""}>
      {sel && (
        <div className="space-y-4 text-[13px]">
          <div className="text-dim">{sel.dim.description}</div>
          {!cell ? <div>Not read yet. Queue a refresh to read {sel.co.name}'s pages.</div> : (
            <>
              <div className="flex flex-wrap gap-2 items-center">
                <CategoryPill category={cell.category} />
                <Badge>{cell.stated ? (cell.testimonial_only ? "only in a customer quote" : "stated by the vendor") : "not stated on the pages checked"}</Badge>
                {cell.as_of && <span className="text-faint">as of {cell.as_of}</span>}
                {cell.since && <span className="text-faint">· unchanged since {fmtDate(cell.since)}</span>}
              </div>
              {cell.stated ? (
                <div className="space-y-3" data-testid="cell-quotes">
                  {cell.quotes.map((qt, i) => (
                    <blockquote key={i} className="border-l-2 border-line pl-3">
                      <div>“{qt.text}”{qt.testimonial ? <span className="text-faint"> (customer quote shown on the vendor's page)</span> : null}</div>
                      <div className="mt-1"><SourceLink url={qt.url} label={pageLabel(qt.url)} /></div>
                    </blockquote>
                  ))}
                </div>
              ) : (
                <div>None of these pages states it. That does not mean {sel.co.name} lacks it: check its documentation before concluding.</div>
              )}
            </>
          )}
          <div>
            <div className="font-medium mb-1">Pages checked</div>
            <ul className="space-y-1">
              {(sel.co.coverage ?? sel.co.pages.map((u) => ({ url: u, status: "not read yet" } as { url: string; status: string; detail?: string }))).map((p) => (
                <li key={p.url} className="flex gap-2 items-center"><SourceLink url={p.url} label={pageLabel(p.url)} /><Badge>{p.status.replace("_", " ")}</Badge>{p.detail ? <span className="text-faint">{p.detail}</span> : null}</li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </Drawer>
  );
}
