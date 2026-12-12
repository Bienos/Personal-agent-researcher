import { CheckCircle2, ListChecks } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Card, CategoryPill, Empty, Input, Note, Q, Select, SourceLink, Tag, type Tone } from "../../components/ui";
import { Fig } from "../../components/viz";
import { useApi, useApiMutation } from "../../lib/api";
import { fmtDate } from "../../lib/format";
import { MutationError } from "../b/common";

type ExStats = {
  sampled: number; reviewed: number; correct: number; precision: number | null; ci95: [number, number] | null; claims?: number;
  by_verdict: Record<string, number>; gate: "insufficient_reviews" | "pass" | "fail"; last_reviewed?: string | null;
};
type Stats = { current_extractor: string; gate: { min_reviewed: number; min_precision: number }; verdicts: { id: string; help: string }[];
  extractors: Record<string, ExStats>; this_week: string };
type Item = {
  id: number; claim_id: number; extractor: string; batch: string; sampled_at: string; verdict: string | null; note: string | null;
  reviewed_at: string | null; claim_snapshot: { text: string; claim_type: string; entity_id: string | null; category: string; source_url: string };
  current: { state: "unchanged" | "changed" | "archived" | "missing"; reason?: string };
};

const VERDICT_LABEL: Record<string, string> = {
  correct: "Correct", wrong_type: "Wrong type", wrong_entity: "Wrong product", wrong_category: "Wrong category", not_a_claim: "Not a claim",
};
/** Gate state: pass blue, fail red, not enough reviews yet gray. The word is always written. */
const GATE_TONE: Record<string, Tone> = { pass: "pos", fail: "neg", insufficient_reviews: "mid" };

