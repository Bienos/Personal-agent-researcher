import { GitFork, Search } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { BookmarkButton } from "../components/Actions";
import { Badge, Card, Empty, Input, Note, PageHeader, Q, Select, SourceLink } from "../components/ui";
import { Dot, Fig, Hero, PickBars } from "../components/viz";
import { useApi } from "../lib/api";
import { fmtAgo, fmtDate, safeHref } from "../lib/format";
import { fmtNum, TableWrap } from "./b/common";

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

const LICENCE_CLASSES = [
  { key: "permissive", label: "permissive" },
  { key: "copyleft", label: "copyleft" },
  { key: "other", label: "other or unclear" },
  { key: "unknown", label: "none detected" },
];
const MAINT_KEYS = ["active", "slowing", "stale", "archived", "unknown"] as const;

/** Direction, not identity: a live project is blue, a dead one is red, the rest are gray. */
function maintenance(meta: any): { key: (typeof MAINT_KEYS)[number]; label: string; color: string } {
  if (!meta || meta.pushed_at === undefined) return { key: "unknown", label: "unknown", color: "var(--faint)" };
  if (meta.archived) return { key: "archived", label: "archived", color: "var(--viz-neg)" };
  if (!meta.pushed_at) return { key: "unknown", label: "unknown", color: "var(--faint)" };
  const days = (Date.now() - new Date(meta.pushed_at).getTime()) / 86400000;
  if (days <= 90) return { key: "active", label: "active (push ≤90d)", color: "var(--viz)" };
  if (days <= 365) return { key: "slowing", label: "slowing (push ≤1y)", color: "var(--viz-gray)" };
  return { key: "stale", label: "stale (push >1y)", color: "var(--viz-neg)" };
}

