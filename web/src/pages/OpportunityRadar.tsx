import { Lightbulb, RefreshCw, RotateCcw } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { BookmarkButton, ExportButton, SavedViews } from "../components/Actions";
import { Badge, Button, Card, CategoryPill, Note, PageHeader, Q, Select, Tag, type Tone } from "../components/ui";
import { Dot, Hero, STRIPE } from "../components/viz";
import { useApi, useApiMutation } from "../lib/api";
import { fmtAgo } from "../lib/format";

type W = Record<string, number>;
/** Opportunity status: a hypothesis is striped (assumed), validating light blue, validated blue, rejected gray. */
const STATUS_TONE: Record<string, Tone> = { hypothesis: "gap", validating: "soft", validated: "pos", rejected: "mid" };
const label = (k: string) => k.replace(/_/g, " ");

function score(factors: Record<string, { value: number }>, w: W, inverted: string[]) {
  let tot = 0, s = 0;
  for (const [k, wt] of Object.entries(w)) {
    tot += wt;
    const v = factors[k]?.value ?? 0;
    s += wt * (inverted.includes(k) ? 1 - v : v);
  }
  return tot ? s / tot : 0;
}

/** Where a score's points come from: factors flagged as assumptions versus factors measured from collected evidence.
 *  Same arithmetic as `score` (inverted factors count as 1 − v), only added up in two piles. */
function split(factors: Record<string, { value: number; assumption?: boolean }>, w: W, inverted: string[]) {
  const tot = Object.values(w).reduce((a, b) => a + b, 0) || 1;
  let measured = 0, assumed = 0;
  const rows = Object.keys(w).map((k) => {
    const f = factors[k], v = f?.value ?? 0, eff = inverted.includes(k) ? 1 - v : v, pts = (100 * (w[k] ?? 0) / tot) * eff;
    if (f?.assumption) assumed += pts; else measured += pts;
    return { k, f, v, pts, weight: Math.round(((w[k] ?? 0) / tot) * 100), assumption: !!f?.assumption, inverted: inverted.includes(k) };
  });
  return { measured, assumed, rows: rows.sort((a, b) => b.weight - a.weight || b.pts - a.pts) };
}

export default function OpportunityRadar() {
  const q = useApi<any>("/api/opportunities");
  const regen = useApiMutation("POST", () => "/api/opportunities/regenerate", ["/api/opportunities"]);
  const patch = useApiMutation("PATCH", (b: any) => `/api/opportunities/${encodeURIComponent(b.id)}`, ["/api/opportunities"]);
  const [w, setW] = useState<W | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  useEffect(() => { if (q.data && !w) setW(q.data.default_weights); }, [q.data, w]);

  return (
    <div>
      <PageHeader icon={<Lightbulb size={18} />} title="Opportunity Radar"
        subtitle="Scored opportunity hypotheses for DODDY. Scores are a transparent weighted formula over evidence-derived and assumed factors — adjust the weights to see how rankings change."
        actions={<>
          {w && <SavedViews<{ weights: W }> workspace="opportunities" state={{ weights: w }} onLoad={(s) => s.weights && setW(s.weights)} />}
          <ExportButton dataset="opportunities" />
          <Button onClick={() => regen.mutate({} as any)} disabled={regen.isPending}><RefreshCw size={13} className={regen.isPending ? "animate-spin" : ""} />Regenerate</Button>
        </>} />
      <div role="note" className="mb-4 flex gap-3 items-start rounded-xl border border-line bg-panel2 px-4 py-3 text-[13px] leading-relaxed">
        <span className="mt-1.5 inline-block h-2 w-2 rounded-full shrink-0" style={{ background: STRIPE, border: "1px solid var(--faint)" }} aria-hidden />
        <div><b>Hypotheses, not findings.</b> Every score mixes numbers measured from collected evidence with analyst assumptions, and each opportunity stays a hypothesis until its experiments say otherwise.
          The <span className="inline-block align-middle w-6 h-2.5 rounded-sm mx-0.5" style={{ background: STRIPE }} aria-hidden /> striped part of a bar is the share of the score that rests on assumptions.</div>
      </div>
      {regen.error && <div className="mb-3"><Note>Regeneration failed: {regen.error.message}</Note></div>}
      <Q q={q} rows={10} isEmpty={(d) => !d.items.length} empty={<Note>No opportunities generated yet — use Regenerate.</Note>}>
        {(d) => <Body d={d} w={w ?? d.default_weights} setW={setW} sel={sel} setSel={setSel} patch={patch} />}
      </Q>
    </div>
  );
}

