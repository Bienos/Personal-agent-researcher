import { useState } from "react";
import { useApi } from "../../lib/api";
import { fmtDate } from "../../lib/format";
import { Badge, Bar, Card, Empty, Note, Q, Select, SourceLink, Tag } from "../../components/ui";
import { Dot, Fig, Hero, MiniLine } from "../../components/viz";
import { Json, KV, List, Path, Section, label } from "./shared";

const noSnapshot = <Card><Empty title="No repository snapshot yet">Run “Scan repository” to analyse the read-only DODDY clone.</Empty></Card>;

/** Latest read-only scan of the DODDY repository, snapshot history with diffs, and inventory verification. */
export function RepoScan() {
  const latest = useApi<any>("/api/engineering/snapshots/latest", { retry: false });
  const list = useApi<any>("/api/engineering/snapshots");
  const ver = useApi<any>("/api/engineering/verification", { retry: false });
  const [sid, setSid] = useState<string>("");
  const [against, setAgainst] = useState<string>("");
  const snaps: any[] = list.data?.snapshots ?? [];
  const diffTarget = sid || (snaps[0] ? String(snaps[0].id) : "");
  const diff = useApi<any>(diffTarget ? `/api/engineering/snapshots/${diffTarget}/diff${against ? `?against=${against}` : ""}` : null, { retry: false });
  if ((latest.error as any)?.status === 404) return noSnapshot;
  return (
    <div className="space-y-4">
      <Q q={latest} rows={4}>
        {(s) => {
          const sc = s.scan ?? {};
          return (
            <>
              <div className="text-[12.5px] text-dim">
                Commit <span className="font-mono">{String(s.commit).slice(0, 12)}</span> ({fmtDate(sc.commit_date)}: {sc.commit_subject}) · branch {sc.branch} ·
                snapshot #{s.id} stored {fmtDate(s.created_at)}, last verified {fmtDate(s.verified_at)} · scanner {s.scanner_version} · listing via {sc.listing}
              </div>
              <div className="space-y-5" data-testid="repo-kpis">
                <Hero value={s.summary.prod_loc.toLocaleString()}>lines of production code<div className="text-[12px] text-faint">{s.summary.files.toLocaleString()} files in the read-only scan</div></Hero>
                <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-x-8 gap-y-5">
                  <Fig n={s.summary.test_files} label="test files" />
                  <Fig n={s.summary.test_cases.toLocaleString()} label="declared tests" hint="statically counted" />
                  <Fig n={s.summary.components} label="components" />
                  <Fig n={s.summary.dependencies} label="dependencies" />
                  <Fig n={s.summary.ci_jobs} label="CI jobs" />
                  <Fig n={s.summary.feature_flags} label="feature flags" />
                </div>
              </div>
              <div className="grid lg:grid-cols-2 gap-4">
                <Card title="Largest files" subtitle={`${sc.god_files?.count ?? 0} files over ${sc.god_files?.threshold_loc ?? "?"} LOC`}>
                  <table className="w-full text-[12.5px]"><tbody>
                    {(sc.large_files ?? []).slice(0, 12).map((f: any) => (
                      <tr key={f.path} className="border-t border-line"><td className="py-1 pr-2"><Path p={f.path} /></td><td className="pr-2 text-faint">{f.lang}</td><td className="num text-right">{f.loc.toLocaleString()}</td></tr>
                    ))}
                  </tbody></table>
                </Card>
                <Card title="Tests by framework" subtitle={sc.tests?.note}>
                  <table className="w-full text-[12.5px]"><thead className="text-faint text-left"><tr><th className="py-1">Framework</th><th className="text-right">Files</th><th className="text-right">Declared tests</th></tr></thead><tbody>
                    {Object.entries(sc.tests?.cases_by_framework ?? {}).map(([k, v]) => (
                      <tr key={k} className="border-t border-line"><td className="py-1">{k}</td><td className="num text-right">{sc.tests.files_by_framework?.[k] ?? "—"}</td><td className="num text-right">{String(v)}</td></tr>
                    ))}
                  </tbody></table>
                </Card>
                <Card title="Feature flags" subtitle="Environment switches found in source, with values set in deploy configs">
                  <ul className="text-[12.5px] space-y-1">
                    {(sc.feature_flags ?? []).map((f: any) => (
                      <li key={f.name}><span className="font-mono">{f.name}</span> <span className="text-faint">· {f.file_count} files</span>
                        {f.deploy_config_values?.length > 0 && <span className="text-dim"> · {f.deploy_config_values.map((v: any) => `${v.file}=${v.value}`).join(", ")}</span>}</li>
                    ))}
                  </ul>
                </Card>
                <Card title="Dependencies" subtitle={`${sc.dependency_summary?.declared ?? 0} declared · ${Object.entries(sc.dependency_summary?.by_ecosystem ?? {}).map(([k, v]) => `${k} ${v}`).join(", ")}`}>
                  {(sc.dependency_summary?.major_version_conflicts ?? []).length > 0 ? (
                    <div className="text-[12.5px]"><div className="font-medium mb-1">Major-version conflicts across manifests</div>
                      <List items={sc.dependency_summary.major_version_conflicts.map((c: any) => <><span className="font-mono">{c.name}</span> ({c.ecosystem}) majors {c.majors.join(" / ")} in {c.manifests.join(", ")}</>)} /></div>
                  ) : <div className="text-faint text-[12.5px]">No major-version conflicts detected.</div>}
                  <Section title="All declared dependencies" count={(sc.dependencies ?? []).length}>
                    {(sc.dependencies ?? []).map((d: any, i: number) => (
                      <div key={i} className="flex flex-wrap gap-1.5 items-baseline"><span className="font-mono">{d.name}</span><span className="num text-dim">{d.spec}</span>
                        <Tag tone={d.pinned ? "pos" : "gap"}>{d.pinned ? "pinned" : "range"}</Tag><span className="text-faint">{d.manifest}</span></div>
                    ))}
                  </Section>
                </Card>
              </div>
            </>
          );
        }}
      </Q>

      <Card title="Snapshot history and diff" subtitle="A re-scan that finds nothing new only updates the verification time; history is never overwritten.">
        <div className="flex flex-wrap gap-2 mb-3">
          <Select label="Snapshot" value={diffTarget} onChange={setSid} options={snaps.map((s) => ({ value: String(s.id), label: `#${s.id} · ${String(s.commit).slice(0, 8)} · ${fmtDate(s.created_at)}` }))} />
          <Select label="against" value={against} onChange={setAgainst} options={[{ value: "", label: "previous snapshot" }, ...snaps.map((s) => ({ value: String(s.id), label: `#${s.id}` }))]} />
        </div>
        <Q q={diff}>
          {(d) => (
            <div className="space-y-2 text-[12.5px]">
              <div className="flex flex-wrap gap-1.5">
                <Badge>#{d.from ?? "—"} → #{d.to}</Badge>
                {d.baseline && <Tag tone="mid">baseline (first snapshot)</Tag>}
                <Tag tone={d.comparable ? "pos" : "gap"}>{d.comparable ? "comparable" : "not fully comparable"}</Tag>
              </div>
              {d.note && <Note>{d.note}</Note>}
              {!d.changes?.length ? <div className="text-faint">No changes recorded.</div> : (
                <table className="w-full"><thead className="text-faint text-left"><tr><th className="py-1 pr-2">Field</th><th className="pr-2">Before</th><th>After</th></tr></thead><tbody>
                  {d.changes.map((c: any, i: number) => (
                    <tr key={i} className="border-t border-line align-top"><td className="py-1 pr-2 font-mono">{c.field ?? c.path ?? c.kind}</td>
                      <td className="pr-2 text-dim break-all">{fmtVal(c.old ?? c.before)}</td><td className="break-all">{fmtVal(c.new ?? c.after)}</td></tr>
                  ))}
                </tbody></table>
              )}
            </div>
          )}
        </Q>
      </Card>

      <Q q={ver}>
        {(v) => (
          <Card title="Inventory verification" subtitle={v.note}>
            <div className="flex flex-wrap gap-1.5 mb-3">
              {Object.entries(v.evidence_classes ?? {}).map(([k, n]) => <Badge key={k}>{label(k)}: {String(n)}</Badge>)}
              {Object.entries(v.counts ?? {}).map(([k, n]) => <Tag key={k} tone={k === "contradiction" ? "neg" : "gap"}>{label(k)} findings: {String(n)}</Tag>)}
            </div>
            {(v.findings ?? []).map((f: any, i: number) => (
              <Section key={i} title={`${label(f.kind)} · ${f.section}/${f.id} · ${f.field}`}>
                <KV k="Inventory says">{typeof f.inventory === "string" ? f.inventory : <Json value={f.inventory} max={160} />}</KV>
                <KV k="Repository shows">{typeof f.measured === "string" ? f.measured : <Json value={f.measured} max={240} />}</KV>
                {f.note && <KV k="Note">{f.note}</KV>}
                <KV k="Evidence paths"><div className="flex flex-wrap gap-1">{(f.evidence_paths ?? []).map((p: string) => <Path key={p} p={p} />)}</div></KV>
              </Section>
            ))}
            <Section title="Capability evidence" count={(v.capabilities ?? []).length}>
              <table className="w-full text-[12.5px]"><thead className="text-faint text-left"><tr><th className="py-1 pr-2">Capability</th><th className="pr-2">Inventory</th><th className="pr-2">Repository evidence</th><th className="text-right">Wired / source paths</th></tr></thead><tbody>
                {(v.capabilities ?? []).map((c: any) => (
                  <tr key={c.id} className="border-t border-line align-top">
                    <td className="py-1 pr-2">{c.name}<div className="font-mono text-[11px] text-faint">{c.id}</div></td>
                    <td className="pr-2">{label(c.inventory_status)}</td>
                    <td className="pr-2"><Tag tone={c.evidence_class === "code_and_tests" ? "pos" : c.evidence_class === "docs_only" ? "gap" : "mid"}>{c.label}</Tag>
                      {c.missing_paths?.length > 0 && <div className="text-neg text-[11.5px]">missing: {c.missing_paths.join(", ")}</div>}</td>
                    <td className="num text-right">{c.wired_source_paths}/{c.source_paths}</td>
                  </tr>
                ))}
              </tbody></table>
            </Section>
          </Card>
        )}
      </Q>
    </div>
  );
}

