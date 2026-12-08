import { AlertTriangle, ClipboardList, Code2, FileCode2, GitCommit, ListChecks, Wrench } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Chart } from "../components/Chart";
import { useEvidence } from "../components/Evidence";
import { Badge, Button, Card, Empty, Input, Note, PageHeader, Q, Select, Stat, StatusPill, Tabs } from "../components/ui";
import { useApi } from "../lib/api";
import { DOMAIN_LABEL, fmtDate, PALETTE, pct, STATUS_META } from "../lib/format";
import { CopyButton, fmtNum, groupBy, KV, Modal, SectionTitle, SeverityBadge, TableWrap } from "./b/common";

type TabId = "overview" | "capabilities" | "risks" | "recommendations";
const SEV_RANK: Record<string, number> = { critical: 0, high: 1, medium: 2, low: 3 };

export default function DoddyEngineering() {
  const q = useApi<any>("/api/doddy");
  const [tab, setTab] = useState<TabId>("overview");
  return (
    <div>
      <PageHeader icon={<Wrench size={18} />} title="DODDY Engineering"
        subtitle="What DODDY actually implements at the pinned commit, how that compares to competitors per domain, where the risks are, and what to build next." />
      <Q q={q} rows={8} isEmpty={(d) => !d.available}
        empty={<Card><Empty title="DODDY inventory not available">Run the <span className="num">doddy_ingest</span> job from <Link to="/research-ops">Research Ops</Link> to scan the repository.</Empty></Card>}>
        {(d) => {
          const inv = d.inventory ?? {};
          const scan = d.scan ?? {};
          return (
            <div>
              <div className="grid grid-cols-2 md:grid-cols-6 gap-3 mb-4">
                <Stat label="Commit" value={<span className="text-lg">{String(d.commit ?? "").slice(0, 8) || "—"}</span>} hint={`analysed ${fmtDate(d.analysed_at)}`} />
                <Stat label="Capabilities" value={inv.capabilities?.length ?? 0} hint={`${(inv.capabilities ?? []).filter((c: any) => c.status === "implemented").length} implemented`} />
                <Stat label="Missing" value={inv.missing_capabilities?.length ?? 0} tone="warn" hint={`${(inv.missing_capabilities ?? []).filter((c: any) => c.priority === "high").length} high priority`} />
                <Stat label="High-severity risks" tone="bad"
                  value={[...(inv.limitations ?? []), ...(inv.tech_debt ?? []), ...(inv.reliability_risks ?? [])].filter((x: any) => x.severity === "high" || x.severity === "critical").length} />
                <Stat label="Lines of code" value={fmtNum(Object.values(scan.lines_of_code ?? {}).reduce((a: number, b: any) => a + Number(b), 0) as number)} hint={`${fmtNum(scan.files)} files`} />
                <Stat label="Test files" value={fmtNum(scan.test_files)} hint={`${scan.test_dirs?.length ?? 0} test roots`} />
              </div>
              <Tabs value={tab} onChange={setTab} tabs={[
                { id: "overview", label: "Repo snapshot" },
                { id: "capabilities", label: `Capabilities & coverage (${inv.capabilities?.length ?? 0})` },
                { id: "risks", label: "Limitations & risks" },
                { id: "recommendations", label: "Recommendations" },
              ]} />
              {tab === "overview" && <Overview d={d} />}
              {tab === "capabilities" && <Capabilities d={d} />}
              {tab === "risks" && <Risks inv={inv} />}
              {tab === "recommendations" && <Recommendations commit={d.commit} />}
            </div>
          );
        }}
      </Q>
    </div>
  );
}

