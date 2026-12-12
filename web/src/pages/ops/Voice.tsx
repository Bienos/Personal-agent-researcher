import { RefreshCw, Users } from "lucide-react";
import { Link } from "react-router-dom";
import { Badge, Button, Card, Empty, Q, SourceLink, Tag } from "../../components/ui";
import { POLARITY_TOKEN } from "../../components/viz";
import { useApi, useApiMutation } from "../../lib/api";
import { fmtAgo } from "../../lib/format";
import { MutationError } from "../b/common";

/** Embedding clusters of collected user complaints and wishes (monitors + research + PAEval reports). */
export function VoiceClusters() {
  const q = useApi<any>("/api/consumer/clusters");
  const run = useApiMutation("POST", () => "/api/consumer/analyse", ["/api/consumer/clusters"]);
  return (
    <Card title={<span className="flex items-center gap-1.5"><Users size={13} />Complaint & unmet-demand clusters</span>}
      subtitle="Statements grouped by meaning (local embeddings, average-linkage clustering, c-TF-IDF labels). Growth compares with the previous clustering run."
      actions={<Button size="sm" disabled={run.isPending} onClick={() => run.mutate({} as any)}><RefreshCw size={12} className={run.isPending ? "animate-spin" : ""} />Re-cluster</Button>}>
      <MutationError error={run.error} />
      <Q q={q} rows={4}>
        {(d) => (
          <div className="space-y-3">
            <div className="flex flex-wrap gap-1.5 text-[12px]">
              <Tag mark={POLARITY_TOKEN.negative}>complaint statements · {d.claim_counts.complaint ?? 0}</Tag>
              <Tag mark={POLARITY_TOKEN.positive}>demand statements · {d.claim_counts.demand ?? 0}</Tag>
              {Object.entries(d.sources).map(([s, n]: any) => <Badge key={s}>{s} · {n}</Badge>)}
              {d.runs[0] && <span className="text-faint">last run {fmtAgo(d.runs[0].run_at)}</span>}
            </div>
            {!d.clusters.length ? (
              <Empty title="No clusters yet">Clusters need at least two similar statements. Demand statements come from user-voice monitors; none have matched the demand patterns yet, which is a coverage gap, not evidence of no demand.</Empty>
            ) : (
              <div className="grid md:grid-cols-2 gap-3">
                {d.clusters.map((c: any) => (
                  <div key={c.id} className="border border-line rounded-lg p-3">
                    <div className="flex flex-wrap items-center gap-1.5 mb-1">
                      <Tag mark={c.kind === "complaint" ? POLARITY_TOKEN.negative : POLARITY_TOKEN.positive}>{c.kind}</Tag>
                      <span className="font-medium">{c.label}</span>
                      <span className="num text-[12px] text-dim">{c.size} statements</span>
                      {c.growth !== null && c.growth !== undefined && <Tag tone={c.growth > 0 ? "soft" : "mid"}>{c.growth > 0 ? "+" : ""}{c.growth} vs previous</Tag>}
                    </div>
                    <div className="flex flex-wrap gap-1 mb-2">
                      {Object.entries(c.products ?? {}).map(([p, n]: any) => <Link key={p} to={`/competitors/${p.split(":")[1]}`}><Badge>{p.split(":")[1]} · {n}</Badge></Link>)}
                      {Object.keys(c.failure_modes ?? {}).map((fm) => <Badge key={fm}>{fm.replace(/^failure:/, "").replace(/_/g, " ")}</Badge>)}
                    </div>
                    <ul className="space-y-1">
                      {c.examples.map((e: any) => <li key={e.claim_id} className="text-[12.5px] text-dim">“{e.text}” <SourceLink url={e.url} /></li>)}
                    </ul>
                    {c.doddy_relevance && (
                      <div className="text-[11.5px] text-faint mt-2" title="Nearest DODDY capability or gap by embedding similarity; a pointer for review, not a finding">
                        Closest DODDY area: {c.doddy_relevance.target} (similarity {Number(c.doddy_relevance.similarity).toFixed(2)}{c.doddy_relevance.similarity < 0.4 ? ", weak match" : ""})
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
            <div className="text-[11.5px] text-faint">{d.note}</div>
          </div>
        )}
      </Q>
    </Card>
  );
}
