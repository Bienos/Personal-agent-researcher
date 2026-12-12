import { ChevronLeft, ChevronRight, Library, Search, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { BookmarkButton, SavedViews } from "../components/Actions";
import { Badge, Button, Card, Empty, Input, PageHeader, Q, SourceLink } from "../components/ui";
import { Hero, PickBars } from "../components/viz";
import { qs, useApi } from "../lib/api";
import { fmtDate } from "../lib/format";
import { Drawer, Json, KV, SectionTitle } from "./b/common";

const SIZE = 40;

export default function ResearchLibrary() {
  const [sp, setSp] = useSearchParams();
  const kind = sp.get("kind") ?? "";
  const track = sp.get("track") ?? "";
  const topic = sp.get("topic") ?? "";
  const q = sp.get("q") ?? "";
  const page = Math.max(1, Number(sp.get("page") ?? 1) || 1);
  const doc = sp.get("doc");
  const [text, setText] = useState(q);

  const set = (patch: Record<string, string | null>, resetPage = true) => {
    const n = new URLSearchParams(sp);
    for (const [k, v] of Object.entries(patch)) { if (v) n.set(k, v); else n.delete(k); }
    if (resetPage && !("page" in patch)) n.delete("page");
    setSp(n, { replace: false });
  };

  useEffect(() => { setText(q); }, [q]);
  useEffect(() => {
    const h = setTimeout(() => { if (text.trim() !== q) set({ q: text.trim() || null }); }, 400);
    return () => clearTimeout(h);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text]);

  const lib = useApi<any>(`/api/library?${qs({ kind, q, topic, track, page, size: SIZE })}`, { placeholderData: (p: any) => p } as any);

  return (
    <div>
      <PageHeader icon={<Library size={18} />} title="Research Library"
        subtitle="Papers, studies, benchmarks, repositories and discovered sources in the knowledge base. Search is hybrid (lexical + semantic) when a query is given."
        actions={<SavedViews workspace="library" state={{ kind, track, topic, q }}
          onLoad={(s: any) => set({ kind: s.kind || null, track: s.track || null, topic: s.topic || null, q: s.q || null })} />} />

      {lib.data && (
        <div className="mb-5" data-testid="library-kpis">
          <Hero value={lib.data.total.toLocaleString()}>
            documents{(kind || track || topic || q) ? " match the filters" : " in the knowledge base"}
            <div className="text-[12px] text-faint">{q ? "ranked by relevance to your search" : "newest published first"}</div>
          </Hero>
        </div>
      )}
      <div className="grid lg:grid-cols-[240px_1fr] gap-4">
        <aside className="space-y-3">
          <div className="relative">
            <Search size={13} className="absolute left-2 top-2.5 text-faint" />
            <Input aria-label="Search library" placeholder="Search (semantic)…" value={text} onChange={(e) => setText(e.target.value)} className="pl-7 w-full" />
          </div>
          {(kind || track || topic || q) && (
            <Button size="sm" variant="ghost" onClick={() => { setText(""); set({ kind: null, track: null, topic: null, q: null }); }}><X size={12} />Clear filters</Button>
          )}
          {lib.data?.facets && (
            <>
              <Facet title="Kind" values={lib.data.facets.kind} active={kind} onPick={(v) => set({ kind: v === kind ? null : v })} />
              <Facet title="Track (papers)" values={lib.data.facets.track} active={track} onPick={(v) => set({ track: v === track ? null : v })} />
              <Facet title="Topic (top 30)" values={lib.data.facets.topic} active={topic} onPick={(v) => set({ topic: v === topic ? null : v })} />
            </>
          )}
        </aside>

        <div className="min-w-0">
          <Q q={lib} rows={10} isEmpty={(d) => !d.items.length}
            empty={<Card><Empty title="No documents match">{q ? "Try a broader query or remove facet filters." : "Remove some filters."}</Empty></Card>}>
            {(d) => {
              const pages = Math.max(1, Math.ceil(d.total / SIZE));
              return (
                <Card pad={false}
                  title={<span>Results {q && <span className="text-faint font-normal">for “{q}”</span>}</span>}
                  actions={<Pager page={page} pages={pages} onPage={(p) => set({ page: String(p) }, false)} />}>
                  <ul className="divide-y divide-line">
                    {d.items.map((it: any) => (
                      <li key={it.id} className={`px-4 py-2.5 flex gap-3 items-start ${doc === it.id ? "bg-accent-soft" : ""}`}>
                        <div className="flex-1 min-w-0">
                          <button onClick={() => set({ doc: it.id }, false)} className="text-left font-medium text-[13.5px] hover:underline">{it.title}</button>
                          <div className="flex flex-wrap items-center gap-1.5 mt-1 text-[11.5px] text-faint">
                            <Badge>{it.kind}</Badge>
                            {it.track && <Badge>{it.track}</Badge>}
                            {it.topic && <span>{it.topic}</span>}
                            <span>· {fmtDate(it.published)}</span>
                            {it.venue && <span>· {it.venue}</span>}
                            {it.authors && <span className="truncate max-w-[360px]">· {it.authors.split("|").slice(0, 3).join(", ")}{it.authors.split("|").length > 3 ? " et al." : ""}</span>}
                          </div>
                          {it.summary && it.summary !== "Research paper" && <p className="text-dim text-[12.5px] mt-1 line-clamp-2">{it.summary}</p>}
                        </div>
                        <div className="flex items-center gap-1 shrink-0">
                          <SourceLink url={it.url} />
                          <BookmarkButton type="document" id={it.id} label={it.title} />
                        </div>
                      </li>
                    ))}
                  </ul>
                  <div className="flex justify-end px-4 py-2 border-t border-line">
                    <Pager page={page} pages={pages} onPage={(p) => set({ page: String(p) }, false)} />
                  </div>
                </Card>
              );
            }}
          </Q>
        </div>
      </div>

      <Drawer open={!!doc} onClose={() => set({ doc: null }, false)} title="Document"
        actions={doc ? <BookmarkButton type="document" id={doc} /> : undefined}>
        {doc && <DocDetail id={doc} />}
      </Drawer>
    </div>
  );
}

function Facet({ title, values, active, onPick }: { title: string; values: Record<string, number>; active: string; onPick: (v: string) => void }) {
  const [all, setAll] = useState(false);
  const entries = Object.entries(values ?? {}).sort((a, b) => b[1] - a[1]);
  const shown = all ? entries : entries.slice(0, 10);
  return (
    <div className="bg-panel border border-line rounded-xl p-3" data-testid={`facet-${title.split(" ")[0].toLowerCase()}`}>
      <SectionTitle>{title}</SectionTitle>
      <PickBars stacked active={active} onPick={onPick} items={shown.map(([k, n]) => ({ key: k, label: k, value: n }))} />
      {entries.length > 10 && <button className="text-[11.5px] text-accent mt-1" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${entries.length}`}</button>}
    </div>
  );
}

function Pager({ page, pages, onPage }: { page: number; pages: number; onPage: (p: number) => void }) {
  return (
    <div className="flex items-center gap-1.5 text-[12px]">
      <Button size="sm" disabled={page <= 1} onClick={() => onPage(page - 1)}><ChevronLeft size={12} /><span className="sr-only">Previous page</span></Button>
      <span className="num text-dim">{page} / {pages}</span>
      <Button size="sm" disabled={page >= pages} onClick={() => onPage(page + 1)}><ChevronRight size={12} /><span className="sr-only">Next page</span></Button>
    </div>
  );
}

const KNOWN_ATTRS = new Set(["tables", "limits", "method", "sample", "use", "level", "languages", "product_ids", "entities", "failure_modes", "themes", "meta"]);

function DocDetail({ id }: { id: string }) {
  const q = useApi<any>(`/api/documents/${encodeURIComponent(id)}`);
  return (
    <Q q={q} rows={8}>
      {(d) => {
        const a = d.attrs ?? {};
        const rest = Object.fromEntries(Object.entries(a).filter(([k]) => !KNOWN_ATTRS.has(k)));
        return (
          <div className="space-y-4">
            <div>
              <div className="flex flex-wrap gap-1.5 mb-1.5">
                <Badge>{d.kind}</Badge>{d.track && <Badge>{d.track}</Badge>}{d.origin && <Badge>origin: {d.origin}</Badge>}
              </div>
              <h3 className="text-[15px] font-semibold leading-snug">{d.title}</h3>
              {d.authors && <div className="text-dim text-[12.5px] mt-1">{d.authors.split("|").join(", ")}</div>}
              <div className="text-faint text-[12px] mt-0.5">{fmtDate(d.published)}{d.venue ? ` · ${d.venue}` : ""} · first seen {fmtDate(d.first_seen)}</div>
              {d.url && <div className="mt-1"><SourceLink url={d.url} label={d.url} /></div>}
            </div>
            {(d.body || d.summary) && (
              <div>
                <SectionTitle>Summary</SectionTitle>
                <p className="whitespace-pre-wrap text-[13px] leading-relaxed">{d.body || d.summary}</p>
              </div>
            )}
            {(a.method || a.sample || a.use || a.level || a.languages) && (
              <div>
                <SectionTitle>Study design</SectionTitle>
                {a.level && <KV k="Level">{a.level}</KV>}
                {a.method && <KV k="Method">{a.method}</KV>}
                {a.sample && <KV k="Sample">{a.sample}</KV>}
                {a.languages && <KV k="Languages">{[].concat(a.languages).join(", ")}</KV>}
                {a.use && <KV k="How to use">{a.use}</KV>}
              </div>
            )}
            {Array.isArray(a.tables) && a.tables.map((t: any, i: number) => (
              <div key={i}>
                <SectionTitle>{t.title ?? `Table ${i + 1}`}</SectionTitle>
                <div className="overflow-x-auto scroll-thin border border-line rounded-lg">
                  <table className="data">
                    <thead><tr>{(t.columns ?? []).map((c: string) => <th key={c}>{c}</th>)}</tr></thead>
                    <tbody>{(t.rows ?? []).map((r: any[], j: number) => <tr key={j}>{r.map((c, k) => <td key={k} className="text-[12.5px]">{String(c ?? "—")}</td>)}</tr>)}</tbody>
                  </table>
                </div>
                {t.note && <div className="text-faint text-[11.5px] mt-1">{t.note}</div>}
              </div>
            ))}
            {Array.isArray(a.limits) && a.limits.length > 0 && (
              <div>
                <SectionTitle>Limits</SectionTitle>
                <ul className="list-disc pl-5 text-[12.5px] space-y-0.5">{a.limits.map((l: string) => <li key={l}>{l}</li>)}</ul>
              </div>
            )}
            {(a.product_ids?.length || a.entities?.length) ? (
              <div>
                <SectionTitle>Products</SectionTitle>
                <div className="flex flex-wrap gap-1">
                  {[...(a.product_ids ?? []), ...(a.entities ?? []).map((e: string) => e.replace(/^product:/, ""))].map((p: string) =>
                    <Link key={p} to={`/competitors/${p}`} className="no-underline"><Badge>{p}</Badge></Link>)}
                </div>
              </div>
            ) : null}
            {(a.failure_modes?.length || a.themes?.length) ? (
              <div>
                <SectionTitle>Classified as</SectionTitle>
                <div className="flex flex-wrap gap-1">
                  {(a.failure_modes ?? []).map((f: string) => <Link key={f} to={`/failures#${f}`} className="no-underline"><Badge>{f.replace(/_/g, " ")}</Badge></Link>)}
                  {(a.themes ?? []).map((t: string) => <Badge key={t}>{t.replace(/_/g, " ")}</Badge>)}
                </div>
                <div className="text-faint text-[11px] mt-1">Deterministic keyword classification; may be noisy.</div>
              </div>
            ) : null}
            {a.meta && (
              <div>
                <SectionTitle>Source metadata</SectionTitle>
                {Object.entries(a.meta).map(([k, v]) => <KV key={k} k={k}>{String(v ?? "—")}</KV>)}
              </div>
            )}
            {Object.keys(rest).length > 0 && (
              <div>
                <SectionTitle>Other attributes</SectionTitle>
                <Json value={rest} />
              </div>
            )}
            <div className="text-faint text-[11.5px]">Document ID <span className="num">{d.id}</span> · last seen {fmtDate(d.last_seen)}</div>
          </div>
        );
      }}
    </Q>
  );
}