/** Weekly human review of our extractor's claims: precision per extractor version, with its 95% interval and gate. */
export function ClaimReview() {
  const stats = useApi<Stats>("/api/research/claim-reviews/stats");
  const [state, setState] = useState("pending");
  const list = useApi<{ items: Item[] }>(`/api/research/claim-reviews?state=${state}&limit=100`);
  const sample = useApiMutation("POST", () => "/api/research/claim-reviews/sample", ["/api/research/claim-reviews"]);
  const verdict = useApiMutation<{ id: number; body: { verdict: string; note?: string } }>("POST", (v) => `/api/research/claim-reviews/${v.id}`,
    ["/api/research/claim-reviews", "/api/metrics"]);
  const [notes, setNotes] = useState<Record<number, string>>({});
  return (
    <div className="space-y-4">
      <Q q={stats} rows={3}>
        {(s) => {
          const names = Object.keys(s.extractors).sort((a, b) => (a === s.current_extractor ? -1 : b === s.current_extractor ? 1 : a.localeCompare(b)));
          return (
            <Card title={<span className="flex items-center gap-1.5"><ListChecks size={14} />Extractor precision</span>}
              subtitle={`From human verdicts only, per extractor version (never blended). The gate passes at ≥${s.gate.min_reviewed} reviews and precision ≥${s.gate.min_precision}. A failing current extractor becomes an improvement proposal.`}
              actions={<Button size="sm" disabled={sample.isPending} onClick={() => sample.mutate({ n: 30 } as any)}>Sample this week's claims ({s.this_week})</Button>}>
              <MutationError error={sample.error} />
              {sample.data ? <div className="text-[12.5px] text-dim mb-2" role="status">Added {(sample.data as any).added} claim(s) to {(sample.data as any).batch}; {(sample.data as any).unsampled_left} not yet sampled.</div> : null}
              {!names.length ? <Empty title="No extracted claims yet">Research runs create claims; sample them here once they exist.</Empty> : (
                <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-3" data-testid="extractor-precision">
                  {names.map((n) => {
                    const e = s.extractors[n];
                    return (
                      <div key={n} className="border border-line rounded-xl p-3 space-y-1.5">
                        <div className="flex items-center gap-2"><span className="font-mono text-[12.5px]">{n}</span>
                          {n === s.current_extractor && <Badge>current</Badge>}
                          <Tag tone={GATE_TONE[e.gate] ?? "mid"}>{e.gate === "insufficient_reviews" ? `${e.reviewed}/${s.gate.min_reviewed} reviews` : `gate ${e.gate}`}</Tag></div>
                        <Fig label="Precision" n={e.precision == null ? "—" : `${Math.round(e.precision * 100)}%`}
                          hint={e.ci95 ? `95% interval ${Math.round(e.ci95[0] * 100)}–${Math.round(e.ci95[1] * 100)}% · ${e.correct}/${e.reviewed} correct` : `${e.sampled} sampled of ${e.claims ?? "?"} claims`} />
                        {Object.keys(e.by_verdict).length > 0 && (
                          <div className="flex flex-wrap gap-1">{Object.entries(e.by_verdict).map(([v, k]) => <Badge key={v}>{VERDICT_LABEL[v] ?? v}: {k}</Badge>)}</div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </Card>
          );
        }}
      </Q>
      <Card title="Review queue" subtitle="Judge the claim as extracted: its text, type, product and evidence category. Verdicts are audited; changing one keeps the old verdict in the audit log."
        actions={<Select label="Show" value={state} onChange={setState} options={[{ value: "pending", label: "to review" }, { value: "reviewed", label: "reviewed" }, { value: "all", label: "all" }]} />}>
        <MutationError error={verdict.error} />
        <Q q={list} rows={5}>
          {(d) => !d.items.length ? <Empty title={state === "pending" ? "Nothing to review" : "No reviews yet"}>{state === "pending" ? "Sample this week's claims to fill the queue." : ""}</Empty> : (
            <ul className="space-y-3" data-testid="review-queue">
              {d.items.map((it) => (
                <li key={it.id} className="border border-line rounded-xl p-3 space-y-2 text-[13px]">
                  <div className="flex flex-wrap gap-1.5 items-center text-[12px]">
                    <Badge>{it.claim_snapshot.claim_type}</Badge><CategoryPill category={it.claim_snapshot.category} />
                    <span className="text-dim">{it.claim_snapshot.entity_id ?? "no product"}</span>
                    <span className="text-faint">· claim #{it.claim_id} · {it.extractor} · {it.batch}</span>
                    {it.current.state !== "unchanged" && <Tag tone="gap" title={it.current.reason}>claim {it.current.state} since sampling</Tag>}
                  </div>
                  <blockquote className="border-l-2 border-line pl-3">“{it.claim_snapshot.text}”</blockquote>
                  <SourceLink url={it.claim_snapshot.source_url} />
                  <div className="flex flex-wrap gap-1.5 items-center">
                    {Object.entries(VERDICT_LABEL).map(([v, label]) => (
                      <Button key={v} size="sm" variant={it.verdict === v ? "primary" : "default"} disabled={verdict.isPending}
                        onClick={() => verdict.mutate({ id: it.id, body: { verdict: v, note: notes[it.id] || undefined } })}>
                        {v === "correct" && <CheckCircle2 size={12} />}{label}</Button>
                    ))}
                    <Input aria-label={`Note for claim ${it.claim_id}`} placeholder="Note (optional)" value={notes[it.id] ?? it.note ?? ""}
                      onChange={(e) => setNotes({ ...notes, [it.id]: e.target.value })} />
                  </div>
                  {it.verdict && <div className="text-[12px] text-faint">Verdict: {VERDICT_LABEL[it.verdict] ?? it.verdict}{it.reviewed_at ? ` · ${fmtDate(it.reviewed_at)}` : ""}</div>}
                </li>
              ))}
            </ul>)}
        </Q>
        <div className="mt-3"><Note>Only claims from our own extractor are sampled (rule or model based), never PAEval's structured data. A sample is random and reproducible per week; a claim is never sampled twice.</Note></div>
      </Card>
    </div>
  );
}