function Body({ d, w, setW, sel, setSel, patch }: { d: any; w: W; setW: (w: W) => void; sel: string | null; setSel: (s: string) => void; patch: any }) {
  const inverted: string[] = d.inverted;
  const ranked = useMemo(() => (d.items as any[]).map((o) => ({ ...o, live: score(o.factors, w, inverted), parts: split(o.factors, w, inverted) })).sort((a, b) => b.live - a.live), [d.items, w, inverted]);
  const top = Math.max(1e-9, ...ranked.map((o) => o.live * 100));
  const serverRank = Object.fromEntries((d.items as any[]).map((o, i) => [o.id, i]));
  const cur = ranked.find((o) => o.id === sel) ?? ranked[0];
  const tot = Object.values(w).reduce((a, b) => a + b, 0) || 1;
  const changed = Object.keys(d.default_weights).some((k) => Math.abs((w[k] ?? 0) - d.default_weights[k]) > 1e-9);
  const keys = Object.keys(d.default_weights);

  return (
    <div className="grid xl:grid-cols-12 gap-4">
      <Card className="xl:col-span-3" title="Weights" subtitle="Re-scores live (client-side, same formula as server)"
        actions={<Button size="sm" variant="ghost" disabled={!changed} onClick={() => setW(d.default_weights)}><RotateCcw size={12} />Reset</Button>}>
        <div className="space-y-2.5">
          {keys.map((k) => (
            <div key={k}>
              <div className="flex justify-between text-[12px]">
                <label htmlFor={`w-${k}`} className="capitalize">{label(k)}{inverted.includes(k) && <span className="text-faint" title="Lower raw value scores higher"> (inverted)</span>}</label>
                <span className="num text-faint">{(w[k] ?? 0).toFixed(2)} · {Math.round(((w[k] ?? 0) / tot) * 100)}%</span>
              </div>
              <input id={`w-${k}`} type="range" min={0} max={0.5} step={0.01} value={w[k] ?? 0} className="w-full accent-[var(--accent)]"
                onChange={(e) => setW({ ...w, [k]: Number(e.target.value) })} />
            </div>
          ))}
        </div>
        <div className="text-[11px] text-faint mt-3">score = Σ wᵢ·vᵢ ÷ Σ wᵢ, where inverted factors ({inverted.map(label).join(", ")}) use 1 − v.</div>
      </Card>

      <Card className="xl:col-span-4" title="Ranking" subtitle={changed ? "custom weights · arrows show change vs. default" : "default weights"} pad={false}
        actions={<span className="hidden md:flex items-center gap-3 text-[11.5px] text-dim"><span className="flex items-center gap-1.5"><Dot color="var(--viz)" />Measured</span><span className="flex items-center gap-1.5"><span className="inline-block w-2.5 h-2.5 rounded-sm" style={{ background: STRIPE, outline: "1px solid var(--viz)", outlineOffset: "-1px" }} />Assumed</span></span>}>
        <ul className="divide-y divide-line max-h-[720px] overflow-y-auto scroll-thin">
          {ranked.map((o, i) => {
            const delta = serverRank[o.id] - i;
            return (
              <li key={o.id}>
                <button type="button" onClick={() => setSel(o.id)} aria-pressed={cur?.id === o.id}
                  className={`w-full text-left px-4 py-2.5 hover:bg-panel2 ${cur?.id === o.id ? "bg-accent-soft" : ""}`}>
                  <div className="flex items-center gap-2">
                    <span className="num text-faint w-5">{i + 1}</span>
                    <span className="font-medium flex-1 min-w-0 truncate">{o.title}</span>
                    {changed && delta !== 0 && <span className={`num text-[11px] ${delta > 0 ? "text-ink" : "text-neg"}`}>{delta > 0 ? "▲" : "▼"}{Math.abs(delta)}</span>}
                    <span className="num font-semibold">{(o.live * 100).toFixed(0)}</span>
                  </div>
                  <div className="flex items-center gap-2 mt-1 pl-7">
                    <Tag tone={STATUS_TONE[o.status] ?? "mid"}>{o.status}</Tag>
                    <Badge>{label(o.kind)}</Badge>
                    <div className="flex-1 flex gap-0.5 h-2" role="img" aria-label={`${o.parts.measured.toFixed(1)} points measured, ${o.parts.assumed.toFixed(1)} points assumed`}
                      title={`${o.parts.measured.toFixed(1)} measured · ${o.parts.assumed.toFixed(1)} assumed`}>
                      <span className="block h-2 viz-growx" style={{ width: `${(100 * o.parts.measured) / top}%`, background: "var(--viz)", borderRadius: "4px 0 0 4px" }} />
                      {o.parts.assumed > 0 && <span className="block h-2 viz-growx" style={{ width: `${(100 * o.parts.assumed) / top}%`, background: STRIPE, borderRadius: "0 4px 4px 0", outline: "1px solid var(--viz)", outlineOffset: "-1px" }} />}
                    </div>
                  </div>
                </button>
              </li>
            );
          })}
        </ul>
      </Card>

      {cur && (
        <div className="xl:col-span-5 space-y-4">
          <Card title={cur.title} subtitle={<>{label(cur.kind)} · updated {fmtAgo(cur.updated_at)} · origin {cur.origin}</>}
            actions={<><BookmarkButton type="opportunity" id={cur.id} label={cur.title} />
              <Select label="Status" value={cur.status} onChange={(v) => patch.mutate({ id: cur.id, body: { status: v } })}
                options={["hypothesis", "validating", "validated", "rejected"].map((s) => ({ value: s, label: s }))} /></>}>
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="flex-1 min-w-[220px]">
                <div className="flex flex-wrap items-center gap-2 mb-2"><CategoryPill category="hypothesis" /></div>
                <p className="text-dim text-[13px] leading-relaxed">{cur.description}</p>
                {patch.error && <div className="text-neg text-[12px] mt-2">{patch.error.message}</div>}
              </div>
              <div className="text-right">
                <Hero value={<span data-testid="opp-score">{(cur.live * 100).toFixed(1)}</span>} />
                <div className="mt-1 text-[12px] text-dim">score, 0 to 100{Math.abs(cur.live - cur.score) > 1e-4 && <span className="text-faint"> · default {(cur.score * 100).toFixed(1)}</span>}</div>
              </div>
            </div>
            {(() => {
              const p = cur.parts, total = p.measured + p.assumed, nAsm = p.rows.filter((r: any) => r.assumption).length;
              return (
                <div className="mt-4 flex flex-wrap gap-x-6 gap-y-1 rounded-lg border border-line bg-bg px-4 py-3 text-[13px] text-dim" data-testid="opp-split" data-measured={p.measured.toFixed(2)} data-assumed={p.assumed.toFixed(2)}>
                  <span><b className="num text-ink text-[15px]">{p.measured.toFixed(1)}</b> points measured</span>
                  <span><b className="num text-ink text-[15px]">{p.assumed.toFixed(1)}</b> points assumed{total > 0 ? ` (${Math.round((100 * p.assumed) / total)}% of the score)` : ""}</span>
                  <span>{nAsm} of {p.rows.length} factors are assumptions</span>
                </div>
              );
            })()}
            <div className="mt-5 hidden sm:grid grid-cols-[minmax(0,12rem)_minmax(0,1fr)_2.5rem_3rem] gap-3 text-[10.5px] uppercase tracking-wider text-faint font-semibold">
              <span>Factor and weight</span><span>Value, 0 to 1</span><span className="text-right">Value</span><span className="text-right">Points</span>
            </div>
            <ul>
              {cur.parts.rows.map((r: any, i: number) => (
                <li key={r.k} className="py-3 border-t border-line first:border-t-0 sm:first:border-t">
                  <div className="grid gap-x-3 gap-y-2 items-center grid-cols-[minmax(0,1fr)_auto_auto] sm:grid-cols-[minmax(0,12rem)_minmax(0,1fr)_2.5rem_3rem]">
                    <span className="text-[13px] capitalize">{label(r.k)} <span className="text-faint text-[12px]">{r.weight}%</span></span>
                    <span className="num text-right text-[12.5px] text-dim sm:order-3">{r.f?.value !== undefined ? Number(r.f.value).toFixed(2) : "—"}</span>
                    <span className="num text-right text-[13px] font-semibold sm:order-4">+{r.pts.toFixed(1)}</span>
                    <span className="relative block h-1.5 rounded-full bg-panel2 col-span-3 sm:col-span-1 sm:order-2">
                      <span className="absolute left-0 top-0 h-1.5 rounded-full viz-growx" style={{ width: `${Math.max(0, Math.min(1, r.v)) * 100}%`, background: r.assumption ? STRIPE : "var(--viz)", outline: r.assumption ? "1px solid var(--viz)" : undefined, outlineOffset: "-1px", ["--d" as any]: `${0.05 + i * 0.05}s` }} />
                    </span>
                  </div>
                  <div className="mt-1.5 flex gap-2 items-start text-[12px] leading-snug text-faint">
                    {r.assumption && <span className="shrink-0 text-[10.5px] font-bold uppercase tracking-wide text-ink border border-dashed rounded px-1.5 mt-px" style={{ borderColor: "var(--viz)" }}>Assumption</span>}
                    {r.inverted && <span className="shrink-0 text-[10.5px] font-bold uppercase tracking-wide text-ink border border-line rounded px-1.5 mt-px" title="A lower raw value scores higher">Lower is better</span>}
                    <span className="min-w-0">{r.f?.basis ?? "No basis recorded."}</span>
                  </div>
                </li>
              ))}
            </ul>
          </Card>
          <Card title="Evidence">
            <ul className="space-y-2 text-[12.5px]">
              {cur.evidence.map((e: any, i: number) => (
                <li key={i}><Badge>{label(e.type)}</Badge> {e.text}
                  {e.type === "consumer" && <Link to="/consumers" className="text-accent hover:underline ml-1">reports →</Link>}
                  {e.type === "failures" && <Link to="/failures" className="text-accent hover:underline ml-1">atlas →</Link>}
                  {e.type === "doddy_gap" && <Link to="/doddy" className="text-accent hover:underline ml-1">DODDY inventory →</Link>}
                  {e.type === "competitor_coverage" && <Link to="/capabilities" className="text-accent hover:underline ml-1">matrix →</Link>}
                  {e.examples?.length > 0 && <div className="text-faint text-[11.5px] mt-0.5">e.g. {e.examples.join(", ")}</div>}
                </li>
              ))}
            </ul>
            <h3 className="text-[11px] uppercase tracking-wide text-faint mt-4 mb-1">Counter-evidence</h3>
            {cur.counter_evidence?.length ? (
              <ul className="space-y-1 text-[12.5px]">{cur.counter_evidence.map((e: any, i: number) => <li key={i}>{typeof e === "string" ? e : <><Badge>{label(e.type ?? "note")}</Badge> {e.text}</>}</li>)}</ul>
            ) : <div className="text-dim text-[12.5px]">None recorded. Absence of counter-evidence is not support — look for it actively during validation.</div>}
          </Card>
          <Card title="Validation experiments">
            <ol className="list-decimal pl-5 space-y-1 text-[12.5px]">{cur.experiments.map((x: string) => <li key={x}>{x}</li>)}</ol>
          </Card>
        </div>
      )}
    </div>
  );
}
