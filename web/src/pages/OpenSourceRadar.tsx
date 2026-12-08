import { GitFork, Search } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { BookmarkButton } from "../components/Actions";
import { Chart } from "../components/Chart";
import { Badge, Card, Empty, Input, Note, PageHeader, Q, Select, SourceLink, Stat } from "../components/ui";
import { useApi } from "../lib/api";
import { fmtAgo, fmtDate, PALETTE } from "../lib/format";
import { fmtNum, TableWrap } from "./b/common";
import { safeHref } from "../lib/format";

type Repo = { id: string; title: string; url: string; published?: string; summary?: string; topic?: string; attrs?: any };

const PERMISSIVE = /^(MIT|Apache|BSD|ISC|0BSD|Unlicense|CC0|Zlib|MPL)/i;
const COPYLEFT = /^(GPL|AGPL|LGPL|EUPL|SSPL|OSL)/i;

function licenceClass(l?: string | null) {
  if (!l) return "unknown";
  if (l === "NOASSERTION" || l === "Other") return "other";
  if (COPYLEFT.test(l)) return "copyleft";
  if (PERMISSIVE.test(l)) return "permissive";
  return "other";
}

function maintenance(meta: any): { label: string; color: string } {
  if (!meta || meta.pushed_at === undefined) return { label: "unknown", color: "#64748b" };
  if (meta.archived) return { label: "archived", color: "#dc2626" };
  if (!meta.pushed_at) return { label: "unknown", color: "#64748b" };
  const days = (Date.now() - new Date(meta.pushed_at).getTime()) / 86400000;
  if (days <= 90) return { label: "active (push ≤90d)", color: "#16a34a" };
  if (days <= 365) return { label: "slowing (push ≤1y)", color: "#d97706" };
  return { label: "stale (push >1y)", color: "#dc2626" };
}

/** Engineering-value signals derived ONLY from fields present on the record. No synthetic score. */
function signals(r: Repo) {
  const a = r.attrs ?? {};
  const m = a.meta ?? {};
  const out: { label: string; color: string; title: string }[] = [];
  const lc = licenceClass(m.license);
  if (lc === "permissive") out.push({ label: "reusable licence", color: "#16a34a", title: `${m.license}: permissive — verify NOTICE/attribution terms` });
  if (lc === "copyleft") out.push({ label: "copyleft", color: "#d97706", title: `${m.license}: reuse obligations; study only unless cleared` });
  if (lc === "unknown" && m.stars !== undefined) out.push({ label: "no licence", color: "#dc2626", title: "No licence detected: all rights reserved by default — reference only" });
  if ((a.failure_modes ?? []).length) out.push({ label: `${a.failure_modes.length} failure-mode link${a.failure_modes.length > 1 ? "s" : ""}`, color: "#7c3aed", title: `Classified against: ${a.failure_modes.join(", ")}` });
  if ((a.entities ?? []).length) out.push({ label: "competitor-related", color: "#0284c7", title: a.entities.join(", ") });
  if (r.topic === "doddy_engineering") out.push({ label: "DODDY research", color: "#0d9488", title: "Found by a DODDY-engineering research question" });
  return out;
}

