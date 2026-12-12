import { Bot, RefreshCw } from "lucide-react";
import { useMemo, useState } from "react";
import { Badge, Button, Card, CategoryPill, Input, Note, PageHeader, Q, Select, SourceLink } from "../components/ui";
import { Fig, Hero, PickBars } from "../components/viz";
import { useApi, useApiMutation } from "../lib/api";
import { fmtAgo, fmtDate } from "../lib/format";
import { Drawer, MutationError, TableWrap } from "./b/common";

type Quote = { text: string; url: string; testimonial?: boolean };
type Cell = {
  stated: boolean; value: any; quotes: Quote[]; testimonial_only?: boolean; pending_only?: boolean; pending?: Quote[];
  as_written?: string; category: string; status?: string; as_of?: string; since?: string; source_urls: string[];
  variants?: { stated: boolean; value: any; as_written?: string }[];
};
type Page = { url: string; status: string; detail?: string };
type NamedIn = { url: string; text: string; as_written: string; first_read?: string; own_site?: boolean; current_rules?: boolean; longer?: string; only_inside?: boolean };
type FoundViaRead = { at: string; pages: FoundViaPage[] };
type FoundViaPage = { url: string; status: string; names?: string[]; detail?: string };
type Inclusion = { tier: "builds_agents" | "is_an_agent" | null; words?: string | null; quotes: Quote[]; as_of?: string; category?: string; source_urls?: string[] };
type Company = {
  id: string; slug: string; name: string; maker?: string; maker_source?: string; kind?: string; pages: string[]; coverage?: Page[] | null; inclusion?: Inclusion | null;
  found_via?: { quotes: NamedIn[]; near_misses?: NamedIn[]; as_of?: string; since?: string; category?: string } | null;
  cells: Record<string, Cell>; changes: number; stated: number; customer_quoted: number; in_progress: number; read_at?: string | null;
};
type Dim = { id: string; label: string; description: string };
type Matrix = {
  title: string; selection: string; kind_note?: string; discovered_via: string[]; found_via_read?: FoundViaRead | null; dimensions: Dim[]; companies: Company[];
  last_read?: string | null; last_change?: string | null; note: string; method: string;
};
type Change = {
  entity_id: string; name: string; key: string; change_type: string; old_value?: string | null; new_value?: string | null;
  detected_at: string; source_urls: string[]; kind: "vendor_change" | "first_recorded" | "reassessed" | "alternating" | "reworded";
};

const SHORT: Record<string, string> = {
  describe_to_build: "Describe → set up", visual_builder: "Visual builder", lives_in_chat: "In Slack / Teams", integrations: "Integrations",
  triggers: "Schedules / triggers", memory: "Memory", browser_computer: "Browser / computer", mcp: "MCP", human_approval: "Approvals",
  self_host_open: "Self-host / OSS", model_choice: "Several models", compliance: "Compliance", free_start: "Free start",
  entry_price: "Lowest price", lifecycle: "Lifecycle",
};
const KIND_LABEL: Record<Change["kind"], string> = { vendor_change: "vendor change", first_recorded: "first recorded", reassessed: "re-assessed", alternating: "varies between reads", reworded: "reworded" };
const KIND_HELP: Record<Change["kind"], string> = {
  vendor_change: "A later read of the same pages, with the same method, found something different.",
  first_recorded: "The first time this cell was read. Not a change by the vendor.",
  reassessed: "The reading method or the list of pages changed. Not a change by the vendor.",
  alternating: "The page went back to a value it showed recently: likely an A/B test or a page variant, not a decision.",
  reworded: "Same assessment, different wording on the page: a copy edit or a page variant. Not a vendor change.",
};

function priceText(v: any): string {
  if (!v) return "";
  if (v.text) return v.text;
  return `${v.currency}${v.amount % 1 ? v.amount.toFixed(2) : v.amount}/${v.per === "month" ? "mo" : v.per}`;
}

function valueText(dim: string, c?: Cell): string {
  if (!c) return "·";
  if (!c.stated) return c.pending_only ? "◐" : "—";
  if (dim === "integrations" && c.value != null) return c.as_written ?? String(c.value);
  if (dim === "entry_price" && c.value) return priceText(c.value);
  if (dim === "lifecycle") return "notice";
  return c.testimonial_only ? "✓*" : "✓";
}

function variantText(dim: string, v: { stated: boolean; value: any; as_written?: string }): string {
  if (!v.stated) return "not stated";
  if (dim === "entry_price" && v.value) return priceText(v.value);
  if (dim === "integrations" && v.value != null) return v.as_written ?? String(v.value);
  return "stated";
}