/** Engineering-value signals derived ONLY from fields present on the record. No synthetic score. */
function signals(r: Repo) {
  const a = r.attrs ?? {};
  const m = a.meta ?? {};
  const out: { label: string; title: string }[] = [];
  const lc = licenceClass(m.license);
  if (lc === "permissive") out.push({ label: "reusable licence", title: `${m.license}: permissive — verify NOTICE/attribution terms` });
  if (lc === "copyleft") out.push({ label: "copyleft", title: `${m.license}: reuse obligations; study only unless cleared` });
  if (lc === "unknown" && m.stars !== undefined) out.push({ label: "no licence", title: "No licence detected: all rights reserved by default — reference only" });
  if ((a.failure_modes ?? []).length) out.push({ label: `${a.failure_modes.length} failure-mode link${a.failure_modes.length > 1 ? "s" : ""}`, title: `Classified against: ${a.failure_modes.join(", ")}` });
  if ((a.entities ?? []).length) out.push({ label: "competitor-related", title: a.entities.join(", ") });
  if (r.topic === "doddy_engineering") out.push({ label: "DODDY research", title: "Found by a DODDY-engineering research question" });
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
            // licence, language and maintenance come from GitHub metadata, so a row without it can match none of them
            if ((lang || lic || maint) && !isRepo(r)) return false;
            if (lang && (lang === "unknown" ? !!m.language : m.language !== lang)) return false;
            if (lic && licenceClass(m.license) !== lic) return false;
            if (maint && maintenance(m).key !== maint) return false;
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
          const maintCounts: Record<string, number> = {};
          for (const r of withMeta) { const k = maintenance(r.attrs.meta).key; maintCounts[k] = (maintCounts[k] ?? 0) + 1; }
          const active = maintCounts.active ?? 0;
          const named = Object.entries(langCounts).filter(([k]) => k !== "unknown").sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
          const toggle = (cur: string, set: (v: string) => void) => (k: string) => set(cur === k ? "" : k);
          return (
            <div className="space-y-4">
              <div className="flex flex-wrap items-end gap-x-12 gap-y-6" data-testid="oss-kpis">
                <Hero value={d.repos.length}>projects<div className="text-[12px] text-faint">{withMeta.length} with GitHub metadata</div></Hero>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-x-8 gap-y-5 flex-1 min-w-[260px]">
                  <Fig n={active} label="active" hint={`pushed within 90 days, not archived · of ${withMeta.length}`} />
                  <Fig n={licCounts.permissive ?? 0} label="permissive licence" hint={`${licCounts.copyleft ?? 0} copyleft · ${licCounts.unknown ?? 0} none detected`} />
                  <Fig n={named.length} label="languages" hint={langCounts.unknown ? `${langCounts.unknown} with none listed` : undefined} />
                  <Fig n={d.github_sources.length} label="GitHub URLs in evidence" />
                </div>
              </div>
              <div className="grid lg:grid-cols-3 gap-4 items-start">
                <Card title="Licence" subtitle="Projects with GitHub metadata. Click a bar to filter the table.">
                  <div data-testid="oss-licence">
                    <PickBars active={lic} onPick={toggle(lic, setLic)}
                      items={LICENCE_CLASSES.map((c) => ({ key: c.key, label: c.label, value: licCounts[c.key] ?? 0, gap: c.key === "unknown" }))} />
                  </div>
                </Card>
                <Card title="Primary language" subtitle="Hatched: GitHub lists no language.">
                  <div data-testid="oss-language">
                    <PickBars active={lang} onPick={toggle(lang, setLang)}
                      items={[...named.map(([k, v]) => ({ key: k, label: k, value: v })), ...(langCounts.unknown ? [{ key: "unknown", label: "not listed", value: langCounts.unknown, gap: true }] : [])]} />
                  </div>
                </Card>
                <Card title="Maintenance" subtitle="By last push: active ≤90 days, slowing ≤1 year, stale beyond. Hatched: no push date.">
                  <div data-testid="oss-maintenance">
                    <PickBars active={maint} onPick={toggle(maint, setMaint)}
                      items={MAINT_KEYS.map((k) => ({ key: k, label: k, value: maintCounts[k] ?? 0, gap: k === "unknown" && !!maintCounts.unknown }))} />
                  </div>
                </Card>
              </div>

              <Card pad={false} title="Projects" actions={<span className="text-faint text-[12px]" data-testid="oss-count">{rows.length} of {d.repos.length}</span>}>
                <div className="flex flex-wrap gap-2 items-center px-4 py-2.5 border-b border-line">
                  <div className="relative">
                    <Search size={13} className="absolute left-2 top-2.5 text-faint" />
                    <Input aria-label="Filter projects" placeholder="Filter name, summary, theme…" value={text} onChange={(e) => setText(e.target.value)} className="pl-7 w-60" />
                  </div>
                  <Select label="Type" value={kind} onChange={setKind} options={[{ value: "", label: "All" }, { value: "repo", label: "Repos w/ metadata" }, { value: "other", label: "Discussions / studies" }]} />
                  <Select label="Language" value={lang} onChange={setLang} options={[{ value: "", label: "All" }, ...langs.map((l) => ({ value: l, label: l })), ...(langCounts.unknown ? [{ value: "unknown", label: "not listed" }] : [])]} />
                  <Select label="Licence" value={lic} onChange={setLic} options={[{ value: "", label: "All" }, ...LICENCE_CLASSES.map((c) => ({ value: c.key, label: c.label }))]} />
                  <Select label="Maintenance" value={maint} onChange={setMaint} options={[{ value: "", label: "All" }, ...MAINT_KEYS.map((l) => ({ value: l, label: l }))]} />
                  <Select label="Sort" value={sort} onChange={setSort} options={[{ value: "stars", label: "Stars" }, { value: "pushed", label: "Last push" }, { value: "name", label: "Name" }]} />
                </div>
                <TableWrap>
                  {rows.length === 0 ? <Empty title="No projects match" /> : (
                    <table className="data" data-testid="oss-table">
                      <thead><tr><th>Project</th><th className="text-right">Stars</th><th>Licence</th><th>Language</th><th>Maintenance</th><th>Last push</th><th>Engineering-value signals</th><th /></tr></thead>
                      <tbody>
                        {rows.map((r) => {
                          const m = r.attrs?.meta ?? {};
                          const mt = maintenance(m);
                          const hasGh = m.stars !== undefined;
                          const sig = signals(r);
                          return (
                            <tr key={r.id}>
                              <td className="min-w-[260px] max-w-[420px]">
                                <a href={safeHref(r.url)} target="_blank" rel="noopener noreferrer" className="font-medium link-ink hover:underline">{r.title}</a>
                                {r.summary && <div className="text-dim text-[12px] line-clamp-2">{r.summary}</div>}
                                <div className="flex flex-wrap gap-1 mt-1">
                                  {(r.attrs?.themes ?? []).slice(0, 4).map((th: string) => <Badge key={th}>{th.replace(/_/g, " ")}</Badge>)}
                                  {m.hn_url && <SourceLink url={m.hn_url} label={`HN · ${m.points ?? 0} pts`} />}
                                </div>
                              </td>
                              <td className="num text-right">{hasGh ? fmtNum(m.stars) : <span className="text-faint">unknown</span>}</td>
                              <td className="text-[12px]">{m.license ?? <span className="text-faint">unknown</span>}</td>
                              <td className="text-[12px]">{m.language ?? <span className="text-faint">unknown</span>}</td>
                              <td>
                                <span className="inline-flex items-center gap-1.5 text-[12px] whitespace-nowrap"><Dot color={mt.color} />{mt.label}</span>
                                {m.open_issues !== undefined && <div className="text-faint text-[11px] mt-0.5">{m.open_issues} open issues</div>}
                              </td>
                              <td className="num text-[12px] whitespace-nowrap">{m.pushed_at ? <span title={fmtDate(m.pushed_at)}>{fmtAgo(m.pushed_at)}</span> : <span className="text-faint">unknown</span>}</td>
                              <td className="min-w-[180px]">
                                <div className="flex flex-wrap gap-1">
                                  {sig.map((s) => <Badge key={s.label} title={s.title}>{s.label}</Badge>)}
                                  {sig.length === 0 && <span className="text-faint text-[12px]">insufficient data</span>}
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
                            <td className="text-[12px] max-w-[360px]"><a href={safeHref(s.url)} target="_blank" rel="noopener noreferrer" className="break-all link-ink hover:underline">{s.url.replace("https://github.com/", "")}</a></td>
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
