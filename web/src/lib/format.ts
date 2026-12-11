export const STATUS_META: Record<string, { label: string; color: string; rank: number }> = {
  verified: { label: "Independently observed", color: "#16a34a", rank: 0 },
  documented: { label: "Documented", color: "#2563eb", rank: 1 },
  partial: { label: "Partly disclosed/tested", color: "#0d9488", rank: 2 },
  limited: { label: "Limited / conditional", color: "#d97706", rank: 3 },
  planned: { label: "Planned", color: "#7c3aed", rank: 4 },
  stale: { label: "Historical / unconfirmed", color: "#78716c", rank: 5 },
  unsupported: { label: "Not supported", color: "#dc2626", rank: 6 },
  undisclosed: { label: "Not disclosed", color: "#94a3b8", rank: 7 },
  unknown: { label: "Unknown", color: "#64748b", rank: 8 },
  // DODDY inventory statuses
  implemented: { label: "Implemented", color: "#16a34a", rank: 0 },
  experimental: { label: "Experimental", color: "#0d9488", rank: 2 },
  missing: { label: "Missing", color: "#dc2626", rank: 6 },
};

export const CATEGORY_META: Record<string, { label: string; color: string }> = {
  confirmed_fact: { label: "Confirmed fact", color: "#16a34a" },
  independent_observation: { label: "Independent observation", color: "#059669" },
  vendor_claim: { label: "Vendor claim", color: "#2563eb" },
  third_party_report: { label: "Third-party report", color: "#7c3aed" },
  user_experience: { label: "User experience", color: "#d97706" },
  scientific_finding: { label: "Scientific finding", color: "#0891b2" },
  inference: { label: "Inference", color: "#a855f7" },
  prediction: { label: "Prediction", color: "#db2777" },
  hypothesis: { label: "Hypothesis", color: "#ea580c" },
  unknown: { label: "Unknown", color: "#64748b" },
};

export const DOMAIN_LABEL: Record<string, string> = {
  autonomy: "Autonomy & background",
  execution: "Execution environments",
  communication: "Calls, messages & identity",
  integrations: "Connectors & tools",
  memory: "Memory & personalization",
  interaction: "Channels & interfaces",
  work: "Research & deliverables",
  transactions: "Transactions & bookings",
  collaboration: "Collaboration",
  reliability: "Reliability & recovery",
  privacy_security: "Permissions & security",
  positioning: "Positioning",
  access: "Access & regions",
  pricing: "Pricing",
  evaluation: "Evaluations",
};

/** Display names for the region codes the sources use; a code that is not listed is shown as it is. */
export const REGION_LABEL: Record<string, string> = {
  CN: "China", US: "United States", SG: "Singapore", OSS: "Open source (OSS)", JP: "Japan", IN: "India", UK: "United Kingdom",
  RU: "Russia", PL: "Poland", CA: "Canada", NL: "Netherlands", UNK: "Not recorded",
};

export const PALETTE = ["#38bdf8", "#a78bfa", "#34d399", "#fbbf24", "#f87171", "#60a5fa", "#f472b6", "#2dd4bf", "#fb923c", "#a3e635", "#c084fc", "#94a3b8"];

export function fmtDate(s?: string | null) {
  if (!s) return "—";
  const d = new Date(s.length <= 10 ? s + "T00:00:00Z" : s);
  if (isNaN(d.getTime())) return s;
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function fmtAgo(s?: string | null) {
  if (!s) return "—";
  const d = new Date(s).getTime();
  const m = Math.round((Date.now() - d) / 60000);
  if (m < 1) return "just now";
  if (m < 60) return `${m}m ago`;
  const h = Math.round(m / 60);
  if (h < 48) return `${h}h ago`;
  return `${Math.round(h / 24)}d ago`;
}

export const pct = (v?: number | null, d = 0) => (v === null || v === undefined ? "—" : `${(v * 100).toFixed(d)}%`);
export const host = (u?: string | null) => {
  try {
    return u ? new URL(u).hostname.replace(/^www\./, "") : "";
  } catch {
    return u ?? "";
  }
};

/** Only http(s) URLs become links: a javascript:/data: URL from an untrusted source must never be clickable. */
export const safeHref = (u?: string | null): string | undefined => (u && /^https?:\/\//i.test(u.trim()) ? u.trim() : undefined);