const fmtVal = (v: any) => (v === null || v === undefined ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v));

/** Maturity scorecard: each dimension with its score, formula, inputs and assumptions. */
export function Maturity() {
  const q = useApi<any>("/api/engineering/maturity", { retry: false });
  if ((q.error as any)?.status === 404) return noSnapshot;
  return (
    <Q q={q} rows={6}>
      {(m) => (
        <div className="space-y-4">
          <Note>{m.note} Overall = {m.overall_formula}.</Note>
          <div className="space-y-5" data-testid="maturity-kpis">
            <Hero value={m.overall ?? "—"}>overall maturity, out of 100<div className="text-[12px] text-faint">snapshot #{m.snapshot_id} · analyst-weighted, not a benchmark</div></Hero>
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-x-8 gap-y-5">
              {Object.entries(m.dimensions ?? {}).map(([k, d]: [string, any]) => <Fig key={k} n={d.score ?? "—"} label={label(k)} />)}
            </div>
          </div>
          {m.history?.length > 1 && (() => {
            const h = m.history.slice().reverse().filter((x: any) => x.overall !== null && x.overall !== undefined);
            return h.length > 1 ? (
              <Card title="Overall maturity over snapshots" subtitle="Each snapshot is one stored scan of the repository.">
                <MiniLine title="Overall maturity" nowText={`latest ${h[h.length - 1].overall}`} xs={h.map((x: any) => Number(x.id))} ys={h.map((x: any) => Number(x.overall))}
                  now={{ x: Number(h[h.length - 1].id), y: Number(h[h.length - 1].overall) }} xName="snapshot" xFmt={(x) => `#${x}`} yFmt={(y) => y.toFixed(0)}
                  ariaLabel="Overall maturity score by repository snapshot" />
              </Card>
            ) : null;
          })()}
          <div className="grid lg:grid-cols-2 gap-4">
            {Object.entries(m.dimensions ?? {}).map(([k, d]: [string, any]) => (
              <Card key={k} title={label(k)} actions={<span className="num font-semibold">{d.score ?? "—"}</span>}>
                <div className="space-y-2 text-[12.5px]">
                  <Bar value={d.score ?? 0} max={100} />
                  <div><span className="text-faint">Formula:</span> <span className="font-mono text-[11.5px]">{d.formula}</span></div>
                  <Section title="Inputs (measured)" defaultOpen>
                    <Json value={d.inputs} max={260} />
                  </Section>
                  {d.assumptions?.length > 0 && <div><span className="text-faint">Assumptions:</span><List items={d.assumptions} /></div>}
                </div>
              </Card>
            ))}
          </div>
        </div>
      )}
    </Q>
  );
}

