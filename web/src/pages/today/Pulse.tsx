import { Link } from "react-router-dom";
import { useState } from "react";
import { useApi } from "../../lib/api";
import { CATEGORY_META, DOMAIN_LABEL, fmtDate } from "../../lib/format";
import { CATEGORY_KEY, Card, Note, Q, byFirmness, categoryFill } from "../../components/ui";
import { AreaTrend, Dot, fmtDay, Hero, RankBars, Segmented, SegBar, shortName } from "../../components/viz";

type Peak = { week: string; total: number; top_product: string; top_count: number; top_before: number } | null;
type Mover = { product_id: string; product: string; events_30d: number; events_90d: number; prior_60d: number };
type Pulse = {
  events_7d: number; active_30d: number; weeks: string[]; totals: number[]; partial_week: string | null; peak: Peak;
  movers: Record<"30d" | "90d", Mover[]>; evidence: { category: string; count: number }[]; claims_total: number;
  themes: { theme: string; label: string; total: number; negative: number; mixed: number; positive: number }[];
  convergence: { domain: string; share: number; supported: number; profiled: number; signal: string }[]; paeval_as_of: string | null;
};

const slug = (id: string) => id.replace(/^product:/, "");
const pct = (n: number, d: number) => (d ? Math.round((100 * n) / d) : 0);

/** The first screen: what moved, who moved it, how sure we are. Every figure comes from /api/pulse. */
export function PulseSection() {
  const q = useApi<Pulse>("/api/pulse", { refetchInterval: 60_000 });
  return <Q q={q} rows={6} isEmpty={(d) => !d.weeks.length && !d.evidence.length}
    empty={<Note>Nothing to chart yet: the store has no dated events or claims. Run <span className="num">init</span> to ingest PAEval.</Note>}>
    {(d) => <Body d={d} />}
  </Q>;
}