function cellState(c?: Cell): string {
  if (!c) return "not read yet";
  if (c.variants?.length) return (c.stated ? "stated" : "not stated on pages read") + ", varies between reads";
  if (c.stated) return c.testimonial_only ? "only in a customer quote" : "stated";
  return c.pending_only ? "said to be in progress" : "not stated on pages read";
}

function parseChange(v?: string | null): string {
  if (!v) return "—";
  const m = v.match(/^\[(\w+)\] (.*)$/s);
  try {
    const o = JSON.parse(m ? m[2] : v);
    const head = o.stated ? (o.testimonial_only ? "customer quote" : "stated") : o.pending_only ? "in progress" : "not stated";
    const val = o.value == null ? "" : typeof o.value === "object" ? ` ${priceText(o.value)}` : ` ${o.as_written ?? o.value}`;
    const q = o.quotes?.[0]?.text ? ` — “${String(o.quotes[0].text).slice(0, 90)}${String(o.quotes[0].text).length > 90 ? "…" : ""}”` : "";
    return head + val + q;
  } catch { return v.slice(0, 120); }
}

export default function AgentBuilders() {
  const q = useApi<Matrix>("/api/landscapes/agent_builders");
  const [showAll, setShowAll] = useState(false);
  const kinds = showAll ? "vendor_change,first_recorded,reassessed,alternating,reworded" : "vendor_change";
  const ch = useApi<{ items: Change[] }>(`/api/landscapes/agent_builders/changes?limit=40&kinds=${kinds}`);
  const refresh = useApiMutation("POST", () => "/api/landscapes/agent_builders/refresh", ["/api/jobs"]);
  const [text, setText] = useState("");
  const [need, setNeed] = useState("");
  const [sel, setSel] = useState<{ co: Company; dim: Dim | null } | null>(null);  // dim null: the company itself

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
            && (!need || (c.cells[need]?.stated && !c.cells[need]?.testimonial_only)));
          const notices = d.companies.filter((c) => c.cells.lifecycle?.stated);
          const read = d.companies.filter((c) => c.read_at || Object.keys(c.cells).length);
          return (
            <div className="space-y-4">
              <Note>
                {d.note} <b>Selection:</b> {d.selection}{" "}
                Found via {d.discovered_via.map((u, i) => {
                  const p = d.found_via_read?.pages.find((x) => x.url === u);
                  return <span key={u}>{i ? ", " : ""}<SourceLink url={u} />{p ? <span className="text-faint" data-testid="found-via-status"> ({foundViaText(p, d.companies.length)})</span> : null}</span>;
                })}.
                {d.kind_note ? <> {d.kind_note}</> : null}
              </Note>
              <div className="flex flex-wrap items-end gap-x-12 gap-y-6" data-testid="builder-kpis">
                <Hero value={d.companies.length}>companies compared<div className="text-[12px] text-faint">{read.length} read so far</div></Hero>
                <div className="grid grid-cols-3 gap-x-8 gap-y-5 flex-1 min-w-[280px]">
                  <Fig n={d.companies.reduce((a, c) => a + c.stated, 0)} label="vendor statements"
                    hint={`quoted across ${d.dimensions.length} dimensions; ${d.companies.reduce((a, c) => a + c.customer_quoted, 0)} more only in customer quotes`} />
                  <Fig n={notices.length} label="lifecycle notices" hint="shutdown, wind-down, acquisition or rename" />
                  <Fig n={d.last_read ? fmtAgo(d.last_read) : "never"} label="last read" hint={d.last_change ? `last cell change ${fmtDate(d.last_change)}` : "queue a refresh"} />
                </div>
              </div>
              <Card title="What vendors state about themselves"
                subtitle={`Companies whose own pages state each thing, out of ${d.companies.length}. A customer quote shown on a vendor page is not counted. Click a row to show only those companies in the table below.`}>
                <PickBars active={need} onPick={(k) => setNeed(need === k ? "" : k)}
                  items={d.dimensions.map((x) => ({ key: x.id, label: SHORT[x.id] ?? x.label, value: d.companies.filter((c) => c.cells[x.id]?.stated && !c.cells[x.id]?.testimonial_only).length }))} />
                <p className="mt-3 text-[11.5px] text-faint leading-relaxed">A short bar means few of these vendors' pages say it. Pages that could not be read, and things a page leaves out, count as not stated, so it is not a count of who offers it.</p>
              </Card>
              {notices.length > 0 && (
                <Card title="Lifecycle notices" subtitle="Quoted from the product's own page">
                  <ul className="space-y-2 text-[13px]">
                    {notices.map((c) => {
                      const l = c.cells.lifecycle;
                      return (
                        <li key={c.id} className="flex flex-wrap gap-x-2 gap-y-1 items-center">
                          <b>{c.name}</b>: “{l.quotes[0]?.text}” <SourceLink url={l.quotes[0]?.url} label={pageLabel(l.quotes[0]?.url ?? "")} />
                          <CategoryPill category={l.category} />{l.as_of && <span className="text-faint text-[12px]">as of {l.as_of}</span>}
                        </li>
                      );
                    })}
                  </ul>
                </Card>
              )}
              <Card pad={false} title="Comparison"
                subtitle="✓ stated on the vendor's pages · ✓* only in a customer quote on those pages · ◐ the vendor says it is in progress or coming · ~ varies between reads · — not stated on the pages read · · not read yet. Prices and counts are shown as the vendor wrote them. Select a cell for the quotes."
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
                          <button type="button" onClick={() => setSel({ co: c, dim: null })} aria-label={`${c.name}: why it is listed`}
                            title="Why it is listed: the analyst's selection, and what the vendor's own pages say" className="font-medium text-left hover:underline">{c.name}</button>
                          <div className="text-[11.5px] text-faint" title="Analyst label, not evidence">{c.kind}{c.changes ? ` · ${c.changes} vendor change${c.changes > 1 ? "s" : ""}` : ""}</div>
                        </td>
                        {d.dimensions.map((x) => {
                          const cell = c.cells[x.id];
                          return (
                            <td key={x.id} className="text-center p-0">
                              <button type="button" onClick={() => setSel({ co: c, dim: x })}
                                aria-label={`${c.name}, ${x.label}: ${cellState(cell)}`}
                                style={cell?.stated && x.id !== "lifecycle" ? { color: cell.testimonial_only ? "var(--dim)" : "var(--viz)", fontWeight: cell.testimonial_only ? undefined : 600 } : undefined}
                                className={`w-full px-2 py-1.5 num whitespace-nowrap hover:bg-panel2 ${!cell || (!cell.stated && !cell.pending_only) ? "text-faint"
                                  : cell.pending_only ? "text-dim" : x.id === "lifecycle" ? "text-ink font-semibold underline decoration-dotted underline-offset-4" : ""}`}>
                                {valueText(x.id, cell)}{cell?.variants?.length ? <sup className="text-ink font-semibold ml-0.5" title="varies between reads">~</sup> : null}
                              </button>
                            </td>
                          );
                        })}
                      </tr>))}
                    </tbody>
                  </table>
                </TableWrap>
              </Card>
              <Card title="What changed" subtitle={showAll ? "All entries, including first reads and re-assessments after a method change." : "Vendor changes only: a later read of the same pages, with the same method, found something different. Old values are kept."}
                actions={<label className="inline-flex items-center gap-1.5 text-[12.5px] text-dim">
                  <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> include first reads, re-assessments and rewordings</label>}>
                <Q q={ch} rows={4}>
                  {(cd) => !cd.items.length ? <div className="text-[13px] text-dim">No vendor changes yet. A change appears when a later read of the same pages finds different wording, prices or status.</div> : (
                    <ul className="space-y-1.5 text-[12.5px]" data-testid="landscape-changes">
                      {cd.items.map((x, i) => (
                        <li key={i}><span className="text-faint">{fmtDate(x.detected_at)}</span> · <b>{x.name}</b> · {SHORT[x.key.split(":")[1]] ?? x.key} ·{" "}
                          <Badge title={KIND_HELP[x.kind]}>{KIND_LABEL[x.kind]}</Badge>{" "}
                          {x.change_type === "changed" ? <span>{parseChange(x.old_value)} → {parseChange(x.new_value)}</span> : <span>{parseChange(x.new_value)}</span>}
                          {x.source_urls?.[0] ? <> <SourceLink url={x.source_urls[0]} label={pageLabel(x.source_urls[0])} /></> : null}</li>
                      ))}
                    </ul>)}
                </Q>
              </Card>
              <CellDrawer sel={sel} fv={d.found_via_read ?? null} onClose={() => setSel(null)} />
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

