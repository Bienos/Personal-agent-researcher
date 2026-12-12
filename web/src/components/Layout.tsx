import clsx from "clsx";
import {
  Activity, BarChart3, Bookmark, Boxes, Brain, Compass, Cpu, FlaskConical, GitBranch, Grid3X3, Lightbulb, Library,
  LayoutDashboard, Menu, MessageSquare, Moon, Network, Radar, Search, Sun, Users, Wrench, X, Bug,
  GitPullRequest, TestTube, Bot, TrendingUp,
} from "lucide-react";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import { AUTH_EVENT, setToken, token, useApi } from "../lib/api";
import { useQueryClient } from "@tanstack/react-query";
import { ChatPanel } from "./ChatPanel";
import { CommandPalette } from "./CommandPalette";

export const NAV: { group: string; items: { to: string; label: string; icon: any }[] }[] = [
  { group: "Overview", items: [
    { to: "/", label: "Command Centre", icon: LayoutDashboard },
    { to: "/market", label: "Market Observatory", icon: Compass },
    { to: "/trends", label: "Trends", icon: TrendingUp },
  ]},
  { group: "Competitors", items: [
    { to: "/competitors", label: "Competitor Explorer", icon: Users },
    { to: "/agent-builders", label: "Agent Builders", icon: Bot },
    { to: "/capabilities", label: "Capability Matrix", icon: Grid3X3 },
    { to: "/evolution", label: "Product Evolution", icon: Activity },
  ]},
  { group: "Users & technology", items: [
    { to: "/consumers", label: "Consumer Intelligence", icon: MessageSquare },
    { to: "/architecture", label: "Architecture Intelligence", icon: Cpu },
    { to: "/memory-lab", label: "Memory & Proactivity Lab", icon: Brain },
    { to: "/failures", label: "Agent Failure Atlas", icon: Bug },
  ]},
  { group: "Evidence", items: [
    { to: "/library", label: "Research Library", icon: Library },
    { to: "/open-source", label: "Open-Source Radar", icon: GitBranch },
    { to: "/benchmarks", label: "Benchmark Laboratory", icon: FlaskConical },
    { to: "/graph", label: "Knowledge Graph", icon: Network },
  ]},
  { group: "Strategy", items: [
    { to: "/opportunities", label: "Opportunity Radar", icon: Radar },
    { to: "/doddy", label: "DODDY Engineering", icon: Wrench },
    { to: "/strategy", label: "Strategy Studio", icon: Lightbulb },
    { to: "/economics", label: "Unit Economics", icon: BarChart3 },
  ]},
  { group: "DODDY", items: [
    { to: "/eval-lab", label: "Evaluation Lab", icon: TestTube },
    { to: "/engineering", label: "Engineering Proposals", icon: GitPullRequest },
  ]},
  { group: "System", items: [
    { to: "/research-ops", label: "Research Operations", icon: Boxes },
    { to: "/bookmarks", label: "Bookmarks & Views", icon: Bookmark },
  ]},
];

function ThemeToggle() {
  const [t, setT] = useState(document.documentElement.dataset.theme || "dark");
  const flip = () => {
    const n = t === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = n;
    try { localStorage.setItem("dos-theme", n); } catch { /* ignore */ }
    setT(n);
  };
  return (
    <button onClick={flip} aria-label={`Switch to ${t === "dark" ? "light" : "dark"} theme`} className="p-2 rounded-lg hover:bg-panel2 text-dim">
      {t === "dark" ? <Sun size={16} /> : <Moon size={16} />}
    </button>
  );
}

// How the model's state reads in the sidebar. The words carry the meaning; the dot only repeats it.
const MODEL_STATE: Record<string, { label: string; dot: string }> = {
  ok: { label: "working", dot: "var(--viz)" },
  untested: { label: "key set, not tried yet", dot: "var(--viz-soft)" },
  failing: { label: "last call failed", dot: "var(--viz-neg)" },
  budget_reached: { label: "daily budget used up", dot: "var(--viz-soft)" },
  no_key: { label: "off (no key)", dot: "var(--viz-gray)" },
};

