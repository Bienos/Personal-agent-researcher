import { Search } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useApi, qs } from "../lib/api";
import { NAV } from "./Layout";
import { Badge, Spinner } from "./ui";

const TYPE_LABEL: Record<string, string> = { product: "Product", fact: "Capability record", feedback: "User report", document: "Document", event: "Product event", doddy: "DODDY", finding: "Finding" };

export function hrefFor(r: { doc_type: string; doc_id: string }) {
  switch (r.doc_type) {
    case "product": return `/competitors/${r.doc_id.split(":")[1]}`;
    case "fact": return `/competitors/${r.doc_id.split(":")[2]?.split("__")[0] ?? ""}`;
    case "feedback": return `/consumers?focus=${encodeURIComponent(r.doc_id)}`;
    case "document": return `/library?doc=${encodeURIComponent(r.doc_id)}`;
    case "event": return `/evolution`;
    case "doddy": return `/doddy`;
    case "finding": return `/research-ops`;
    default: return "/";
  }
}

export function CommandPalette({ onClose }: { onClose: () => void }) {
  const [q, setQ] = useState("");
  const [deb, setDeb] = useState("");
  const [mode, setMode] = useState<"hybrid" | "lexical" | "semantic">("hybrid");
  const [sel, setSel] = useState(0);
  const nav = useNavigate();
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => { ref.current?.focus(); }, []);
  useEffect(() => { const t = setTimeout(() => setDeb(q), 220); return () => clearTimeout(t); }, [q]);
  const res = useApi<any>(deb.length >= 2 ? `/api/search?${qs({ q: deb, mode, limit: 30 })}` : null);
  const pages = useMemo(() => NAV.flatMap((g) => g.items).filter((i) => q && i.label.toLowerCase().includes(q.toLowerCase())), [q]);
  const items = [
    ...pages.map((p) => ({ key: p.to, label: p.label, sub: "Workspace", href: p.to, badge: "Go to" })),
    ...((res.data?.results ?? []) as any[]).map((r) => ({ key: r.doc_type + r.doc_id, label: r.title, sub: r.snippet, href: hrefFor(r),
      badge: TYPE_LABEL[r.doc_type] ?? r.doc_type, matched: r.matched })),
  ];
  const go = (href: string) => { onClose(); nav(href); };
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center pt-[10vh] px-3" role="dialog" aria-modal="true" aria-label="Search">
      <div className="absolute inset-0 bg-black/50" onClick={onClose} />
      <div className="relative w-full max-w-2xl bg-panel border border-line rounded-xl shadow-2xl overflow-hidden">
        <div className="flex items-center gap-2 px-3 border-b border-line">
          <Search size={16} className="text-faint" />
          <input ref={ref} value={q} onChange={(e) => { setQ(e.target.value); setSel(0); }} placeholder="Search everything (semantic + keyword)…"
            aria-label="Search query"
            onKeyDown={(e) => {
              if (e.key === "Escape") onClose();
              if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(items.length - 1, s + 1)); }
              if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(0, s - 1)); }
              if (e.key === "Enter" && items[sel]) go(items[sel].href);
            }}
            className="flex-1 bg-transparent py-3 outline-none text-[14px]" />
          {res.isFetching && <Spinner />}
          <select value={mode} onChange={(e) => setMode(e.target.value as any)} aria-label="Search mode" className="bg-panel2 border border-line rounded-md text-[12px] px-1.5 py-1">
            <option value="hybrid">Hybrid</option><option value="semantic">Semantic</option><option value="lexical">Keyword</option>
          </select>
        </div>
        <ul className="max-h-[60vh] overflow-y-auto scroll-thin" role="listbox">
          {items.map((it, i) => (
            <li key={it.key} role="option" aria-selected={i === sel}>
              <button onMouseEnter={() => setSel(i)} onClick={() => go(it.href)}
                className={`w-full text-left px-3 py-2 flex items-start gap-2 ${i === sel ? "bg-panel2" : ""}`}>
                <Badge className="mt-0.5">{it.badge}</Badge>
                <div className="min-w-0 flex-1">
                  <div className="truncate">{it.label}</div>
                  {it.sub && <div className="text-[12px] text-faint line-clamp-2">{it.sub}</div>}
                </div>
                {(it as any).matched && <span className="text-[10.5px] text-faint">{(it as any).matched.join("+")}</span>}
              </button>
            </li>
          ))}
          {deb.length >= 2 && !res.isFetching && items.length === 0 && <li className="px-3 py-6 text-center text-dim">No results. Try the semantic mode or ask a question (⌘J).</li>}
          {deb.length < 2 && <li className="px-3 py-6 text-center text-faint text-[12.5px]">Type at least two characters. ↑↓ to move, Enter to open, Esc to close.</li>}
        </ul>
      </div>
    </div>
  );
}
