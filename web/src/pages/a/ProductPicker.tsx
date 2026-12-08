import { X } from "lucide-react";
import { useMemo, useState } from "react";
import { useApi } from "../../lib/api";

export type ProductLite = { id: string; slug: string; name: string; region?: string; group?: string };

export function useProducts() {
  const q = useApi<ProductLite[]>("/api/products");
  const bySlug = useMemo(() => Object.fromEntries((q.data ?? []).map((p) => [p.slug, p])), [q.data]);
  return { ...q, bySlug };
}

/** Multi-select of products by slug with type-ahead. */
export function ProductMultiPicker({ value, onChange, label = "Products" }: { value: string[]; onChange: (v: string[]) => void; label?: string }) {
  const { data, bySlug } = useProducts();
  const [text, setText] = useState("");
  const opts = (data ?? []).filter((p) => !value.includes(p.slug) && (!text || p.name.toLowerCase().includes(text.toLowerCase()))).slice(0, 40);
  const listId = "pp-" + label.replace(/\W/g, "");
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="text-[12.5px] text-dim">{label}</span>
      {value.map((s) => (
        <span key={s} className="inline-flex items-center gap-1 bg-accent-soft text-accent rounded-md px-1.5 py-0.5 text-[12px]">
          {bySlug[s]?.name ?? s}
          <button type="button" aria-label={`Remove ${bySlug[s]?.name ?? s}`} onClick={() => onChange(value.filter((x) => x !== s))}><X size={11} /></button>
        </span>
      ))}
      <input list={listId} aria-label={`Add ${label.toLowerCase()}`} value={text} placeholder={value.length ? "add…" : "all products — type to add"}
        onChange={(e) => {
          const v = e.target.value;
          const hit = (data ?? []).find((p) => p.name === v || p.slug === v);
          if (hit) { onChange([...value, hit.slug]); setText(""); } else setText(v);
        }}
        className="bg-panel border border-line rounded-lg px-2 py-1 text-[12.5px] w-48 outline-none focus:border-accent" />
      <datalist id={listId}>{opts.map((p) => <option key={p.slug} value={p.name} />)}</datalist>
      {value.length > 0 && <button type="button" className="text-[11.5px] text-faint hover:text-ink" onClick={() => onChange([])}>clear</button>}
    </div>
  );
}

/** Single product select (slug). */
export function ProductSelect({ value, onChange, id }: { value: string; onChange: (v: string) => void; id?: string }) {
  const { data } = useProducts();
  return (
    <select id={id} value={value} onChange={(e) => onChange(e.target.value)}
      className="bg-panel border border-line rounded-lg px-2 py-1.5 text-[13px] text-ink outline-none focus:border-accent">
      <option value="">Select product…</option>
      <option value="doddy">DODDY (own product)</option>
      {(data ?? []).map((p) => <option key={p.slug} value={p.slug}>{p.name}</option>)}
    </select>
  );
}
