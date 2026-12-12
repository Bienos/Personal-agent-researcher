import { GitPullRequest, RefreshCw, ScanSearch } from "lucide-react";
import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useApi, useApiMutation, qs } from "../lib/api";
import { Badge, Button, Card, Empty, Note, PageHeader, Q, Select, Tabs, Tag } from "../components/ui";
import { Hero, PickBars } from "../components/viz";
import { ProposalDetail } from "./eng/ProposalDetail";
import { Maturity, Patterns, RepoScan } from "./eng/RepoViews";
import { ProposalStatusPill, VERDICT_TONE, VerdictPill, label } from "./eng/shared";

type Tab = "proposals" | "repo" | "maturity" | "patterns";

export default function EngineeringProposals() {
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as Tab) || "proposals";
  const setTab = (t: Tab) => setParams((p) => { p.set("tab", t); return p; }, { replace: true });
  const inv = ["/api/engineering", "/api/doddy"];
  const scan = useApiMutation("POST", () => "/api/engineering/scan", inv);
  const gen = useApiMutation("POST", () => "/api/engineering/proposals/generate", inv);
  const scanRes: any = scan.data;
  const genRes: any = gen.data;
  return (
    <div>
      <PageHeader icon={<GitPullRequest size={18} />} title="Engineering Proposals"
        subtitle="Evidence-backed build / improve / simplify / remove / investigate proposals for DODDY, generated from a read-only scan of the repository, competitor records, user reports, failure modes and the evaluation lab."
        actions={<>
          <Button onClick={() => scan.mutate({ force: false, generate_proposals: true } as any)} disabled={scan.isPending} title="Read-only scan of the DODDY clone; stores a snapshot only if something changed">
            <ScanSearch size={13} className={scan.isPending ? "animate-pulse" : ""} />Scan repository
          </Button>
          <Button onClick={() => gen.mutate({} as any)} disabled={gen.isPending}><RefreshCw size={13} className={gen.isPending ? "animate-spin" : ""} />Regenerate proposals</Button>
        </>} />
      {(scan.error || gen.error) && <div className="mb-3"><Note>Action failed: {(scan.error ?? gen.error)?.message}</Note></div>}
      {scanRes && (
        <div className="mb-3"><Note>
          Scan of commit <span className="font-mono">{String(scanRes.commit).slice(0, 8)}</span>:{" "}
          {scanRes.snapshot?.inserted ? `new snapshot #${scanRes.snapshot?.snapshot_id ?? ""} stored` : "nothing changed since the last snapshot (verification time updated)"}
          {scanRes.proposals ? ` · ${scanRes.proposals.generated} proposals generated (${scanRes.proposals.inserted ?? 0} new, ${scanRes.proposals.unchanged ?? 0} unchanged)` : ""}.
        </Note></div>
      )}
      {genRes && <div className="mb-3"><Note>Generated {genRes.generated} proposals: {genRes.inserted ?? 0} new, {genRes.updated ?? 0} updated, {genRes.unchanged ?? 0} unchanged, {genRes.stale ?? 0} marked stale. Nothing is deleted.</Note></div>}
      <Tabs<Tab> value={tab} onChange={setTab} tabs={[
        { id: "proposals", label: "Proposals" }, { id: "repo", label: "Repository scan" },
        { id: "maturity", label: "Maturity scorecard" }, { id: "patterns", label: "Architecture patterns" },
      ]} />
      {tab === "proposals" && <Proposals selected={params.get("id")} onSelect={(id) => setParams((p) => { p.set("id", id); return p; }, { replace: true })} />}
      {tab === "repo" && <RepoScan />}
      {tab === "maturity" && <Maturity />}
      {tab === "patterns" && <Patterns />}
    </div>
  );
}

