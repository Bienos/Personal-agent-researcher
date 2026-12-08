import { Fragment, type ReactNode } from "react";
import { Table } from "./shared";

const human = (k: string) => k.replace(/_/g, " ");

/** Generic renderer for JSON document attributes (caveats, metrics, samples, tables, matrices). */
export function AttrValue({ v }: { v: any }): ReactNode {
  if (v === null || v === undefined || v === "") return <span className="text-faint">—</span>;
  if (typeof v !== "object") return <span>{String(v)}</span>;
  if (Array.isArray(v)) {
    if (!v.length) return <span className="text-faint">—</span>;
    if (v.every((x) => typeof x !== "object")) return <ul className="list-disc pl-4 space-y-0.5">{v.map((x, i) => <li key={i}>{String(x)}</li>)}</ul>;
    const cols = Array.from(new Set(v.flatMap((x) => (x && typeof x === "object" ? Object.keys(x) : []))));
    return (
      <Table head={cols.map(human)}>
        {v.map((r, i) => <tr key={i}>{cols.map((c) => <td key={c}><AttrValue v={r?.[c]} /></td>)}</tr>)}
      </Table>
    );
  }
  const entries = Object.entries(v);
  // matrix: dict of dicts with numeric values
  if (entries.length && entries.every(([, x]) => x && typeof x === "object" && !Array.isArray(x) && Object.values(x as object).every((n) => typeof n === "number"))) {
    const cols = Array.from(new Set(entries.flatMap(([, x]) => Object.keys(x as object))));
    return (
      <Table head={["", ...cols]}>
        {entries.map(([k, x]) => <tr key={k}><td className="font-medium whitespace-nowrap">{k}</td>{cols.map((c) => <td key={c} className="num">{(x as any)[c] ?? "—"}</td>)}</tr>)}
      </Table>
    );
  }
  return (
    <dl className="grid grid-cols-[minmax(7rem,max-content)_1fr] gap-x-3 gap-y-0.5">
      {entries.map(([k, x]) => <Fragment key={k}><dt className="text-faint capitalize">{human(k)}</dt><dd><AttrValue v={x} /></dd></Fragment>)}
    </dl>
  );
}

export function AttrBlock({ attrs, skip = [] }: { attrs: Record<string, any>; skip?: string[] }) {
  const entries = Object.entries(attrs ?? {}).filter(([k]) => !skip.includes(k));
  if (!entries.length) return null;
  return (
    <div className="space-y-2.5 text-[12.5px]">
      {entries.map(([k, v]) => (
        <div key={k}>
          <h4 className="text-[11px] uppercase tracking-wide text-faint mb-0.5">{human(k)}</h4>
          <AttrValue v={v} />
        </div>
      ))}
    </div>
  );
}

/** Render a study's `tables` attribute: [{title, columns, rows, note}] */
export function StudyTables({ tables }: { tables?: any[] }) {
  if (!tables?.length) return null;
  return (
    <div className="space-y-3">
      {tables.map((t, i) => (
        <div key={i}>
          {t.title && <div className="text-[12px] font-medium mb-1">{t.title}</div>}
          <Table head={t.columns ?? []}>
            {(t.rows ?? []).map((r: any[], j: number) => <tr key={j}>{r.map((c, k) => <td key={k}>{c === null ? "—" : String(c)}</td>)}</tr>)}
          </Table>
          {t.note && <div className="text-[11px] text-faint mt-1">{t.note}</div>}
        </div>
      ))}
    </div>
  );
}
