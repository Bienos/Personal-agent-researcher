import { TrendingUp } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { useApi } from "../lib/api";
import { fmtDate } from "../lib/format";
import { Card, Note, PageHeader, Q } from "../components/ui";
import { buildSpread, CapLegend, CapSpread } from "../components/CapStatus";
import { fmtDay, HeatGrid, shortName, Spark } from "../components/viz";
import { DOMAIN_LABEL } from "../lib/format";

type HRow = { product: string; product_id: string; counts: number[] };
type Trends = {
  heatmap: { weeks: string[]; partial_week: string | null; rows: HRow[] };
  domains: string[]; adoption: Record<string, Record<string, number>>; status_order: string[]; profiled: number;
};

const slug = (id: string) => id.replace(/^product:/, "");
const sum = (a: number[]) => a.reduce((x, y) => x + y, 0);
export default function Trends() {
  const q = useApi<Trends>("/api/trends", { refetchInterval: 120_000 });
  return (
    <div>
      <PageHeader icon={<TrendingUp size={18} />} title="Trends"
        subtitle="How product activity moves week to week, and how capabilities are spread across the market. Every figure is counted from the store." />
      <Q q={q} rows={8} isEmpty={(d) => !d.heatmap.weeks.length && !d.domains.length}
        empty={<Note>No dated events and no capability profiles yet. Run <span className="num">init</span> to ingest PAEval.</Note>}>
        {(d) => <Body d={d} />}
      </Q>
    </div>
  );
}

function Body({ d }: { d: Trends }) {
  const nav = useNavigate();
  const hm = d.heatmap, n = hm.weeks.length;
  const rows = [...hm.rows].sort((a, b) => sum(b.counts) - sum(a.counts)).slice(0, 14);
  const tiles = rows.slice(0, 6);
  const partial = hm.partial_week && hm.weeks.includes(hm.partial_week) ? hm.partial_week : null;

  const spread = buildSpread(d.domains, d.adoption);
  const none = spread.filter((s) => s.doc === 0);

  return (
    <div className="space-y-4">
      {n > 0 && (
        <Card title="Who shipped when" subtitle={`Dated events per product per week, the ${rows.length} most active over ${n} weeks. Click a name to open the product.`}>
          <HeatGrid weeks={hm.weeks} partialWeek={partial} unit="event"
            rows={rows.map((r) => ({ id: slug(r.product_id), label: r.product, counts: r.counts }))} onRow={(id) => nav(`/competitors/${id}`)}
            ariaLabel={`Heatmap of dated events: ${rows.length} products by ${n} weeks`} />
          <p className="mt-3 text-[11.5px] text-faint">
            {partial ? `The dashed column (week of ${fmtDay(partial)}) is still open, so its counts can still grow. ` : ""}
            Empty cells mean no dated event was found, not that nothing happened.
          </p>
        </Card>
      )}

      {tiles.length > 0 && (
        <Card title="Steady or in bursts?" subtitle="Each line has its own scale, so compare the shape, not the height. The number beside it is the real count.">
          <div className="grid sm:grid-cols-2 xl:grid-cols-3 gap-4">
            {tiles.map((r, i) => {
              const total = sum(r.counts), peak = Math.max(...r.counts), first = hm.weeks[r.counts.indexOf(peak)];
              const active = r.counts.filter((v) => v > 0).length, ties = r.counts.filter((v) => v === peak).length;
              return (
                <div key={r.product_id} className="rounded-lg border border-line p-3">
                  <div className="flex items-baseline justify-between gap-2">
                    <Link to={`/competitors/${slug(r.product_id)}`} className="text-[13px] font-medium truncate link-ink hover:underline" title={r.product}>{shortName(r.product)}</Link>
                    <span className="num text-[13px] font-semibold">{total}</span>
                  </div>
                  <Spark values={r.counts} delay={`${0.1 + i * 0.08}s`} ariaLabel={`${r.product}: ${r.counts.join(", ")} events per week`} />
                  <div className="text-[11.5px] text-faint leading-snug">
                    Active in <span className="num">{active}</span> of <span className="num">{n}</span> weeks.{" "}
                    Peak <span className="num">{peak}</span>{ties > 1 ? `, first in the week of ${fmtDay(first)}` : ` in the week of ${fmtDay(first)}`}.
                  </div>
                </div>
              );
            })}
          </div>
        </Card>
      )}

      {spread.length > 0 && (
        <Card title="How capabilities are spread" subtitle={`Status of each capability domain across ${d.profiled} profiled products, sorted by how many document it`}>
          <div className="mb-4"><CapLegend /></div>
          <CapSpread rows={spread} linkTo="/capabilities" />
          <p className="mt-4 text-[11.5px] text-faint leading-relaxed">
            “Not stated” means the profile holds no status for that domain; it does not mean the product lacks it.
            {none.length > 0 && ` No profiled product documents ${none.map((s) => (DOMAIN_LABEL[s.dom] ?? s.dom).toLowerCase()).join(", ")}.`}
          </p>
        </Card>
      )}
      <div className="text-[11.5px] text-faint">Dates are those the vendors or sources gave, not when we saw them.{hm.weeks.length ? ` Window: weeks of ${fmtDate(hm.weeks[0])} to ${fmtDate(hm.weeks[n - 1])}.` : ""}</div>
    </div>
  );
}