function QuoteList({ quotes, testid }: { quotes: Quote[]; testid?: string }) {
  return (
    <div className="space-y-3" data-testid={testid}>
      {quotes.map((qt, i) => (
        <blockquote key={i} className="border-l-2 border-line pl-3">
          <div>“{qt.text}”{qt.testimonial ? <span className="text-faint"> (customer quote shown on the vendor's page)</span> : null}</div>
          <div className="mt-1"><SourceLink url={qt.url} label={pageLabel(qt.url)} /></div>
        </blockquote>
      ))}
    </div>
  );
}

function foundViaText(p: FoundViaPage, total: number): string {
  if (p.status !== "ok") return `not read: ${p.detail ?? p.status.replace(/_/g, " ")}`;
  const n = p.names?.length ?? 0;
  return n ? `${n} of the ${total} listed matched as written` : "none of the listed matched as written";
}

function FoundVia({ co, fv }: { co: Company; fv: FoundViaRead | null }) {
  const f = co.found_via;
  const notRead = new Set((fv?.pages ?? []).filter((p) => p.status !== "ok").map((p) => p.url));
  const anyRead = (fv?.pages ?? []).some((p) => p.status === "ok");
  const whose = (q: NamedIn) => (q.own_site ? `${co.name}'s own page` : "a third-party page");
  return (
    <div data-testid="found-via-named" className="space-y-2">
      <div className="flex flex-wrap gap-2 items-center">
        <span className="font-medium">Named on the “Found via” pages</span>
        {f?.category ? <CategoryPill category={f.category} /> : null}
      </div>
      {!f ? (
        <div className="text-dim">{fv && !anyRead ? `None of the “Found via” pages could be read on the last refresh (${fv.at.slice(0, 10)}).`
          : "Those pages have not been read yet."}</div>
      ) : f.quotes.length ? (
        <>
          <div className="text-dim">Where the name appears, quoted. These pages show where the name was found, not what the product can do.</div>
          <div className="space-y-3" data-testid="found-via-quotes">
            {f.quotes.map((q, i) => (
              <blockquote key={i} className="border-l-2 border-line pl-3">
                <div>“{q.text}”</div>
                <div className="mt-1 text-faint text-[12px]">
                  <SourceLink url={q.url} label={pageLabel(q.url)} /> · {whose(q)}{q.first_read ? ` · first matched on this page ${q.first_read}` : ""}
                  {notRead.has(q.url) ? " · this page could not be read on the last refresh, so this is what it said before" : ""}
                  {q.current_rules === false ? " · matched under earlier matching rules" : ""}
                </div>
              </blockquote>
            ))}
          </div>
        </>
      ) : anyRead ? (
        <div>Not matched as written on the “Found via” pages that could be read. The naming rule is narrow (the name as written; a
          one-word name also needs a product cue next to it), so a page may still mention it in another way.</div>
      ) : (
        <div>No “Found via” page could be read on the last refresh{fv ? ` (${fv.at.slice(0, 10)})` : ""}, and none matched it on earlier reads.</div>
      )}
      {f?.near_misses?.length ? (
        <div data-testid="found-via-near-misses" className="space-y-2">
          {f.near_misses.map((q, i) => (
            <div key={i} className="text-dim">
              {q.only_inside
                ? <>“{q.as_written}” appears on <SourceLink url={q.url} label={pageLabel(q.url)} /> only as part of “{q.longer}”,</>
                : <>On <SourceLink url={q.url} label={pageLabel(q.url)} />, “{q.as_written}” was found inside “{q.longer}” (its other mentions
                  there did not meet the naming rule),</>}{" "}
              which may be a different name altogether (another product, company or person), so it is not counted: “{q.text}”
              {notRead.has(q.url) ? <span className="text-faint"> (this page could not be read on the last refresh, so this is what it said before)</span> : null}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function InclusionNote({ co, fv }: { co: Company; fv: FoundViaRead | null }) {
  const inc = co.inclusion;
  const life = co.cells.lifecycle;
  return (
    <div data-testid="inclusion" className="space-y-2">
      <div className="font-medium">Why it is listed</div>
      <div className="text-dim">It is in the list by the analyst's selection (see “Found via”), which is not evidence.</div>
      {!inc ? <div className="text-dim">Its pages have not been read yet.</div> : inc.quotes.length ? (
        <>
          <div className="flex flex-wrap gap-2 items-center">
            {inc.category ? <CategoryPill category={inc.category} /> : null}
            <span className="text-dim">{inc.tier === "builds_agents" ? "Its own pages say you can build agents with it:"
              : `Its own pages describe it with the words “${inc.words ?? "AI agent"}”:`}</span>
          </div>
          <QuoteList quotes={inc.quotes} testid="inclusion-quotes" />
          {inc.as_of ? <div className="text-faint">as of {inc.as_of}</div> : null}
        </>
      ) : (
        <div>No sentence on the pages read met the quoting rule. The rule needs a sentence that names {co.name} (or is a headline in its own voice)
          and says you build agents with it or that it is an AI agent, employee, teammate or assistant. This is a narrow pattern, so it does
          not mean the pages or the product say otherwise.</div>
      )}
      <FoundVia co={co} fv={fv} />
      {life?.stated ? (
        <div>
          <div className="font-medium mb-1">Lifecycle notice on its pages</div>
          <QuoteList quotes={life.quotes} testid="inclusion-lifecycle" />
        </div>
      ) : null}
    </div>
  );
}

function CellDrawer({ sel, fv, onClose }: { sel: { co: Company; dim: Dim | null } | null; fv: FoundViaRead | null; onClose: () => void }) {
  const cell = useMemo(() => (sel?.dim ? sel.co.cells[sel.dim.id] : undefined), [sel]);
  const pages: Page[] = sel ? (sel.co.coverage ?? sel.co.pages.map((u) => ({ url: u, status: "not read yet" }))) : [];
  const nRead = pages.filter((p) => p.status === "ok").length;
  return (
    <Drawer open={!!sel} onClose={onClose} title={sel ? (sel.dim ? `${sel.co.name} · ${sel.dim.label}` : sel.co.name) : ""}>
      {sel && (
        <div className="space-y-4 text-[13px]">
          {!sel.dim ? <InclusionNote co={sel.co} fv={fv} /> : <div className="text-dim">{sel.dim.description}</div>}
          {!sel.dim ? null : !cell ? <div>Not read yet. Queue a refresh to read {sel.co.name}'s pages.</div> : (
            <>
              <div className="flex flex-wrap gap-2 items-center">
                <CategoryPill category={cell.category} />
                <Badge>{cell.stated ? (cell.testimonial_only ? "only in a customer quote" : "stated by the vendor") : cell.pending_only ? "the vendor says it is in progress" : `not stated on the ${nRead} page${nRead === 1 ? "" : "s"} read`}</Badge>
                {cell.as_of && <span className="text-faint">as of {cell.as_of}</span>}
                {cell.since && <span className="text-faint">· unchanged since {fmtDate(cell.since)}</span>}
              </div>
              {cell.variants?.length ? (
                <Note>This cell has varied between reads in the last 30 days ({cell.variants.map((v) => variantText(sel.dim!.id, v)).join(" / ")}).
                  The vendor's page likely shows variants (an A/B test or region); the latest read is shown.</Note>
              ) : null}
              {cell.stated ? <QuoteList quotes={cell.quotes} testid="cell-quotes" /> : !cell.pending_only ? (
                <div>None of the {nRead} page{nRead === 1 ? "" : "s"} read states it. That does not mean {sel.co.name} lacks it: check its documentation before concluding.
                  {pages.length > nRead ? " Some listed pages could not be read this time (see below)." : ""}</div>
              ) : null}
              {cell.pending?.length ? (
                <div>
                  <div className="font-medium mb-1">{cell.stated ? "Also said to be in progress or coming" : "Said to be in progress or coming (not counted as stated)"}</div>
                  <QuoteList quotes={cell.pending} testid="cell-pending" />
                </div>
              ) : null}
            </>
          )}
          <div>
            <div className="font-medium mb-1">Pages checked{sel.co.read_at ? <span className="text-faint font-normal"> · last read {fmtDate(sel.co.read_at)}</span> : null}</div>
            <ul className="space-y-1">
              {pages.map((p) => (
                <li key={p.url} className="flex gap-2 items-center flex-wrap"><SourceLink url={p.url} label={pageLabel(p.url)} /><Badge>{p.status.replace(/_/g, " ")}</Badge>{p.detail ? <span className="text-faint break-all">{p.detail}</span> : null}</li>
              ))}
            </ul>
          </div>
          {sel.co.maker ? (
            <div className="text-dim">Maker: {sel.co.maker}{sel.co.maker_source ? <> (<SourceLink url={sel.co.maker_source} label={pageLabel(sel.co.maker_source)} />)</> : " (analyst label)"}. The label “{sel.co.kind}” is the analyst's, not evidence.</div>
          ) : null}
        </div>
      )}
    </Drawer>
  );
}
