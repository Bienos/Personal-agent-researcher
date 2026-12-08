import { X } from "lucide-react";
import { createContext, useContext, useState, type ReactNode } from "react";
import { useApi } from "../lib/api";
import { DOMAIN_LABEL, fmtDate } from "../lib/format";
import { Badge, CategoryPill, Q, SourceLink, StatusPill } from "./ui";

type Target = { kind: "capability"; product: string; domain: string; title?: string } | { kind: "custom"; title: string; body: ReactNode };
const Ctx = createContext<(t: Target | null) => void>(() => {});
export const useEvidence = () => useContext(Ctx);

/** Global evidence drawer: any insight can open the underlying records and sources. */
export function EvidenceProvider({ children }: { children: ReactNode }) {
  const [t, setT] = useState<Target | null>(null);
  return (
    <Ctx.Provider value={setT}>
      {children}
      {t && (
        <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true" aria-label="Evidence">
          <div className="absolute inset-0 bg-black/40" onClick={() => setT(null)} />
          <aside className="relative w-full max-w-xl h-full bg-panel border-l border-line overflow-y-auto scroll-thin p-5">
            <div className="flex items-center justify-between mb-4">
              <h2 className="font-semibold">{t.kind === "capability" ? `${t.title ?? t.product} · ${DOMAIN_LABEL[t.domain] ?? t.domain}` : t.title}</h2>
              <button aria-label="Close evidence" onClick={() => setT(null)} className="p-1 rounded hover:bg-panel2"><X size={16} /></button>
            </div>
            {t.kind === "capability" ? <CapabilityEvidence product={t.product} domain={t.domain} /> : t.body}
          </aside>
        </div>
      )}
    </Ctx.Provider>
  );
}

function CapabilityEvidence({ product, domain }: { product: string; domain: string }) {
  const q = useApi<any>(`/api/capabilities/${product}/${domain}`);
  return (
    <Q q={q} isEmpty={(d) => !d.observations.length} empty={<div className="text-dim">No capability records for this domain. Unknown is not unsupported.</div>}>
      {(d) => (
        <div className="space-y-3">
          {d.observations.map((o: any) => (
            <div key={o.id} className={`border border-line rounded-lg p-3 ${o.valid_to ? "opacity-60" : ""}`}>
              <div className="flex flex-wrap items-center gap-1.5 mb-1.5">
                <StatusPill status={o.status} />
                <CategoryPill category={o.category} />
                <Badge>{o.attribute.replace("capability:", "").replace("domain:", "domain summary: ")}</Badge>
                {o.valid_to && <Badge color="#94a3b8">superseded {fmtDate(o.valid_to)}</Badge>}
              </div>
              <div className="text-[13px] whitespace-pre-wrap">{typeof o.value === "string" && o.value.startsWith("{") ? summarizeJson(o.value) : o.value}</div>
              <div className="text-[11.5px] text-faint mt-1.5">as of {fmtDate(o.as_of)} · confidence {(o.confidence * 100).toFixed(0)}% · first observed {fmtDate(o.valid_from)}</div>
              {o.sources?.length > 0 && (
                <ul className="mt-2 space-y-1">
                  {o.sources.map((s: any) => (
                    <li key={s.url} className="text-[12px] flex flex-wrap gap-1.5 items-center">
                      <SourceLink url={s.url} label={s.title || undefined} />
                      {s.kind && <Badge>{s.kind}</Badge>}
                      <span className="text-faint">quality {(s.quality * 100).toFixed(0)}% · {s.quality_reason}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ))}
        </div>
      )}
    </Q>
  );
}

function summarizeJson(v: string) {
  try {
    const j = JSON.parse(v);
    if (j.counts) return `Strongest status: ${j.status}. Breakdown: ${Object.entries(j.counts).map(([k, n]) => `${k} ${n}`).join(", ")}`;
    return JSON.stringify(j, null, 1);
  } catch {
    return v;
  }
}