function Body({ d }: { d: Pulse }) {
  const [win, setWin] = useState<"30d" | "90d">("30d");
  const last = d.weeks.length - 1;
  const partial = !!d.partial_week && d.weeks[last] === d.partial_week;
  const pk = d.peak;
  const note = pk ? `${pk.total} events${pk.top_count / pk.total >= 0.5 ? `, ${pk.top_count} from ${shortName(pk.top_product)}` : ""}` : undefined;
  // the caveat is only written when one product accounts for most of the peak week (derived, never fixed text)
  const dominant = pk && pk.top_count / pk.total >= 0.5;
  const movers = d.movers[win];
  const maxShare = Math.max(0, ...d.convergence.map((c) => c.share));
  const scaleMax = Math.max(0.1, Math.ceil(maxShare * 10) / 10);
  const commod = d.convergence.filter((c) => c.signal === "commoditising").length;
  const themeMax = Math.max(1, ...d.themes.map((t) => t.total));

  return (
    <div className="space-y-4 mb-5" data-testid="pulse">
      <Card>
        <div className="grid lg:grid-cols-[minmax(0,1fr)_minmax(0,1.9fr)] gap-6">
          <div className="flex flex-col justify-between gap-5">
            <div>
              <div className="text-[12px] uppercase tracking-wider text-faint mb-2">The last 7 days</div>
              <Hero value={d.events_7d}>events across the tracked products</Hero>
              <p className="mt-4 text-[14px] text-dim leading-relaxed">
                <span className="text-ink font-medium num">{d.active_30d}</span> products shipped or announced something in the last 30 days.
              </p>
            </div>
            {dominant && pk && (
              <p className="text-[12.5px] text-faint leading-relaxed border-t border-line pt-3">
                The week of {fmtDay(pk.week)} is the highest in this window ({pk.total} events), but {pk.top_count} of them came from {shortName(pk.top_product)}
                {pk.top_before === 0 ? ", which had none earlier in the window" : ""}. Read it as one product's activity, not market-wide movement.
              </p>
            )}
          </div>
          <div>
            <div className="flex items-baseline justify-between gap-3 mb-1">
              <h2 className="text-[13px] font-semibold">Events per week</h2>
              <span className="text-[11.5px] text-faint">{d.weeks.length} weeks{partial ? " · the last week is still open" : ""}</span>
            </div>
            <AreaTrend weeks={d.weeks} values={d.totals} partialLast={partial} note={note}
              ariaLabel={`Dated events per week, ${d.weeks.length} weeks${pk ? `; highest week of ${fmtDay(pk.week)} with ${pk.total}` : ""}`} />
          </div>
        </div>
      </Card>

      <div className="grid xl:grid-cols-2 gap-4">
        <Card title="Who is shipping" subtitle="Dated events per product, the 7 busiest in the window"
          actions={<Segmented label="Window" value={win} onChange={setWin} options={[{ id: "30d", label: "30 days" }, { id: "90d", label: "90 days" }]} />}>
          {movers.length ? (
            <RankBars items={movers.map((m) => ({
              key: m.product_id,
              label: <Link to={`/competitors/${slug(m.product_id)}`} className="link-ink hover:underline">{shortName(m.product)}</Link>,
              title: m.product,
              sub: win === "30d" ? `${m.prior_60d} in the prior 60 days` : `${m.events_30d} in the last 30 days`,
              value: win === "30d" ? m.events_30d : m.events_90d,
            }))} />
          ) : <div className="text-[13px] text-faint">No product has dated events in this window.</div>}
        </Card>

        <Card title="How sure we are" subtitle={`${d.claims_total.toLocaleString()} claims by evidence category`}>
          {d.evidence.length ? (
            <>
              <SegBar height={10} label={`Claims by evidence category: ${d.evidence.map((e) => `${CATEGORY_META[e.category]?.label ?? e.category} ${e.count}`).join(", ")}`}
                segs={byFirmness(d.evidence, (e: any) => e.category).map((e) => ({ key: e.category, value: e.count, color: categoryFill(e.category), title: `${CATEGORY_META[e.category]?.label ?? e.category}: ${e.count}` }))} />
              <ul className="mt-4 space-y-2">
                {byFirmness(d.evidence, (e: any) => e.category).map((e) => (
                  <li key={e.category} className="flex items-center gap-2.5 text-[13px]">
                    <Dot color={categoryFill(e.category)} />
                    <span className="flex-1 truncate">{CATEGORY_META[e.category]?.label ?? e.category.replace(/_/g, " ")}</span>
                    <span className="num text-faint w-10 text-right">{pct(e.count, d.claims_total)}%</span>
                    <span className="num w-12 text-right font-semibold">{e.count.toLocaleString()}</span>
                  </li>
                ))}
              </ul>
              <p className="mt-3 text-[11.5px] text-faint">A claim keeps the category of whoever made it; categories are never merged into one score. Fill shows how firm a category is: {CATEGORY_KEY}.</p>
            </>
          ) : <div className="text-[13px] text-faint">No claims recorded yet.</div>}
        </Card>
      </div>

      <div className="grid xl:grid-cols-2 gap-4">
        <Card title="What users complain about" subtitle="Selected public reports; counts of reports, not prevalence">
          {d.themes.length ? (
            <>
              <ul className="space-y-3.5">
                {d.themes.map((t) => (
                  <li key={t.theme}>
                    <div className="flex justify-between text-[13px] mb-1"><span className="capitalize">{t.label}</span><span className="num font-semibold">{t.total}</span></div>
                    <div style={{ width: `${(100 * t.total) / themeMax}%` }}>
                      <SegBar height={8} label={`${t.label}: ${t.negative} negative, ${t.mixed} mixed, ${t.positive} positive`}
                        segs={[{ key: "n", value: t.negative, color: "var(--viz-neg)", title: `${t.negative} negative` },
                          { key: "m", value: t.mixed, color: "var(--viz-gray)", title: `${t.mixed} mixed` },
                          { key: "p", value: t.positive, color: "var(--viz)", title: `${t.positive} positive` }]} />
                    </div>
                  </li>
                ))}
              </ul>
              <div className="mt-4 flex gap-4 text-[11.5px] text-dim">
                <span className="flex items-center gap-1.5"><Dot color="var(--viz-neg)" />Negative</span>
                <span className="flex items-center gap-1.5"><Dot color="var(--viz-gray)" />Mixed</span>
                <span className="flex items-center gap-1.5"><Dot color="var(--viz)" />Positive</span>
              </div>
            </>
          ) : <div className="text-[13px] text-faint">No user reports recorded yet.</div>}
        </Card>

        <Card title="Where the market is converging" subtitle="Share of profiled products with documented or verified support">
          {d.convergence.length ? (
            <>
              <ul className="space-y-3">
                {[...d.convergence].sort((a, b) => b.share - a.share).map((c, i) => (
                  <li key={c.domain} className="grid gap-x-3 gap-y-1.5 items-center grid-cols-[minmax(0,1fr)_auto] sm:grid-cols-[minmax(0,11rem)_minmax(0,1fr)_2.5rem]">
                    <span className="truncate text-[13px]" title={DOMAIN_LABEL[c.domain] ?? c.domain}>{DOMAIN_LABEL[c.domain] ?? c.domain}</span>
                    <span className="num text-right text-[13px] font-semibold sm:order-3">{Math.round(c.share * 100)}%</span>
                    <div className="col-span-2 sm:col-span-1 sm:order-2 border-l border-line h-3" title={`${c.supported} of ${c.profiled} profiled products`}>
                      <div className="h-3 viz-growx" style={{ width: `${(100 * c.share) / scaleMax}%`, background: "var(--viz)", borderRadius: "0 4px 4px 0", ["--d" as any]: `${0.1 + i * 0.05}s` }} />
                    </div>
                  </li>
                ))}
              </ul>
              <p className="mt-3 text-[11.5px] text-faint">
                Scale runs to {Math.round(scaleMax * 100)}%, the highest share found.
                {maxShare < 0.5 ? " No domain is documented by most profiled products yet." : commod > 0 ? ` ${commod} domain${commod === 1 ? " is" : "s are"} documented by at least 60% of profiled products.` : ""}
              </p>
            </>
          ) : <div className="text-[13px] text-faint">No profiled products yet.</div>}
        </Card>
      </div>
      {d.paeval_as_of && <div className="text-[11.5px] text-faint">PAEval snapshot {fmtDate(d.paeval_as_of)}. Dates are those the vendors or sources gave, not when we saw them.</div>}
    </div>
  );
}