/** Architecture-pattern comparison across areas: DODDY's approach with repo evidence, patterns, OSS options (verified or to research), tradeoffs, KB evidence. */
export function Patterns() {
  const q = useApi<any>("/api/engineering/patterns?evidence=5");
  const [area, setArea] = useState<string>("");
  return (
    <Q q={q} rows={8}>
      {(d) => {
        const cur = d.areas.find((a: any) => a.id === area) ?? d.areas[0];
        return (
          <div className="space-y-3">
            <Note>{d.policy}</Note>
            <div className="grid lg:grid-cols-[16rem_1fr] gap-4">
              <div className="space-y-1">
                {d.areas.map((a: any) => {
                  const verified = a.oss_options.filter((o: any) => o.status === "verified").length;
                  return (
                    <button key={a.id} onClick={() => setArea(a.id)} className={`w-full text-left rounded-lg px-3 py-2 border ${cur?.id === a.id ? "border-accent bg-accent-soft" : "border-line bg-panel hover:bg-panel2"}`}>
                      <div className="text-[13px] font-medium">{a.name}</div>
                      <div className="text-[11px] text-faint">{label(a.domain)} · {a.patterns.length} pattern{a.patterns.length === 1 ? "" : "s"} · {verified}/{a.oss_options.length} OSS verified</div>
                    </button>
                  );
                })}
              </div>
              {cur && <Area a={cur} />}
            </div>
          </div>
        );
      }}
    </Q>
  );
}

