import { Send, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { fmtDate } from "../lib/format";
import { Badge, CategoryPill, Spinner } from "./ui";
import { safeHref } from "../lib/format";

const EXAMPLES = [
  "What happened across the market today?",
  "Which personal agents are developing the fastest?",
  "What are Instinct users complaining about?",
  "Which architectural approaches improve memory reliability?",
  "Where are the largest market gaps?",
  "Which GitHub repositories could accelerate DODDY development?",
  "What important questions have not been investigated?",
  "What should we build over the next 30 days?",
  "What evidence contradicts our current strategy?",
];

type Msg = { role: "user" | "assistant"; text: string; data?: any; error?: boolean };

export function ChatPanel({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const ask = async (question: string) => {
    if (!question.trim()) return;
    setMsgs((m) => [...m, { role: "user", text: question }]);
    setQ("");
    setBusy(true);
    try {
      const r = await api<any>("/api/chat", { method: "POST", body: JSON.stringify({ question }) });
      setMsgs((m) => [...m, { role: "assistant", text: r.answer, data: r }]);
    } catch (e: any) {
      setMsgs((m) => [...m, { role: "assistant", text: e.message, error: true }]);
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <aside className="fixed z-40 right-0 top-0 bottom-0 w-full max-w-lg bg-panel border-l border-line flex flex-col shadow-2xl" aria-label="Ask the intelligence base">
      <header className="flex items-center justify-between px-4 py-3 border-b border-line">
        <div>
          <div className="font-semibold">Ask the intelligence base</div>
          <div className="text-[11.5px] text-faint">Answers cite records with dates and evidence category.</div>
        </div>
        <button onClick={onClose} aria-label="Close" className="p-1 rounded hover:bg-panel2"><X size={16} /></button>
      </header>
      <div className="flex-1 overflow-y-auto scroll-thin p-4 space-y-4" aria-live="polite">
        {msgs.length === 0 && (
          <div className="space-y-1.5">
            <div className="text-[12px] text-faint mb-2">Try:</div>
            {EXAMPLES.map((e) => (
              <button key={e} onClick={() => ask(e)} className="block w-full text-left text-[13px] px-3 py-2 rounded-lg border border-line hover:bg-panel2">{e}</button>
            ))}
          </div>
        )}
        {msgs.map((m, i) => (
          <div key={i} className={m.role === "user" ? "flex justify-end" : ""}>
            <div className={m.role === "user" ? "bg-accent text-white rounded-xl px-3 py-2 max-w-[85%]" : "w-full"}>
              {m.role === "assistant" ? (
                <div>
                  <div className={`whitespace-pre-wrap text-[13px] leading-relaxed ${m.error ? "text-red-500" : ""}`}>{m.text}</div>
                  {m.data && (
                    <>
                      <div className="flex gap-1.5 mt-2">
                        <Badge>{m.data.mode}</Badge><Badge>intent: {m.data.intent}</Badge><Badge>{m.data.confidence}</Badge>
                      </div>
                      {m.data.searched_as && (
                        <div className="mt-1.5 text-[11.5px] text-faint">
                          The evidence below was searched with this English question: <span className="text-dim">“{m.data.searched_as}”</span>
                        </div>
                      )}
                      {m.data.citations?.length > 0 && (
                        <ol className="mt-3 space-y-1.5 border-t border-line pt-2">
                          {m.data.citations.map((c: any) => (
                            <li key={c.n} className="text-[12px] flex gap-2 items-start">
                              <span className="num text-faint w-5 shrink-0">[{c.n}]</span>
                              <div className="min-w-0">
                                {c.url ? <a href={safeHref(c.url)} target="_blank" rel="noopener noreferrer" className="hover:underline">{c.title}</a> : <span>{c.title}</span>}
                                <div className="flex gap-1.5 items-center mt-0.5 text-faint">
                                  {c.category && <CategoryPill category={c.category} />}<span>{fmtDate(c.date)}</span>
                                </div>
                              </div>
                            </li>
                          ))}
                        </ol>
                      )}
                    </>
                  )}
                </div>
              ) : m.text}
            </div>
          </div>
        ))}
        {busy && <div className="flex items-center gap-2 text-dim text-[13px]"><Spinner /> Retrieving evidence…</div>}
      </div>
      <form className="p-3 border-t border-line flex gap-2" onSubmit={(e) => { e.preventDefault(); ask(q); }}>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask about competitors, users, research…" aria-label="Question"
          className="flex-1 bg-panel2 border border-line rounded-lg px-3 py-2 outline-none focus:border-accent" />
        <button type="submit" disabled={busy || !q.trim()} className="px-3 rounded-lg bg-accent text-white disabled:opacity-50" aria-label="Send"><Send size={15} /></button>
      </form>
    </aside>
  );
}