export function Layout({ children }: { children: ReactNode }) {
  const [paletteOpen, setPalette] = useState(false);
  const [chatOpen, setChat] = useState(false);
  const [navOpen, setNav] = useState(false);
  const loc = useLocation();
  const health = useApi<any>("/api/health", { refetchInterval: 60_000 });
  const model = useApi<any>("/api/model/status", { refetchInterval: 60_000, retry: false });
  const modelMeta = model.data ? MODEL_STATE[model.data.state] : undefined;
  const [authOpen, setAuth] = useState(false);
  useEffect(() => {
    const h = () => setAuth(true);
    window.addEventListener(AUTH_EVENT, h);
    return () => window.removeEventListener(AUTH_EVENT, h);
  }, []);
  useEffect(() => setNav(false), [loc.pathname]);
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette(true); }
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "j") { e.preventDefault(); setChat((c) => !c); }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, []);
  return (
    <div className="h-full flex">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:p-2 focus:bg-panel">Skip to content</a>
      <aside className={clsx("fixed lg:static z-40 inset-y-0 left-0 w-60 shrink-0 bg-panel border-r border-line flex flex-col transition-transform",
        navOpen ? "translate-x-0" : "-translate-x-full lg:translate-x-0")} aria-label="Workspaces">
        <div className="px-4 py-3.5 border-b border-line flex items-center gap-2">
          <div className="w-7 h-7 rounded-lg bg-accent text-white grid place-items-center font-mono font-bold">D</div>
          <div>
            <div className="font-semibold leading-tight">DODDY Intelligence</div>
            <div className="text-[11px] text-faint leading-tight">Personal-agent market OS</div>
          </div>
          <button className="ml-auto lg:hidden p-1" onClick={() => setNav(false)} aria-label="Close navigation"><X size={16} /></button>
        </div>
        <nav className="flex-1 overflow-y-auto scroll-thin py-2">
          {NAV.map((g) => (
            <div key={g.group} className="mb-2">
              <div className="px-4 pt-2 pb-1 text-[10.5px] uppercase tracking-wider text-faint">{g.group}</div>
              {g.items.map((it) => (
                <NavLink key={it.to} to={it.to} end={it.to === "/"}
                  className={({ isActive }) => clsx("mx-2 flex items-center gap-2.5 px-2.5 py-1.5 rounded-lg text-[13px]",
                    isActive ? "bg-accent-soft text-accent font-medium" : "text-dim hover:bg-panel2 hover:text-ink")}>
                  <it.icon size={15} />{it.label}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div className="px-4 py-2.5 border-t border-line text-[11px] text-faint">
          <div>PAEval snapshot: <span className="num">{health.data?.paeval_as_of ?? "…"}</span></div>
          {modelMeta ? (
            <Link to="/research-ops" title={model.data.message} className="flex items-center gap-1.5 hover:text-ink">
              <span className="inline-block h-2 w-2 rounded-full shrink-0" style={{ background: modelMeta.dot }} aria-hidden />
              Model: {modelMeta.label}
            </Link>
          ) : (
            <div>Model: {health.data ? (health.data.llm ? "key set" : "off (no key)") : "…"}</div>
          )}
        </div>
      </aside>
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="h-12 shrink-0 border-b border-line bg-panel/80 backdrop-blur flex items-center gap-2 px-3">
          <button className="lg:hidden p-2" onClick={() => setNav(true)} aria-label="Open navigation"><Menu size={16} /></button>
          <button onClick={() => setPalette(true)} className="flex items-center gap-2 flex-1 max-w-xl bg-panel2 border border-line rounded-lg px-3 py-1.5 text-dim text-[13px] hover:border-accent"
            aria-label="Search everything">
            <Search size={14} /> Search products, evidence, papers, feedback…
            <kbd className="ml-auto text-[10.5px] border border-line rounded px-1.5 py-0.5 font-mono">⌘K</kbd>
          </button>
          <div className="ml-auto flex items-center gap-1">
            <button onClick={() => setChat(true)} className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg hover:bg-panel2 text-[13px] text-dim" aria-label="Ask the intelligence base">
              <MessageSquare size={14} /> Ask <kbd className="text-[10.5px] border border-line rounded px-1 font-mono">⌘J</kbd>
            </button>
            <ThemeToggle />
          </div>
        </header>
        <main id="main" className="flex-1 overflow-y-auto scroll-thin">
          <div className="max-w-[1500px] mx-auto p-5">{children}</div>
        </main>
      </div>
      {navOpen && <div className="fixed inset-0 z-30 bg-black/40 lg:hidden" onClick={() => setNav(false)} />}
      {paletteOpen && <CommandPalette onClose={() => setPalette(false)} />}
      <ChatPanel open={chatOpen} onClose={() => setChat(false)} />
      {authOpen && <TokenDialog onClose={() => setAuth(false)} />}
    </div>
  );
}

/** Shown when the API answers 401: this deployment requires an access token (DOS_API_TOKEN). */
function TokenDialog({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const [value, setValue] = useState("");
  const had = !!token();
  const save = (e: FormEvent) => {
    e.preventDefault();
    setToken(value.trim() || null);
    onClose();
    qc.invalidateQueries();
  };
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-label="Access token required">
      <div className="absolute inset-0 bg-black/50" onClick={onClose} />
      <form onSubmit={save} className="relative bg-panel border border-line rounded-xl p-5 w-full max-w-md space-y-3 shadow-xl">
        <h2 className="font-semibold">Access token required</h2>
        <p className="text-[13px] text-dim">
          {had ? "The saved token was rejected." : "This deployment protects its data with an access token."} Enter the
          value of <code>DOS_API_TOKEN</code>. It is kept in this browser only (localStorage) and sent as a bearer token.
        </p>
        <label className="block text-[12px] text-dim">Token
          <input type="password" autoFocus autoComplete="off" value={value} onChange={(e) => setValue(e.target.value)}
            className="mt-1 w-full bg-panel2 border border-line rounded-lg px-2.5 py-1.5 text-[13px] outline-none focus:border-accent" />
        </label>
        <div className="flex justify-end gap-2">
          {had && <button type="button" className="px-3 py-1.5 text-[13px] rounded-lg hover:bg-panel2" onClick={() => { setToken(null); onClose(); }}>Forget saved token</button>}
          <button type="button" className="px-3 py-1.5 text-[13px] rounded-lg hover:bg-panel2" onClick={onClose}>Cancel</button>
          <button type="submit" className="px-3 py-1.5 text-[13px] rounded-lg bg-accent text-white">Save token</button>
        </div>
      </form>
    </div>
  );
}