export default function OpenSourceRadar() {
  const q = useApi<{ repos: Repo[]; github_sources: any[]; note: string }>("/api/opensource");
  const [text, setText] = useState("");
  const [lang, setLang] = useState("");
  const [lic, setLic] = useState("");
  const [maint, setMaint] = useState("");
  const [kind, setKind] = useState("");
  const [sort, setSort] = useState("stars");

  return (
    <div>
      <PageHeader icon={<GitFork size={18} />} title="Open-Source Radar"
        subtitle="Open-source agent projects discovered by research jobs and GitHub repositories cited in evidence — candidates for reuse, study or benchmarking." />
      <div className="mb-4">
        <Note>
          {q.data?.note} Licence, stars and push dates are copied from the GitHub API at discovery time and can be stale or missing.
          <b> Verify licence terms, maintenance status and security posture on GitHub before reusing any code.</b> Engineering-value signals below are
          derived only from the available fields — there is no hidden quality score.
        </Note>
      </div>
      <Q q={q} rows={8}>
        {(d) => {
          const isRepo = (r: Repo) => r.attrs?.meta?.stars !== undefined;
          const langs = [...new Set(d.repos.map((r) => r.attrs?.meta?.language).filter(Boolean))].sort() as string[];
          const t = text.toLowerCase();
          const rows = d.repos.filter((r) => {
            const m = r.attrs?.meta ?? {};
            if (t && !`${r.title} ${r.summary ?? ""} ${(r.attrs?.themes ?? []).join(" ")}`.toLowerCase().includes(t)) return false;
            if (lang && m.language !== lang) return false;
            if (lic && licenceClass(m.license) !== lic) return false;
            if (maint && !maintenance(m).label.startsWith(maint)) return false;
            if (kind === "repo" && !isRepo(r)) return false;
            if (kind === "other" && isRepo(r)) return false;
            return true;
          }).sort((a, b) => sort === "stars" ? (b.attrs?.meta?.stars ?? -1) - (a.attrs?.meta?.stars ?? -1)
            : sort === "pushed" ? String(b.attrs?.meta?.pushed_at ?? "").localeCompare(String(a.attrs?.meta?.pushed_at ?? ""))
              : a.title.localeCompare(b.title));
          const withMeta = d.repos.filter(isRepo);
          const licCounts: Record<string, number> = {};
          for (const r of withMeta) { const c = licenceClass(r.attrs.meta.license); licCounts[c] = (licCounts[c] ?? 0) + 1; }
          const langCounts: Record<string, number> = {};
          for (const r of withMeta) { const l = r.attrs.meta.language ?? "unknown"; langCounts[l] = (langCounts[l] ?? 0) + 1; }
          const active = withMeta.filter((r) => maintenance(r.attrs.meta).label.startsWith("active")).length;
          return (
            <div className="space-y-4">
              <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
                <Stat label="Projects" value={d.repos.length} hint={`${withMeta.length} with GitHub metadata`} />
                <Stat label="Active (≤90d)" value={active} hint="by last push date" />
                <Stat label="Permissive licence" value={licCounts.permissive ?? 0} hint={`${licCounts.copyleft ?? 0} copyleft · ${licCounts.unknown ?? 0} none`} />
                <Stat label="Languages" value={Object.keys(langCounts).length} />
                <Stat label="GitHub URLs in evidence" value={d.github_sources.length} />
              </div>
              <div className="grid lg:grid-cols-2 gap-4">
                <Card title="Licence classes" subtitle="Projects with GitHub metadata">
                  <Chart height={200} ariaLabel="Licence class distribution" option={{
                    tooltip: { trigger: "item" },
                    series: [{ type: "pie", radius: ["45%", "75%"], data: Object.entries(licCounts).map(([k, v]) => ({ name: k, value: v, itemStyle: { color: { permissive: "#16a34a", copyleft: "#d97706", unknown: "#dc2626", other: "#64748b" }[k] } })), label: { formatter: "{b}: {c}" } }],
                  }} />
                </Card>
                <Card title="Primary languages">
                  <Chart height={200} ariaLabel="Projects by primary language" option={{
                    tooltip: { trigger: "axis" },
                    xAxis: { type: "category", data: Object.keys(langCounts), axisLabel: { rotate: 30, fontSize: 10 } },
                    yAxis: { type: "value", minInterval: 1 },
                    series: [{ type: "bar", data: Object.values(langCounts), itemStyle: { color: PALETTE[0] }, barMaxWidth: 22 }],
                  }} />
                </Card>
              </div>

              <Card pad={false} title="Projects" actions={<span className="text-faint text-[12px]">{rows.length} of {d.repos.length}</span>}>
                <div className="flex flex-wrap gap-2 items-center px-4 py-2.5 border-b border-line">
                  <div className="relative">
                    <Search size={13} className="absolute left-2 top-2.5 text-faint" />
                    <Input aria-label="Filter projects" placeholder="Filter name, summary, theme…" value={text} onChange={(e) => setText(e.target.value)} className="pl-7 w-60" />
                  </div>
                  <Select label="Type" value={kind} onChange={setKind} options={[{ value: "", label: "All" }, { value: "repo", label: "Repos w/ metadata" }, { value: "other", label: "Discussions / studies" }]} />
                  <Select label="Language" value={lang} onChange={setLang} options={[{ value: "", label: "All" }, ...langs.map((l) => ({ value: l, label: l }))]} />
                  <Select label="Licence" value={lic} onChange={setLic} options={[{ value: "", label: "All" }, ...["permissive", "copyleft", "other", "unknown"].map((l) => ({ value: l, label: l }))]} />
                  <Select label="Maintenance" value={maint} onChange={setMaint} options={[{ value: "", label: "All" }, ...["active", "slowing", "stale", "archived", "unknown"].map((l) => ({ value: l, label: l }))]} />
                  <Select label="Sort" value={sort} onChange={setSort} options={[{ value: "stars", label: "Stars" }, { value: "pushed", label: "Last push" }, { value: "name", label: "Name" }]} />
                </div>
                <TableWrap>
                  {rows.length === 0 ? <Empty title="No projects match" /> : (
                    <table className="data">
                      <thead><tr><th>Project</th><th className="text-right">Stars</th><th>Licence</th><th>Language</th><th>Maintenance</th><th>Last push</th><th>Engineering-value signals</th><th /></tr></thead>
                      <tbody>
                        {rows.map((r) => {
                          const m = r.attrs?.meta ?? {};
                          const mt = maintenance(m);
                          const hasGh = m.stars !== undefined;
                          return (
                            <tr key={r.id}>
                              <td className="min-w-[260px] max-w-[420px]">
                                <a href={safeHref(r.url)} target="_blank" rel="noopener noreferrer" className="font-medium hover:underline">{r.title}</a>
                                {r.summary && <div className="text-dim text-[12px] line-clamp-2">{r.summary}</div>}
                                <div className="flex flex-wrap gap-1 mt-1">
                                  {(r.attrs?.themes ?? []).slice(0, 4).map((th: string) => <Badge key={th}>{th.replace(/_/g, " ")}</Badge>)}
                                  {m.hn_url && <SourceLink url={m.hn_url} label={`HN · ${m.points ?? 0} pts`} />}
                                </div>
                              </td>
                              <td className="num text-right">{hasGh ? fmtNum(m.stars) : <span className="text-faint">unknown</span>}</td>
                              <td className="text-[12px]">{m.license ?? <span className="text-faint">unknown</span>}</td>
                              <td className="text-[12px]">{m.language ?? <span className="text-faint">unknown</span>}</td>
                              <td><Badge color={mt.color}>{mt.label}</Badge>{m.open_issues !== undefined && <div className="text-faint text-[11px] mt-0.5">{m.open_issues} open issues</div>}</td>
                              <td className="num text-[12px] whitespace-nowrap">{m.pushed_at ? <span title={fmtDate(m.pushed_at)}>{fmtAgo(m.pushed_at)}</span> : <span className="text-faint">unknown</span>}</td>
                              <td className="min-w-[180px]">
                                <div className="flex flex-wrap gap-1">
                                  {signals(r).map((s) => <Badge key={s.label} color={s.color} title={s.title}>{s.label}</Badge>)}
                                  {signals(r).length === 0 && <span className="text-faint text-[12px]">insufficient data</span>}
                                </div>
                                {(r.attrs?.failure_modes ?? []).length > 0 && (
                                  <div className="text-[11px] mt-1">{r.attrs.failure_modes.map((f: string) => <Link key={f} to={`/failures#${f}`} className="mr-1.5">{f}</Link>)}</div>
                                )}
                              </td>
                              <td><BookmarkButton type="document" id={r.id} label={r.title} /></td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  )}
                </TableWrap>
              </Card>

              <Card pad={false} title="GitHub URLs cited in evidence" subtitle="Sources on github.com referenced by capability records, research findings or PAEval evidence">
                <TableWrap maxH="max-h-[420px]">
                  {d.github_sources.length === 0 ? <Empty title="No GitHub sources" /> : (
                    <table className="data">
                      <thead><tr><th>URL</th><th>Title</th><th>Source kind</th><th>First seen</th></tr></thead>
                      <tbody>
                        {d.github_sources.map((s) => (
                          <tr key={s.url}>
                            <td className="text-[12px] max-w-[360px]"><a href={safeHref(s.url)} target="_blank" rel="noopener noreferrer" className="break-all hover:underline">{s.url.replace("https://github.com/", "")}</a></td>
                            <td className="text-[12.5px]">{s.title ?? "—"}</td>
                            <td>{s.kind ? <Badge>{s.kind.replace(/_/g, " ")}</Badge> : <span className="text-faint">—</span>}</td>
                            <td className="num text-[12px] whitespace-nowrap">{fmtDate(s.first_seen)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </TableWrap>
              </Card>
            </div>
          );
        }}
      </Q>
    </div>
  );
}