function Area({ a }: { a: any }) {
  const dd = a.doddy ?? {};
  return (
    <div className="space-y-3">
      <Card title={`${a.name} — DODDY today`} subtitle={dd.summary}>
        <div className="space-y-2 text-[12.5px]">
          {(dd.capabilities ?? []).map((c: any) => (
            <div key={c.id} className="border border-line rounded-lg p-2.5">
              <div className="flex flex-wrap gap-1.5 items-center"><b>{c.name}</b><Badge>{label(c.inventory_status)}</Badge>
                <Tag tone={c.evidence_class === "code_and_tests" ? "pos" : "gap"}>{c.evidence_label}</Tag>
                <span className="text-faint num">{c.wired_source_paths}/{c.source_paths} source paths wired</span></div>
              <div className="text-dim mt-1">{c.description}</div>
              <div className="flex flex-wrap gap-1 mt-1">{(c.existing_paths ?? c.inventory_evidence_paths ?? []).map((p: string) => <Path key={p} p={p} />)}</div>
            </div>
          ))}
          {!dd.capabilities?.length && <div className="text-faint">No inventory capability in this area.</div>}
          {dd.gaps?.length > 0 && <KV k="Gaps"><List items={dd.gaps.map((g: any) => <>{g.title} <span className="text-faint">({g.priority})</span></>)} /></KV>}
          {dd.risks?.length > 0 && <KV k="Risks"><List items={dd.risks.map((r: any) => <>{r.title} <span className="text-faint">({label(r.kind)}{r.severity ? `, ${r.severity}` : ""})</span></>)} /></KV>}
        </div>
      </Card>
      <Card title="Candidate patterns">
        <div className="grid md:grid-cols-2 gap-3 text-[12.5px]">
          {a.patterns.map((p: any) => (
            <div key={p.id} className="border border-line rounded-lg p-2.5">
              <div className="font-medium flex flex-wrap gap-1.5 items-center">{p.name}{p.maturity && <Badge>{label(p.maturity)}</Badge>}</div>
              <div className="text-dim">{p.summary}</div>
              {p.source && <div className="text-faint text-[11px]">source: {typeof p.source === "string" ? p.source : JSON.stringify(p.source)}</div>}
              {p.pros?.length > 0 && <div className="mt-1"><span className="inline-flex items-center gap-1.5"><Dot color="var(--viz)" />Pros</span><List items={p.pros} /></div>}
              {p.cons?.length > 0 && <div className="mt-1"><span className="inline-flex items-center gap-1.5"><Dot color="var(--viz-neg)" />Cons</span><List items={p.cons} /></div>}
            </div>
          ))}
        </div>
      </Card>
      <Card title="Open-source options" subtitle="Verified = named in a KB record or a DODDY repository file (listed). Others are marked to research.">
        <div className="space-y-2 text-[12.5px]">
          {a.oss_options.map((o: any) => (
            <div key={o.name} className="border border-line rounded-lg p-2.5">
              <div className="flex flex-wrap items-center gap-1.5"><b>{o.name}</b>
                <Tag tone={o.status === "verified" ? "pos" : "gap"}>{o.status === "verified" ? "verified mention" : "to research"}</Tag>
                {o.repo_files > 0 && <span className="text-faint">mentioned in {o.repo_files} DODDY files</span>}</div>
              {o.kb_records?.length > 0 && <div className="mt-1 space-y-0.5">{o.kb_records.map((r: any) => (
                <div key={r.id} className="flex flex-wrap gap-1.5 items-baseline"><Badge>{r.kind}</Badge><span>{r.title}</span><SourceLink url={r.url} /></div>
              ))}</div>}
              {o.repo_mentions?.length > 0 && <div className="mt-1 space-y-0.5">{o.repo_mentions.map((m: any, i: number) => (
                <div key={i}><Path p={`${m.path}:${m.line}`} /> <span className="text-dim">{m.excerpt}</span></div>
              ))}</div>}
            </div>
          ))}
        </div>
      </Card>
      <div className="grid md:grid-cols-2 gap-4">
        <Card title="Tradeoffs" subtitle={[a.tradeoffs?.note, a.tradeoffs?.source].filter(Boolean).join(" · ") || undefined}><List items={a.tradeoffs?.items ?? a.tradeoffs} /></Card>
        <Card title="Knowledge-base evidence" subtitle="Hybrid search hits for this area">
          {!a.kb_evidence?.length ? <div className="text-faint text-[12.5px]">No KB records matched.</div> : (
            <ul className="space-y-1 text-[12.5px]">{a.kb_evidence.map((r: any) => (
              <li key={r.id} className="flex flex-wrap gap-1.5 items-baseline"><Badge>{r.kind}</Badge><span>{r.title}</span>{r.published && <span className="text-faint num">{r.published}</span>}<SourceLink url={r.url} /></li>
            ))}</ul>
          )}
        </Card>
      </div>
    </div>
  );
}