function Proposals({ selected, onSelect }: { selected: string | null; onSelect: (id: string) => void }) {
  const [verdict, setVerdict] = useState("");
  const [status, setStatus] = useState("");
  const [domain, setDomain] = useState("");
  const [stale, setStale] = useState(false);
  const all = useApi<any>("/api/engineering/proposals?include_stale=true");
  const q = useApi<any>(`/api/engineering/proposals?${qs({ verdict, status, domain, include_stale: stale ? "true" : "" })}`);
  const domains = useMemo(() => Array.from(new Set<string>((all.data?.proposals ?? []).map((p: any) => p.domain).filter(Boolean))).sort(), [all.data]);
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const p of all.data?.proposals ?? []) if (!p.stale) c[p.verdict] = (c[p.verdict] ?? 0) + 1;
    return c;
  }, [all.data]);
  const verdicts: string[] = all.data?.verdicts ?? [];
  const live = Object.values(counts).reduce((a, b) => a + b, 0);
  const TONE_FILL: Record<string, string> = { pos: "var(--viz)", soft: "var(--viz-soft)", mid: "var(--viz-gray)", neg: "var(--viz-neg)" };
  return (
    <div className="space-y-4">
      {all.data && (
        <div className="grid lg:grid-cols-[auto_1fr] gap-x-12 gap-y-4 items-center" data-testid="proposal-kpis">
          <Hero value={live}>current proposals<div className="text-[12px] text-faint">{(all.data.proposals ?? []).length - live} stale, kept for history</div></Hero>
          <div data-testid="proposal-verdicts" className="max-w-xl">
            <PickBars wide="9rem" active={verdict} onPick={(k) => setVerdict(verdict === k ? "" : k)}
              items={verdicts.map((v) => ({ key: v, label: v, value: counts[v] ?? 0, ...(VERDICT_TONE[v] === "gap" ? { hatch: true } : { color: TONE_FILL[VERDICT_TONE[v] ?? "mid"] }) }))} />
          </div>
        </div>
      )}
      <div className="flex flex-wrap gap-2 items-center">
        <Select label="Verdict" value={verdict} onChange={setVerdict} options={[{ value: "", label: "All verdicts" }, ...(all.data?.verdicts ?? []).map((v: string) => ({ value: v, label: `${v} (${counts[v] ?? 0})` }))]} />
        <Select label="Status" value={status} onChange={setStatus} options={[{ value: "", label: "All statuses" }, ...(all.data?.statuses ?? []).map((s: string) => ({ value: s, label: label(s) }))]} />
        <Select label="Domain" value={domain} onChange={setDomain} options={[{ value: "", label: "All domains" }, ...domains.map((d) => ({ value: d, label: label(d) }))]} />
        <label className="flex items-center gap-1.5 text-[12.5px] text-dim"><input type="checkbox" checked={stale} onChange={(e) => setStale(e.target.checked)} />include stale</label>
      </div>
      <Q q={q} rows={8} isEmpty={(d) => !d.proposals.length}
        empty={<Card><Empty title="No proposals match">Scan the repository or regenerate proposals; filters may also be too narrow.</Empty></Card>}>
        {(d) => {
          const items = [...d.proposals].sort((a: any, b: any) => (b.score ?? -1) - (a.score ?? -1));
          const cur = selected && items.some((p: any) => p.id === selected) ? selected : items[0]?.id;
          return (
            <div className="grid xl:grid-cols-[minmax(22rem,30rem)_1fr] gap-4 items-start">
              <Card pad={false} className="xl:sticky xl:top-0" title={`${items.length} proposals`} subtitle="Ordered by evidence score (analyst-weighted; not a forecast)">
                <ul className="divide-y divide-line max-h-[75vh] overflow-y-auto scroll-thin">
                  {items.map((p: any) => (
                    <li key={p.id}>
                      <button onClick={() => onSelect(p.id)} aria-current={cur === p.id}
                        className={`w-full text-left px-3 py-2 hover:bg-panel2 ${cur === p.id ? "bg-accent-soft" : ""}`}>
                        <div className="flex items-start justify-between gap-2">
                          <span className="text-[13px] font-medium leading-snug">{p.title}</span>
                          <span className="num text-[11.5px] text-faint shrink-0">{p.score ?? "—"}</span>
                        </div>
                        <div className="flex flex-wrap gap-1 mt-1 items-center">
                          <VerdictPill verdict={p.verdict} /><ProposalStatusPill status={p.status} />
                          {p.domain && <Badge>{label(p.domain)}</Badge>}
                          {p.guarded && <Tag tone="neg" title="Needs human confirmation to accept">guarded</Tag>}
                          {p.stale && <Tag tone="mid">stale</Tag>}
                          <span className="text-[11px] text-faint">effort {p.effort?.estimate ?? "?"} (est.)</span>
                        </div>
                      </button>
                    </li>
                  ))}
                </ul>
              </Card>
              {cur ? <ProposalDetail key={cur} id={cur} /> : null}
            </div>
          );
        }}
      </Q>
      <div className="text-[11.5px] text-faint">Score: {all.data?.score_formula}</div>
    </div>
  );
}
