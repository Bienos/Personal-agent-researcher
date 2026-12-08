import { Lightbulb, RefreshCw, RotateCcw } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Chart } from "../components/Chart";
import { BookmarkButton, ExportButton, SavedViews } from "../components/Actions";
import { Badge, Bar, Button, Card, CategoryPill, Note, PageHeader, Q, Select } from "../components/ui";
import { useApi, useApiMutation } from "../lib/api";
import { fmtAgo } from "../lib/format";
import { Table } from "./a/shared";

type W = Record<string, number>;
const STATUS_COLOR: Record<string, string> = { hypothesis: "#ea580c", validating: "#2563eb", validated: "#16a34a", rejected: "#64748b" };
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
      <div role="note" className="mb-4 rounded-lg border border-orange-500/40 bg-orange-500/10 px-3 py-2 text-[12.5px]">
        <b>Hypotheses, not findings.</b> Each opportunity stays a hypothesis until validated by the listed experiments. Factors flagged <Badge color="#ea580c">assumption</Badge> are analyst priors, not measured data.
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
  const ranked = useMemo(() => (d.items as any[]).map((o) => ({ ...o, live: score(o.factors, w, inverted) })).sort((a, b) => b.live - a.live), [d.items, w, inverted]);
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

      <Card className="xl:col-span-4" title="Ranking" subtitle={changed ? "custom weights · arrows show change vs. default" : "default weights"} pad={false}>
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
                    {changed && delta !== 0 && <span className={`num text-[11px] ${delta > 0 ? "text-emerald-500" : "text-red-500"}`}>{delta > 0 ? "▲" : "▼"}{Math.abs(delta)}</span>}
                    <span className="num font-semibold">{(o.live * 100).toFixed(0)}</span>
                  </div>
                  <div className="flex items-center gap-2 mt-1 pl-7">
                    <Badge color={STATUS_COLOR[o.status]}>{o.status}</Badge>
                    <Badge>{label(o.kind)}</Badge>
                    <div className="flex-1"><Bar value={o.live} /></div>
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
            <div className="flex flex-wrap items-center gap-2 mb-2">
              <CategoryPill category="hypothesis" />
              <span className="text-[12px]">Score <b className="num">{(cur.live * 100).toFixed(1)}</b>{Math.abs(cur.live - cur.score) > 1e-4 && <span className="text-faint"> (default {(cur.score * 100).toFixed(1)})</span>}</span>
            </div>
            <p className="text-dim text-[12.5px] mb-2">{cur.description}</p>
            {patch.error && <div className="text-red-500 text-[12px] mb-2">{patch.error.message}</div>}
            <Chart height={260} ariaLabel={`Radar chart of scoring factors for ${cur.title}`} option={{
              tooltip: { trigger: "item" },
              radar: { radius: "62%", indicator: keys.map((k) => ({ name: inverted.includes(k) ? `low ${label(k)}` : label(k), max: 1 })),
                axisName: { fontSize: 10 }, splitLine: { lineStyle: { opacity: 0.3 } }, splitArea: { show: false } },
              series: [{ type: "radar", areaStyle: { opacity: 0.2 }, data: [{ name: cur.title, value: keys.map((k) => { const v = cur.factors[k]?.value ?? 0; return +(inverted.includes(k) ? 1 - v : v).toFixed(3); }) }] }],
            }} />
            <Table head={["Factor", "Value", "Weight", "Basis"]}>
              {keys.map((k) => {
                const f = cur.factors[k] ?? {};
                return (
                  <tr key={k}>
                    <td className="capitalize whitespace-nowrap">{label(k)}{inverted.includes(k) && <span className="text-faint"> ↓</span>}</td>
                    <td className="num">{f.value !== undefined ? Number(f.value).toFixed(2) : "—"}</td>
                    <td className="num text-faint">{Math.round(((w[k] ?? 0) / tot) * 100)}%</td>
                    <td className="text-dim">{f.assumption && <Badge color="#ea580c" className="mr-1">assumption</Badge>}{f.basis ?? "—"}</td>
                  </tr>
                );
              })}
            </Table>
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