function Overview({ d }: { d: any }) {
  const inv = d.inventory;
  const scan = d.scan ?? {};
  const loc = Object.entries(scan.lines_of_code ?? {}).sort((a: any, b: any) => b[1] - a[1]) as [string, number][];
  const files = Object.entries(scan.languages ?? {}).sort((a: any, b: any) => b[1] - a[1]) as [string, number][];
  const top = Object.entries(scan.top_level ?? {}).sort((a: any, b: any) => b[1] - a[1]).slice(0, 18) as [string, number][];
  return (
    <div className="space-y-4">
      <div className="grid lg:grid-cols-3 gap-4">
        <Card className="lg:col-span-2" title={<span className="flex items-center gap-1.5"><GitCommit size={13} />{inv.repo} @ {String(d.commit).slice(0, 12)}</span>}
          subtitle={scan.commit_subject ? `${fmtDate(scan.commit_date)} · ${scan.commit_subject}` : undefined}>
          <p className="text-[13px] leading-relaxed mb-3">{inv.summary}</p>
          <Note><b>Method.</b> {inv.method}</Note>
          {scan.available === false && <div className="mt-2"><Note>Automated repository scan unavailable; figures below come from the analyst inventory only.</Note></div>}
        </Card>
        <Card title="Tests">
          <p className="text-[12.5px] leading-relaxed mb-2">{inv.tests?.summary}</p>
          <SectionTitle>Test paths</SectionTitle>
          <ul className="num text-[11.5px] space-y-0.5">{(inv.tests?.paths ?? []).map((p: string) => <li key={p}>{p}</li>)}</ul>
        </Card>
      </div>
      <div className="grid lg:grid-cols-3 gap-4">
        <Card title="Lines of code by language" subtitle={`Scanned ${fmtDate(scan.scanned_at)}`}>
          {loc.length ? <Chart height={260} ariaLabel="Lines of code by language" option={{
            tooltip: { trigger: "item" },
            series: [{ type: "pie", radius: ["40%", "72%"], data: loc.map(([k, v]) => ({ name: k, value: v })), label: { formatter: "{b}\n{d}%", fontSize: 10 } }],
          }} /> : <Empty title="No scan data" />}
        </Card>
        <Card title="Files by language">
          {files.length ? <Chart height={260} ariaLabel="Files by language" option={{
            tooltip: { trigger: "axis" }, xAxis: { type: "value" },
            yAxis: { type: "category", data: files.map(([k]) => k), inverse: true },
            series: [{ type: "bar", data: files.map(([, v]) => v), itemStyle: { color: PALETTE[1] }, barMaxWidth: 14 }],
          }} /> : <Empty title="No scan data" />}
        </Card>
        <Card title="Top-level directories (files)">
          {top.length ? <Chart height={260} ariaLabel="Files per top-level directory" option={{
            tooltip: { trigger: "axis" }, xAxis: { type: "value" },
            yAxis: { type: "category", data: top.map(([k]) => k), inverse: true, axisLabel: { fontSize: 10 } },
            series: [{ type: "bar", data: top.map(([, v]) => v), itemStyle: { color: PALETTE[2] }, barMaxWidth: 12 }],
          }} /> : <Empty title="No scan data" />}
        </Card>
      </div>
      <div className="grid lg:grid-cols-2 gap-4">
        <Card pad={false} title={`Architecture components (${inv.architecture?.length ?? 0})`} actions={<Link to="/architecture" className="text-[12px]">Patterns →</Link>}>
          <TableWrap maxH="max-h-[420px]">
            <table className="data">
              <thead><tr><th>Component</th><th>Tech</th></tr></thead>
              <tbody>
                {(inv.architecture ?? []).map((c: any) => (
                  <tr key={c.id}>
                    <td className="min-w-[240px]"><div className="font-medium">{c.component}</div><div className="text-dim text-[12px]">{c.description}</div>
                      <div className="num text-faint text-[11px] mt-0.5">{c.paths.slice(0, 3).join(" · ")}</div></td>
                    <td><div className="flex flex-wrap gap-1">{c.tech.slice(0, 6).map((t: string) => <Badge key={t}>{t}</Badge>)}</div></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableWrap>
        </Card>
        <div className="space-y-4">
          <Card pad={false} title={`Integrations (${inv.integrations?.length ?? 0})`}>
            <TableWrap maxH="max-h-[220px]">
              <table className="data">
                <thead><tr><th>Integration</th><th>Kind</th><th>Status</th></tr></thead>
                <tbody>{(inv.integrations ?? []).map((x: any) => (
                  <tr key={x.name}><td className="text-[12.5px]" title={(x.paths ?? []).join("\n")}>{x.name}</td><td><Badge>{x.kind}</Badge></td><td><StatusPill status={x.status} /></td></tr>
                ))}</tbody>
              </table>
            </TableWrap>
          </Card>
          <Card pad={false} title={`Dependencies (${inv.dependencies?.length ?? 0})`}>
            <TableWrap maxH="max-h-[220px]">
              <table className="data">
                <thead><tr><th>Package</th><th>Version</th><th>Purpose</th></tr></thead>
                <tbody>{(inv.dependencies ?? []).map((x: any, i: number) => (
                  <tr key={i}><td className="text-[12.5px]">{x.name} <span className="text-faint text-[11px]">{x.ecosystem}</span></td><td className="num text-[12px]">{x.version ?? "—"}</td><td className="text-[12px] text-dim">{x.purpose}</td></tr>
                ))}</tbody>
              </table>
            </TableWrap>
          </Card>
        </div>
      </div>
    </div>
  );
}

function Capabilities({ d }: { d: any }) {
  const inv = d.inventory;
  const caps: any[] = inv.capabilities ?? [];
  const coverage: Record<string, any> = d.coverage ?? {};
  const [domain, setDomain] = useState("");
  const [status, setStatus] = useState("");
  const [text, setText] = useState("");
  const ev = useEvidence();
  const domains = [...new Set([...caps.map((c) => c.domain), ...Object.keys(coverage)])].sort();
  const doddyBest = (dom: string) => {
    const cs = caps.filter((c) => c.domain === dom);
    if (!cs.length) return null;
    return cs.reduce((a, b) => ((STATUS_META[b.status]?.rank ?? 9) < (STATUS_META[a.status]?.rank ?? 9) ? b : a)).status;
  };
  const missingBy = groupBy(inv.missing_capabilities ?? [], (m: any) => m.domain);
  const covDomains = Object.keys(coverage).sort();
  const t = text.toLowerCase();
  const filtered = caps.filter((c) => (!domain || c.domain === domain) && (!status || c.status === status) && (!t || `${c.name} ${c.description} ${c.notes ?? ""}`.toLowerCase().includes(t)));
  const grouped = groupBy(filtered, (c) => c.domain);
  return (
    <div className="space-y-4">
      <Card title="Competitor coverage vs DODDY, per domain"
        subtitle="Bars: number of profiled competitors whose strongest record in the domain is independently observed / documented / limited. DODDY status is the strongest status in the inventory for that domain.">
        {covDomains.length ? (
          <div className="grid lg:grid-cols-[1fr_360px] gap-4">
            <Chart height={Math.max(280, covDomains.length * 30 + 60)} ariaLabel="Competitor coverage per domain"
              onEvents={{ click: (e: any) => { const dm = covDomains[e.dataIndex]; if (dm) setDomain(dm === domain ? "" : dm); } }}
              option={{
                tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
                legend: { top: 0 }, grid: { top: 30 },
                xAxis: { type: "value", name: "competitors" },
                yAxis: { type: "category", inverse: true, data: covDomains.map((k) => `${DOMAIN_LABEL[k] ?? k}  [DODDY: ${STATUS_META[doddyBest(k) ?? ""]?.label ?? "none"}]`), axisLabel: { fontSize: 10 } },
                series: (["verified", "documented", "limited"] as const).map((s) => ({
                  type: "bar", stack: "c", name: STATUS_META[s].label, itemStyle: { color: STATUS_META[s].color },
                  data: covDomains.map((k) => (coverage[k]?.[s] ?? []).length), barMaxWidth: 16,
                })),
              }} />
            <TableWrap maxH="max-h-[420px]">
              <table className="data">
                <thead><tr><th>Domain</th><th>DODDY</th><th className="text-right">Comp. share</th><th className="text-right">Gaps</th></tr></thead>
                <tbody>
                  {covDomains.map((k) => {
                    const c = coverage[k];
                    const strong = (c.verified?.length ?? 0) + (c.documented?.length ?? 0);
                    return (
                      <tr key={k} className={domain === k ? "bg-accent-soft" : ""}>
                        <td><button className="text-left hover:underline text-[12.5px]" onClick={() => setDomain(domain === k ? "" : k)}>{DOMAIN_LABEL[k] ?? k}</button></td>
                        <td>{doddyBest(k) ? <StatusPill status={doddyBest(k)} /> : <span className="text-faint text-[12px]">no record</span>}</td>
                        <td className="num text-right text-[12px]" title={`${strong} of ${c.total} profiled document or verify`}>{pct(c.total ? strong / c.total : 0)}</td>
                        <td className="num text-right text-[12px]">{missingBy[k]?.length ?? 0}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </TableWrap>
          </div>
        ) : <Empty title="No coverage data" />}
      </Card>

      <div className="flex flex-wrap gap-2 items-center">
        <Input aria-label="Filter capabilities" placeholder="Filter capabilities…" value={text} onChange={(e) => setText(e.target.value)} className="w-60" />
        <Select label="Domain" value={domain} onChange={setDomain} options={[{ value: "", label: "All domains" }, ...domains.map((x) => ({ value: x, label: DOMAIN_LABEL[x] ?? x }))]} />
        <Select label="Status" value={status} onChange={setStatus} options={[{ value: "", label: "All" }, ...["implemented", "partial", "experimental", "planned", "missing"].map((x) => ({ value: x, label: STATUS_META[x].label }))]} />
        <span className="text-faint text-[12px]">{filtered.length} capabilities</span>
      </div>

      {Object.entries(grouped).sort().map(([dom, cs]) => {
        const c = coverage[dom];
        return (
          <Card key={dom} pad={false} title={DOMAIN_LABEL[dom] ?? dom}
            subtitle={c ? `Competitors: ${c.verified?.length ?? 0} independently observed · ${c.documented?.length ?? 0} documented · ${c.limited?.length ?? 0} limited of ${c.total} profiled` : undefined}
            actions={c && <Button size="sm" variant="ghost" onClick={() => ev({
              kind: "custom", title: `Competitor coverage · ${DOMAIN_LABEL[dom] ?? dom}`,
              body: <CoverageBody c={c} />,
            })}>Who covers this?</Button>}>
            <TableWrap maxH="max-h-none">
              <table className="data">
                <thead><tr><th>Capability</th><th>Status</th><th>Evidence (type · paths)</th></tr></thead>
                <tbody>
                  {cs.map((x: any) => (
                    <tr key={x.id}>
                      <td className="min-w-[300px]"><div className="font-medium">{x.name}</div><div className="text-dim text-[12px]">{x.description}</div>
                        {x.notes && <div className="text-faint text-[11.5px] mt-0.5">Note: {x.notes}</div>}</td>
                      <td><StatusPill status={x.status} /></td>
                      <td className="min-w-[260px]">
                        <Badge>{x.evidence_type ?? "—"}</Badge>
                        <ul className="num text-[11px] text-dim mt-1 space-y-0.5">{(x.evidence_paths ?? []).map((p: string) => <li key={p} className="break-all"><FileCode2 size={10} className="inline mr-1" />{p}</li>)}</ul>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableWrap>
            {missingBy[dom]?.length ? (
              <div className="px-4 py-2.5 border-t border-line">
                <SectionTitle>Missing in this domain</SectionTitle>
                <ul className="space-y-1">{missingBy[dom].map((m: any) => (
                  <li key={m.id} className="text-[12.5px] flex flex-wrap gap-1.5 items-baseline"><SeverityBadge level={m.priority} prefix="priority" /><b>{m.title}</b><span className="text-dim">{m.rationale}</span></li>
                ))}</ul>
              </div>
            ) : null}
          </Card>
        );
      })}
      {filtered.length === 0 && <Card><Empty title="No capabilities match" /></Card>}
    </div>
  );
}

function CoverageBody({ c }: { c: any }) {
  return (
    <div className="space-y-3">
      <Note>Derived from PAEval capability records: each competitor counted under its strongest current status in the domain. Unknown is not unsupported.</Note>
      {(["verified", "documented", "limited"] as const).map((s) => (
        <div key={s}>
          <SectionTitle>{STATUS_META[s].label} ({c[s]?.length ?? 0})</SectionTitle>
          <div className="flex flex-wrap gap-1">{(c[s] ?? []).map((n: string) => <Badge key={n} color={STATUS_META[s].color}>{n}</Badge>)}</div>
          {!(c[s] ?? []).length && <span className="text-faint text-[12px]">none</span>}
        </div>
      ))}
    </div>
  );
}

function Risks({ inv }: { inv: any }) {
  const sections: [string, any[], string][] = [
    ["Limitations", inv.limitations ?? [], "Functional limits users will hit"],
    ["Technical debt", inv.tech_debt ?? [], "Code-level debt slowing change"],
    ["Reliability risks", inv.reliability_risks ?? [], "Operational risks to uptime, correctness and trust"],
  ];
  const all = sections.flatMap(([k, xs]) => xs.map((x) => ({ ...x, kind: k })));
  const sevCounts = (["critical", "high", "medium", "low"] as const).map((s) => sections.map(([, xs]) => xs.filter((x) => x.severity === s).length));
  return (
    <div className="space-y-4">
      <div className="grid lg:grid-cols-[1fr_1fr] gap-4">
        <Card title="Severity by category">
          <Chart height={200} ariaLabel="Risk severity by category" option={{
            tooltip: { trigger: "axis", axisPointer: { type: "shadow" } }, legend: { top: 0 }, grid: { top: 30 },
            xAxis: { type: "category", data: sections.map(([k]) => k) }, yAxis: { type: "value", minInterval: 1 },
            series: (["critical", "high", "medium", "low"] as const).map((s, i) => ({ type: "bar", stack: "s", name: s, data: sevCounts[i], itemStyle: { color: { critical: "#b91c1c", high: "#dc2626", medium: "#d97706", low: "#0d9488" }[s] }, barMaxWidth: 40 })),
          }} />
        </Card>
        <Card title={`Missing capabilities (${inv.missing_capabilities?.length ?? 0})`} pad={false}>
          <TableWrap maxH="max-h-[230px]">
            <table className="data">
              <thead><tr><th>Capability</th><th>Domain</th><th>Priority</th></tr></thead>
              <tbody>{[...(inv.missing_capabilities ?? [])].sort((a, b) => (SEV_RANK[a.priority] ?? 9) - (SEV_RANK[b.priority] ?? 9)).map((m: any) => (
                <tr key={m.id}><td className="text-[12.5px]" title={m.rationale}><div className="font-medium">{m.title}</div><div className="text-dim text-[11.5px]">{m.description}</div></td>
                  <td className="text-[12px]">{DOMAIN_LABEL[m.domain] ?? m.domain}</td><td><SeverityBadge level={m.priority} /></td></tr>
              ))}</tbody>
            </table>
          </TableWrap>
        </Card>
      </div>
      <div className="grid lg:grid-cols-3 gap-4">
        {sections.map(([title, xs, sub]) => (
          <Card key={title} title={<span className="flex items-center gap-1.5"><AlertTriangle size={13} />{title} ({xs.length})</span>} subtitle={sub}>
            <ul className="space-y-2.5">
              {[...xs].sort((a, b) => (SEV_RANK[a.severity] ?? 9) - (SEV_RANK[b.severity] ?? 9)).map((x: any) => (
                <li key={x.id} className="border border-line rounded-lg p-2.5">
                  <div className="flex items-start gap-1.5 mb-1"><SeverityBadge level={x.severity} /><span className="font-medium text-[13px]">{x.title}</span></div>
                  <div className="text-dim text-[12.5px]">{x.description}</div>
                  <div className="num text-faint text-[11px] mt-1">{(x.paths ?? []).join(" · ")}</div>
                </li>
              ))}
              {xs.length === 0 && <li className="text-faint">None recorded.</li>}
            </ul>
          </Card>
        ))}
      </div>
      <Note>{all.length} items from a static, read-only review of the repository; severity is the analyst's judgement, not measured incident data.</Note>
    </div>
  );
}

function Recommendations({ commit }: { commit?: string }) {
  const q = useApi<any[]>("/api/doddy/recommendations");
  const [issue, setIssue] = useState<{ id: string; title: string } | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [prio, setPrio] = useState("");
  return (
    <div className="space-y-3">
      <Note>
        Ranked by a deterministic score joining the DODDY inventory, competitor capability coverage and classified user reports. “Draft GitHub issue”
        only renders markdown for you to copy — <b>nothing is posted</b> to GitHub.
      </Note>
      <Q q={q} rows={8} isEmpty={(d) => !d.length} empty={<Card><Empty title="No recommendations" /></Card>}>
        {(d) => {
          const list = d.filter((r) => !prio || r.priority === prio);
          const max = Math.max(...d.map((r) => r.score));
          return (
            <>
              <div className="flex items-center gap-2">
                <Select label="Priority" value={prio} onChange={setPrio} options={[{ value: "", label: "All" }, ...["high", "medium", "low"].map((p) => ({ value: p, label: p }))]} />
                <span className="text-faint text-[12px]">{list.length} recommendations</span>
              </div>
              <ol className="space-y-2.5">
                {list.map((r) => {
                  const rank = d.indexOf(r) + 1;
                  const isOpen = open === r.id;
                  return (
                    <li key={r.id} className="bg-panel border border-line rounded-xl">
                      <div className="flex flex-wrap items-center gap-3 px-4 py-3">
                        <span className="num text-faint w-6 text-right">#{rank}</span>
                        <div className="flex-1 min-w-[240px]">
                          <button className="text-left font-semibold hover:underline" onClick={() => setOpen(isOpen ? null : r.id)} aria-expanded={isOpen}>{r.title}</button>
                          <div className="text-dim text-[12.5px]">{r.problem}</div>
                        </div>
                        <Badge>{DOMAIN_LABEL[r.domain] ?? r.domain}</Badge>
                        <SeverityBadge level={r.priority} prefix="priority" />
                        <Badge title="confidence in the recommendation">conf. {r.confidence}</Badge>
                        <div className="w-28" title={`score ${r.score}`}>
                          <div className="num text-[12px] text-right">{r.score.toFixed(3)}</div>
                          <div className="h-1.5 bg-panel2 rounded-full overflow-hidden"><div className="h-full bg-accent" style={{ width: `${(r.score / max) * 100}%` }} /></div>
                        </div>
                        <Button size="sm" onClick={() => setOpen(isOpen ? null : r.id)}><ListChecks size={12} />{isOpen ? "Hide" : "Details"}</Button>
                        <Button size="sm" variant="primary" onClick={() => setIssue({ id: r.id, title: r.title })}><ClipboardList size={12} />Draft GitHub issue</Button>
                      </div>
                      {isOpen && <RecDetail r={r} commit={commit} />}
                    </li>
                  );
                })}
              </ol>
            </>
          );
        }}
      </Q>
      <Modal open={!!issue} onClose={() => setIssue(null)} title={issue ? `Draft issue · ${issue.title}` : ""}
        actions={issue && <IssueCopy id={issue.id} />}>
        {issue && <IssueBody id={issue.id} />}
      </Modal>
    </div>
  );
}

function RecDetail({ r, commit }: { r: any; commit?: string }) {
  const e = r.evidence ?? {};
  return (
    <div className="border-t border-line px-4 py-3 grid lg:grid-cols-2 gap-4 text-[12.5px]">
      <div className="space-y-3">
        <div><SectionTitle>Rationale</SectionTitle><p>{r.rationale}</p></div>
        <div>
          <SectionTitle>Evidence</SectionTitle>
          <KV k="Competitors">
            {e.competitors_with_capability?.length ?? 0} / {e.competitors_profiled ?? "?"} profiled ({pct(e.competitor_share)}) —{" "}
            {(e.competitors_with_capability ?? []).join(", ") || "none"}
          </KV>
          <KV k="User failures">
            {Object.entries(e.user_failure_reports ?? {}).map(([k, v]) => <Link key={k} to={`/failures#${k}`} className="mr-2">{k}: {String(v)}</Link>)}
            {!Object.keys(e.user_failure_reports ?? {}).length && <span className="text-faint">none classified</span>}
          </KV>
          {e.consumer_theme && <KV k="Consumer theme"><Link to="/consumers">{e.consumer_theme}</Link> · {e.consumer_theme_mentions} mentions (selected public reports)</KV>}
          <KV k="Basis"><span className="text-dim">{r.basis}</span></KV>
        </div>
        <div>
          <SectionTitle>Related DODDY capabilities</SectionTitle>
          <div className="flex flex-wrap gap-1">{(r.related_doddy_capabilities ?? []).map((c: any) => <span key={c.id} className="inline-flex items-center gap-1"><Badge>{c.name}</Badge><StatusPill status={c.status} /></span>)}</div>
        </div>
        <div>
          <SectionTitle>Relevant files {commit ? `(commit ${commit.slice(0, 8)})` : ""}</SectionTitle>
          <ul className="num text-[11px] text-dim space-y-0.5">{(r.relevant_files ?? []).map((f: string) => <li key={f} className="break-all"><Code2 size={10} className="inline mr-1" />{f}</li>)}</ul>
        </div>
      </div>
      <div className="space-y-3">
        <ListBlock title="Technical requirements" items={r.technical_requirements} />
        <ListBlock title="Alternatives" items={r.alternatives} />
        <ListBlock title="Acceptance criteria" items={r.acceptance_criteria} check />
        <div><SectionTitle>Evaluation plan</SectionTitle><p>{r.evaluation_plan}</p><Link to="/benchmarks" className="text-[12px]">Evaluation Lab →</Link></div>
      </div>
    </div>
  );
}

function ListBlock({ title, items, check }: { title: string; items?: string[]; check?: boolean }) {
  return (
    <div>
      <SectionTitle>{title}</SectionTitle>
      <ul className={check ? "space-y-0.5" : "list-disc pl-5 space-y-0.5"}>
        {(items ?? []).map((x) => <li key={x}>{check ? "☐ " : ""}{x}</li>)}
        {!(items ?? []).length && <li className="text-faint list-none">—</li>}
      </ul>
    </div>
  );
}

function useIssue(id: string) {
  return useApi<string>(`/api/doddy/recommendations/${encodeURIComponent(id)}/issue`, { staleTime: 300_000 } as any);
}

function IssueCopy({ id }: { id: string }) {
  const q = useIssue(id);
  return q.data ? <CopyButton text={q.data} label="Copy markdown" /> : null;
}

function IssueBody({ id }: { id: string }) {
  const q = useIssue(id);
  const text = useMemo(() => { const v: unknown = q.data; return typeof v === "string" ? v : v ? JSON.stringify(v, null, 2) : ""; }, [q.data]);
  return (
    <div className="space-y-2">
      <Note>Draft only. Review, edit and file it yourself — this dashboard does not create GitHub issues.</Note>
      <Q q={q} rows={10}>
        {() => <pre className="num text-[12px] whitespace-pre-wrap bg-panel2 border border-line rounded-lg p-3 select-all">{text}</pre>}
      </Q>
    </div>
  );
}
