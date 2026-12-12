import clsx from "clsx";
import type { CSSProperties } from "react";
import { Link } from "react-router-dom";
import { DOMAIN_LABEL, STATUS_META } from "../lib/format";
import { Dot, HATCH, SegBar } from "./viz";

/** What a capability profile can say, grouped for reading. The app never merges these into a score; each bucket keeps
 *  the exact statuses it holds, and the exact status is always in the tooltip. */
export type BucketId = "doc" | "part" | "no" | "none";
export const CAP_BUCKETS: { id: BucketId; label: string; statuses: string[]; color: string; hint: string }[] = [
  { id: "doc", label: "Documented or verified", statuses: ["verified", "documented"], color: "var(--viz)", hint: "the vendor documents it, or we saw it work" },
  { id: "part", label: "Partial, limited or planned", statuses: ["partial", "limited", "planned"], color: "var(--viz-soft)", hint: "exists with caveats, or announced" },
  { id: "no", label: "Stated as unsupported", statuses: ["unsupported"], color: "var(--viz-gray)", hint: "the vendor says it does not" },
  { id: "none", label: "Not stated", statuses: ["unknown", "undisclosed", "stale"], color: HATCH, hint: "the profile holds no status, or only an old one" },
];

const BUCKET_OF: Record<string, BucketId> = Object.fromEntries(CAP_BUCKETS.flatMap((b) => b.statuses.map((s) => [s, b.id])));
/** null = the store has no record for that product and domain at all (different from "Not stated"). */
export const bucketOf = (s?: string | null): BucketId | null => (s ? BUCKET_OF[s] ?? "none" : null);

/** One word per status for a narrow matrix cell. Written out so "Not supported" and "Not disclosed" are not both "Not". */
export const STATUS_SHORT: Record<string, string> = {
  verified: "Observed", documented: "Documented", partial: "Partial", limited: "Limited", planned: "Planned",
  stale: "Historical", unsupported: "Unsupported", undisclosed: "Undisclosed", unknown: "Unknown",
};

export function CapLegend({ noRecord }: { noRecord?: boolean }) {
  return (
    <div className="flex flex-wrap gap-x-5 gap-y-1 text-[11.5px] text-dim">
      {CAP_BUCKETS.map((b) => <span key={b.id} className="flex items-center gap-1.5" title={b.hint}><Dot color={b.color} />{b.label}</span>)}
      {noRecord && <span className="flex items-center gap-1.5" title="the store holds nothing for this product and domain"><span className="inline-block w-2.5 h-2.5 rounded-full border border-dashed border-faint" />No record</span>}
    </div>
  );
}

/** Fill for a status in a cell or pip. A gap is hatched and a missing record is an empty dashed outline, never a flat fill. */
export function bucketStyle(b: BucketId | null, soft = true): CSSProperties {
  if (b === null) return { border: "1px dashed var(--line)", color: "var(--faint)" };
  if (b === "none") return { background: HATCH, border: "1px solid var(--line)", color: "var(--dim)" };
  const c = CAP_BUCKETS.find((x) => x.id === b)!.color;
  if (!soft) return { background: c, border: `1px solid ${c}` };
  return { background: `color-mix(in srgb, ${c} ${b === "doc" ? 34 : 20}%, transparent)`, border: `1px solid color-mix(in srgb, ${c} ${b === "doc" ? 80 : 55}%, transparent)`, color: "var(--ink)" };
}

/** A small square for one domain of one product (used where 11 of them sit in a table cell). */
export function CapPip({ status, title }: { status?: string | null; title: string }) {
  return <span title={title} className="inline-block w-[11px] h-[11px] rounded-[3px] shrink-0" style={bucketStyle(bucketOf(status), false)} />;
}

export type SpreadRow = { dom: string; by: (typeof CAP_BUCKETS[number] & { n: number; exact: string })[]; total: number; doc: number };

/** Per domain: how many profiled products sit in each bucket, most-documented domain first. Counts come straight from the API. */
export function buildSpread(domains: string[], adoption: Record<string, Record<string, number>>): SpreadRow[] {
  const sum = (a: number[]) => a.reduce((x, y) => x + y, 0);
  return domains.map((dom) => {
    const a = adoption[dom] ?? {};
    const by = CAP_BUCKETS.map((b) => ({ ...b, n: sum(b.statuses.map((s) => a[s] ?? 0)),
      exact: b.statuses.filter((s) => a[s]).map((s) => `${STATUS_META[s]?.label ?? s} ${a[s]}`).join(", ") }));
    return { dom, by, total: sum(by.map((b) => b.n)), doc: by[0].n };
  }).sort((a, b) => b.doc - a.doc);
}

/** One row per domain (or per product) with a four-part bar. `onPick` makes the label a filter button; `linkTo` / `hrefOf` make it a link.
 *  `labelOf` names the row when the key is not a capability domain. */
export function CapSpread({ rows, onPick, active, linkTo, labelOf, hrefOf, pickHint = "sort the matrix by this domain" }: {
  rows: SpreadRow[]; onPick?: (dom: string) => void; active?: string; linkTo?: string; labelOf?: (key: string) => string; hrefOf?: (key: string) => string | undefined;
  /** what a click does, shown as the button's tooltip */
  pickHint?: string;
}) {
  return (
    <ul className="space-y-3.5">
      {rows.map((s, i) => {
        const name = labelOf ? labelOf(s.dom) : DOMAIN_LABEL[s.dom] ?? s.dom;
        const href = hrefOf ? hrefOf(s.dom) : linkTo ?? "/capabilities";
        return (
          <li key={s.dom} className={clsx("grid gap-x-3 gap-y-1.5 items-center grid-cols-[minmax(0,1fr)_auto] sm:grid-cols-[minmax(0,12rem)_minmax(0,1fr)_3rem]", active === s.dom && "rounded-md bg-accent-soft -mx-1.5 px-1.5 py-1")}>
            {onPick
              ? <button type="button" onClick={() => onPick(s.dom)} aria-pressed={active === s.dom} className="truncate text-left text-[13px] hover:underline" title={`${name}: ${pickHint}`}>{name}</button>
              : href ? <Link to={href} className="truncate text-[13px] link-ink hover:underline" title={name}>{name}</Link>
                : <span className="truncate text-[13px]" title={name}>{name}</span>}
            <span className="num text-right text-[13px] font-semibold sm:order-3" title="products that document or verify it">{s.doc}</span>
            <div className="col-span-2 sm:col-span-1 sm:order-2">
              <SegBar height={10} delay={`${0.05 + i * 0.04}s`} label={`${name}: ${s.by.map((b) => `${b.n} ${b.label.toLowerCase()}`).join(", ")}`}
                segs={s.by.map((b) => ({ key: b.id, value: b.n, color: b.color, title: `${b.label}: ${b.n}${b.exact ? ` (${b.exact})` : ""}` }))} />
            </div>
          </li>
        );
      })}
    </ul>
  );
}
