// Browser end-to-end smoke test against the FastAPI-served build.
// Usage: BASE=http://127.0.0.1:8000 node e2e/smoke.mjs   (exit code 1 on any failure)
import { createRequire } from "module";
const { chromium } = createRequire(import.meta.url)("playwright"); // globally installed in CI/dev images

const BASE = process.env.BASE ?? "http://127.0.0.1:8000";
const ROUTES = ["/", "/market", "/trends", "/competitors", "/capabilities", "/evolution", "/consumers", "/architecture", "/memory-lab",
  "/failures", "/library", "/open-source", "/benchmarks", "/graph", "/opportunities", "/doddy", "/strategy", "/economics",
  "/research-ops", "/bookmarks", "/agent-builders"];
const failures = [];
const check = (ok, msg) => { if (!ok) failures.push(msg); console.log(`${ok ? "✓" : "✗"} ${msg}`); };

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const errors = [];
page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
page.on("console", (m) => { if (m.type() === "error" && !/favicon/.test(m.text())) errors.push(`console: ${m.text()}`); });
page.on("response", (r) => { if (r.url().includes("/api/") && r.status() >= 500) errors.push(`HTTP ${r.status()} ${r.url()}`); });

for (const r of ROUTES) {
  errors.length = 0;
  await page.goto(BASE + r, { waitUntil: "networkidle" });
  const h1 = await page.locator("h1").first().textContent({ timeout: 10000 }).catch(() => null);
  const alerts = await page.locator('[role="alert"]').count();
  check(!!h1 && errors.length === 0 && alerts === 0, `${r} renders "${h1 ?? "?"}"${errors.length ? " — " + errors.join(" | ") : ""}${alerts ? ` — ${alerts} error state(s)` : ""}`);
}

// competitor drill-down + capability evidence drawer
await page.goto(BASE + "/competitors", { waitUntil: "networkidle" });
await page.locator("table.data tbody tr a").first().click();
await page.waitForLoadState("networkidle");
check(/\/competitors\/.+/.test(page.url()), "competitor row opens a product profile");
const profileUrl = page.url();
await page.goto(BASE + "/capabilities", { waitUntil: "networkidle" });
await page.locator("table.data tbody td button").first().click();
await page.waitForTimeout(800);
check(await page.getByRole("dialog").count() > 0, "capability cell opens the evidence drawer");
await page.keyboard.press("Escape");

// agent-builder comparison: every stated cell opens its quotes with a vendor source link
await page.goto(BASE + "/agent-builders", { waitUntil: "networkidle" });
const matrixRows = await page.locator('[data-testid="builder-matrix"] tbody tr').count();
const apiCompanies = await page.evaluate(async () => (await (await fetch("/api/landscapes/agent_builders")).json()).companies.length);
check(matrixRows === apiCompanies && matrixRows > 0, `agent-builder matrix shows every tracked company (${matrixRows}/${apiCompanies})`);
await page.locator('[data-testid="builder-matrix"] button[aria-label$=": stated"]').first().click();
await page.waitForTimeout(500);
const quoteLinks = await page.locator('[data-testid="cell-quotes"] a[href^="http"]').count();
check(quoteLinks > 0, `a stated cell shows its quoted vendor sentence with a source link (${quoteLinks})`);
await page.keyboard.press("Escape");
await page.getByLabel("Filter companies").fill("viktor");
check(await page.locator('[data-testid="builder-matrix"] tbody tr').count() === 1, "company filter narrows the matrix");
await page.getByLabel("Filter companies").fill("");
// why each company is listed: the vendor's own sentence when there is one, else an explicit "not stated" (derived from the API)
{
  const lmi = await (await fetch(BASE + "/api/landscapes/agent_builders")).json();
  const quoted = lmi.companies.find((c) => c.inclusion?.quotes?.length);
  const unquoted = lmi.companies.find((c) => c.inclusion && !c.inclusion.quotes.length);
  for (const co of [quoted, unquoted].filter(Boolean)) {
    await page.getByRole("button", { name: `${co.name}: why it is listed` }).click();
    await page.waitForTimeout(300);
    const box = page.locator('[data-testid="inclusion"]');
    const ok = co.inclusion.quotes.length
      ? (await box.locator('[data-testid="inclusion-quotes"] a[href^="http"]').count()) > 0 && (await box.innerText()).includes(co.inclusion.quotes[0].text.slice(0, 40))
      : /No sentence on the pages read met the quoting rule/.test(await box.innerText());
    check(ok, `the company drawer says why ${co.name} is listed (${co.inclusion.quotes.length ? "vendor quote" : "no quote: analyst's selection"})`);
    if (co.found_via) {
      const fv = page.locator('[data-testid="found-via-named"]');
      const fvOk = co.found_via.quotes.length
        ? (await fv.locator('[data-testid="found-via-quotes"] a[href^="http"]').count()) === co.found_via.quotes.length
        : /Not matched as written/.test(await fv.innerText());
      check(fvOk, `the drawer shows where ${co.name} was named on the Found-via pages (${co.found_via.quotes.length})`);
    }
    await page.keyboard.press("Escape");
  }
  // a Found-via quote says whose page it is and when it was first read; a longer name is shown as a near miss, never counted
  const withQuote = lmi.companies.find((c) => c.found_via?.quotes?.length);
  const withNear = lmi.companies.find((c) => c.found_via?.near_misses?.length);
  for (const co of [withQuote, withNear].filter(Boolean)) {
    await page.getByRole("button", { name: `${co.name}: why it is listed` }).click();
    await page.waitForTimeout(300);
    const txt = await page.locator('[data-testid="found-via-named"]').innerText();
    if (co === withQuote) {
      const q = co.found_via.quotes[0];
      check(txt.includes(q.own_site ? `${co.name}'s own page` : "a third-party page") && txt.includes(`first matched on this page ${q.first_read}`),
        `a Found-via quote for ${co.name} says whose page it is and when the page first matched it`);
    } else {
      const nm = co.found_via.near_misses[0];
      check(txt.includes(nm.only_inside ? `only as part of “${nm.longer}”` : `was found inside “${nm.longer}”`) && !co.found_via.quotes.some((q) => q.url === nm.url),
        `a near miss for ${co.name} (“${nm.longer}”) is shown and not counted`);
    }
    await page.keyboard.press("Escape");
  }
  if (lmi.found_via_read) {
    const shown = await page.locator('[data-testid="found-via-status"]').count();
    check(shown === lmi.found_via_read.pages.length, `each Found-via page shows what reading it found (${shown}/${lmi.found_via_read.pages.length})`);
  }
}
// statements the vendor calls "in progress" are shown as such, never as stated (derived from the API, not hard-coded)
const lm = await (await fetch(BASE + "/api/landscapes/agent_builders")).json();
const withPending = lm.companies.flatMap((c) => Object.entries(c.cells).filter(([, x]) => x.pending?.length).map(([d]) => [c, d]));
if (withPending.length) {
  const [co, dim] = withPending[0];
  const label = lm.dimensions.find((x) => x.id === dim).label;
  await page.locator(`[data-testid="builder-matrix"] button[aria-label^="${co.name}, ${label}:"]`).first().click();
  await page.waitForTimeout(300);
  check(await page.locator('[data-testid="cell-pending"] blockquote').count() > 0, `an in-progress statement is shown apart from stated ones (${co.name}, ${label})`);
  await page.keyboard.press("Escape");
}
const vc = await (await fetch(BASE + "/api/landscapes/agent_builders/changes?limit=40")).json();
const feedItems = await page.locator('[data-testid="landscape-changes"] li').count();
check(feedItems === vc.items.length && vc.items.every((x) => x.kind === "vendor_change"), `"What changed" lists vendor changes only by default (${feedItems})`);

// claim precision review: the queue and per-extractor precision come from the API (nothing hard-coded)
await page.goto(BASE + "/research-ops", { waitUntil: "networkidle" });
await page.getByRole("tab", { name: "Claim review" }).click().catch(() => page.getByText("Claim review").first().click());
await page.waitForTimeout(700);
const rq = await (await fetch(BASE + "/api/research/claim-reviews?state=pending&limit=100")).json();
const rs = await (await fetch(BASE + "/api/research/claim-reviews/stats")).json();
check(await page.locator('[data-testid="extractor-precision"] > div').count() === Object.keys(rs.extractors).length,
  `claim review shows precision per extractor (${Object.keys(rs.extractors).join(", ")})`);
check(await page.locator('[data-testid="review-queue"] > li').count() === rq.items.length, `claim review queue lists the pending sample (${rq.items.length})`);

// briefing history: earlier versions of today's briefing stay readable (derived from the API)
const bh = await (await fetch(BASE + "/api/briefing")).json();
if ((bh.versions ?? []).length > 1) {
  await page.goto(BASE + "/", { waitUntil: "networkidle" });
  const older = bh.versions[1].version;
  await page.getByLabel("Version").selectOption(String(older));
  await page.waitForTimeout(500);
  check(await page.getByText(`Viewing version ${older} of this day's briefing`).count() === 1, `an earlier briefing version can be opened (v${older} of ${bh.versions.length})`);
}

// provider credentials card: Exa shows its key state
await page.goto(BASE + "/research-ops", { waitUntil: "networkidle" });
await page.getByRole("button", { name: /Provider yield/ }).click().catch(() => page.getByText("Provider yield").first().click());
await page.waitForTimeout(600);
const exaRow = await page.locator('[data-testid="provider-exa"]').textContent().catch(() => "");
check(/no key|key works|off|on/.test(exaRow ?? ""), `providers tab shows the Exa key state ("${(exaRow ?? "").slice(0, 60)}")`);

// global search (⌘K)
await page.goto(BASE + "/", { waitUntil: "networkidle" });
await page.keyboard.press("Control+k");
await page.keyboard.type("memory");
await page.waitForTimeout(1500);
check(await page.locator('[role="option"]').count() > 0, "⌘K search returns results for 'memory'");
await page.keyboard.press("Escape");

// chat (⌘J)
await page.keyboard.press("Control+j");
const box = page.getByLabel("Question", { exact: true });
await box.fill("What are users complaining about?");
await box.press("Enter");
await page.waitForTimeout(2500);
check((await page.locator("aside a[href^='http']").count()) > 0, "chat answer shows source citations");
await page.keyboard.press("Escape");
check((await page.locator('aside[aria-label="Ask the intelligence base"]').count()) === 0, "Escape closes the chat panel");

// a Polish question is searched in English: the panel says which English question the evidence was searched with
// (the rewrite itself needs a model key; the backend side is pinned by pytest, so the reply is served by the browser)
const pl = await browser.newPage({ viewport: { width: 1440, height: 900 } });
await pl.route("**/api/chat", (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
  question: "Na co użytkownicy się skarżą?", intent: "complaints", mode: "model", answer: "Skarżą się głównie na pamięć [1].",
  searched_as: "What do users complain about most?", confidence: "grounded in cited items",
  citations: [{ n: 1, title: "Memory loss", url: "https://example.com/x", category: "user_experience", date: "2026-12-01" }] }) }));
await pl.goto(BASE + "/", { waitUntil: "networkidle" });
await pl.keyboard.press("Control+j");
const plBox = pl.getByLabel("Question", { exact: true });
await plBox.fill("Na co użytkownicy się skarżą?");
await plBox.press("Enter");
await pl.waitForTimeout(800);
check(await pl.getByText("What do users complain about most?").first().isVisible().catch(() => false), "chat shows the English question the evidence was searched with");
await pl.close();

// founder questions on the home page, and charts actually draw (tree-shaken ECharts registry)
await page.goto(BASE + "/", { waitUntil: "networkidle" });
await page.waitForSelector('section[aria-label="Founder questions"]', { timeout: 15000 });
check((await page.locator('section[aria-label="Founder questions"] h2').count()) === 6, "home answers six founder questions with evidence links");
const CHART_ROUTES = { "/graph": [1] };
for (const [key, [min, tab]] of Object.entries(CHART_ROUTES)) {
  const r = key.split("#")[0];
  const errs = [];
  const h = (m) => { if (m.type() === "error" || /ECharts|not (imported|registered)/i.test(m.text())) errs.push(m.text().slice(0, 120)); };
  page.on("console", h);
  await page.goto(BASE + r, { waitUntil: "networkidle" });
  if (tab) await page.getByRole("tab", { name: tab }).click();
  await page.waitForTimeout(800);
  const drawn = await page.locator('div[role="img"] canvas').count();
  page.off("console", h);
  check(drawn >= min && errs.length === 0, `${r}${tab ? " › " + tab : ""} draws ${drawn} chart(s)${errs.length ? " — " + errs.join(" | ") : ""}`);
}

// research ops: monitors, claims drawer, contradictions, question tree drawer
await page.goto(BASE + "/research-ops", { waitUntil: "networkidle" });
await page.getByRole("tab", { name: "Monitors" }).click();
await page.waitForSelector("text=/Vendor feeds|HN mentions/", { timeout: 15000 });
check((await page.locator("table.data tbody tr").count()) > 0, "Research Ops › Monitors lists monitors");
await page.getByRole("tab", { name: "Claims & verification" }).click();
await page.waitForSelector("table.data tbody tr", { timeout: 15000 });
await page.locator("table.data tbody tr").first().locator("td button").first().click();
await page.waitForSelector('[role="dialog"] blockquote', { timeout: 10000 });
check((await page.locator('[role="dialog"] a[href^="http"]').count()) > 0, "claim drawer shows the claim with its source link");
await page.keyboard.press("Escape");
await page.getByRole("tab", { name: "Contradictions" }).click();
await page.waitForSelector("text=/open|No contradictions/", { timeout: 10000 });
check((await page.locator('[role="alert"]').count()) === 0, "Contradictions tab renders without errors");
await page.getByRole("tab", { name: "Provider yield" }).click();
await page.waitForSelector("text=/Provider yield|No provider calls/", { timeout: 10000 });
check((await page.locator('[role="alert"]').count()) === 0, "Provider yield tab renders");
await page.getByRole("tab", { name: "Research questions" }).click();
await page.waitForSelector("table.data tbody tr td button", { timeout: 15000 });
await page.locator("table.data tbody tr td button").first().click();
await page.waitForSelector('[role="dialog"]', { timeout: 10000 });
check(/Research question #\d+/.test(await page.locator('[role="dialog"] h2').first().innerText()), "question opens its detail drawer (tree, trace, claims)");
{
  // a run answered from the provider cache shows how many cached items it reused (question 27 was re-run against the cache)
  await page.keyboard.press("Escape");
  const qs = await (await page.request.get(BASE + "/api/research/questions?limit=200")).json().catch(() => null);
  const list = Array.isArray(qs) ? qs : qs?.items ?? qs?.questions ?? [];
  const target = list.find((q) => /Copilot Cowork for personal accounts.*ship, change or remove/.test(q.question ?? ""));
  if (target) {
    await page.locator("table.data tbody tr td button", { hasText: target.question }).first().click();
    await page.waitForSelector('[data-testid="job-metrics"]', { timeout: 10000 });
    const t = await page.locator('[data-testid="job-metrics"]').innerText();
    check(/\d+\/\d+\s*reused/.test(t), `question drawer shows items reused from the provider cache (${t.replace(/\s+/g, " ").match(/\d+\/\d+ reused/)?.[0] ?? t.slice(0, 60)})`);
    await page.keyboard.press("Escape");
  } else {
    check(false, "question drawer shows items reused from the provider cache (question not found in /api/research/questions)");
  }
}
await page.keyboard.press("Escape");

// forecasts and complaint clusters
await page.goto(BASE + "/evolution", { waitUntil: "networkidle" });
await page.getByRole("tab", { name: "Predictions" }).click();
await page.waitForSelector("text=How these forecasts are made", { timeout: 10000 });
check((await page.locator("text=/cadence:v1|adoption:v1|analyst/").count()) > 0, "predictions show their forecasting method");
await page.goto(BASE + "/consumers", { waitUntil: "networkidle" });
await page.waitForSelector("text=Complaint & unmet-demand clusters", { timeout: 10000 });
check((await page.locator("text=/statements/").count()) > 0, "consumer page shows complaint/demand clusters");

// Today pulse + Trends: what is drawn must be what the API says (nothing typed in by hand)
{
  const pulse = await (await fetch(BASE + "/api/pulse")).json();
  await page.goto(BASE + "/", { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="pulse"]', { timeout: 10000 });
  const hero = (await page.locator('[data-testid="pulse"] .viz-rise').first().textContent())?.trim();
  check(hero === String(pulse.events_7d), `Today hero shows the API's events in 7 days (${hero} vs ${pulse.events_7d})`);
  check((await page.locator('[data-testid="pulse"] svg[aria-label^="Dated events per week"] rect[tabindex="0"]').count()) === pulse.weeks.length, `weekly chart has one hover target per week (${pulse.weeks.length})`);
  await page.getByRole("button", { name: "90 days" }).click();
  check((await page.getByRole("button", { name: "90 days" }).getAttribute("aria-pressed")) === "true", "movers toggle switches to 90 days");
  const evSum = await page.locator('[data-testid="pulse"] [role="img"][aria-label^="Claims by evidence category"]').count();
  check(evSum === 1 || pulse.claims_total === 0, "evidence mix bar is present when there are claims");
  const tr = await (await fetch(BASE + "/api/trends")).json();
  await page.goto(BASE + "/trends", { waitUntil: "networkidle" });
  await page.waitForSelector('svg[aria-label^="Heatmap of dated events"]', { timeout: 10000 });
  const cols = tr.heatmap.weeks.length, shown = Math.min(14, tr.heatmap.rows.length);
  check((await page.locator('svg[aria-label^="Heatmap of dated events"] rect[fill="transparent"]').count()) % shown === 0, `heatmap draws a whole number of cells for ${shown} products (${cols} weeks in the data)`);
  check((await page.getByRole("heading", { name: "How capabilities are spread" }).count()) === 1 && (await page.locator('[role="img"][aria-label*="documented or verified"]').count()) === tr.domains.length, `Trends draws one capability bar per domain (${tr.domains.length})`);
  await page.goto(BASE + "/market", { waitUntil: "networkidle" });
  await page.waitForSelector('svg[aria-label^="Scatter of"]', { timeout: 10000 });
  const mk0 = await (await fetch(BASE + "/api/market")).json();
  check((await page.locator('svg[aria-label^="Scatter of"] circle').count()) === mk0.map.length, `Market scatter draws one dot per tracked product (${mk0.map.length})`);
  const regionBtn = page.locator('button[aria-pressed]').filter({ hasText: /^(China|United States)/ }).first();
  await regionBtn.click();
  check((await regionBtn.getAttribute("aria-pressed")) === "true" && (await page.locator('svg[aria-label^="Scatter of"] circle').count()) === mk0.map.length, "Market: picking a region keeps every dot in place (the others turn gray)");
  check((await page.locator('svg[aria-label^="Heatmap of dated events"]').count()) === 1, "Market: the event heatmap is drawn");
  const m = await (await fetch(BASE + "/api/market")).json();
  const vel = await (await fetch(BASE + "/api/evolution")).json();
  check(m.active_30d === vel.velocity.filter((v) => v.events_30d > 0).length, `Market 'Active · 30d' counts every active product (${m.active_30d}), not just the 25 listed`);
}

// Opportunities: the score is split into measured and assumed points, and the two always add up to the score shown
{
  const op = await (await fetch(BASE + "/api/opportunities")).json();
  await page.goto(BASE + "/opportunities", { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="opp-split"]', { timeout: 10000 });
  const read = async () => ({
    m: Number(await page.getAttribute('[data-testid="opp-split"]', "data-measured")), a: Number(await page.getAttribute('[data-testid="opp-split"]', "data-assumed")),
    sc: Number(await page.locator('[data-testid="opp-score"]').textContent()),
  });
  const r0 = await read(), top = [...op.items].sort((a, b) => b.score - a.score)[0];
  check(Math.abs(r0.m + r0.a - r0.sc) < 0.15, `Opportunities: measured ${r0.m} + assumed ${r0.a} points equal the score ${r0.sc}`);
  check(Math.abs(r0.sc - 100 * top.score) < 0.15, `Opportunities: the top score on the page (${r0.sc}) is the server's (${(100 * top.score).toFixed(1)})`);
  const nAsm = Object.values(top.factors).filter((f) => f.assumption).length;
  check((await page.getByText("Assumption", { exact: true }).count()) === nAsm, `Opportunities: ${nAsm} factor(s) carry the Assumption tag, as in the data`);
  await page.locator("#w-demand").fill("0.5");
  await page.waitForTimeout(300);
  const r1 = await read();
  check(Math.abs(r1.m + r1.a - r1.sc) < 0.15 && Math.abs(r1.sc - r0.sc) > 0.05, `Opportunities: after changing a weight the split still adds up (${r1.m} + ${r1.a} = ${r1.sc})`);
}

// Capability Matrix, Competitor Explorer, Product Evolution: what is drawn must be what the API says
{
  const cap = await (await fetch(BASE + "/api/capabilities")).json();
  await page.goto(BASE + "/capabilities", { waitUntil: "networkidle" });
  await page.waitForSelector('[role="img"][aria-label*="documented or verified"]', { timeout: 10000 });
  check((await page.locator('[role="img"][aria-label*="documented or verified"]').count()) === cap.domains.length, `Capability Matrix draws one adoption bar per domain (${cap.domains.length})`);
  const docMax = Math.max(...cap.domains.map((d) => (cap.adoption[d]?.verified ?? 0) + (cap.adoption[d]?.documented ?? 0)));
  const topNum = Number((await page.locator("li:has([role=img][aria-label*='documented or verified']) .num").first().textContent())?.trim());
  check(topNum === docMax, `Capability Matrix: the top domain's documented count (${topNum}) is the API's (${docMax})`);
  check((await page.locator("table.data tbody td button").count()) === cap.products.length * cap.domains.length, `Capability Matrix has one cell per product and domain (${cap.products.length} × ${cap.domains.length})`);
  const pick = page.locator("li:has([role=img][aria-label*='documented or verified']) button[aria-pressed]").first();
  await pick.click();
  check((await pick.getAttribute("aria-pressed")) === "true", "Capability Matrix: clicking a domain bar sorts the matrix by that domain");
  await pick.click();

  const prods = await (await fetch(BASE + "/api/products")).json();
  const profiled = prods.filter((p) => p.profiled);
  await page.goto(BASE + "/competitors", { waitUntil: "networkidle" });
  await page.waitForSelector("table.data tbody tr", { timeout: 10000 });
  check((await page.locator("table.data tbody tr").count()) === profiled.length, `Competitor Explorer lists every profiled product (${profiled.length})`);
  const DOMS = ["autonomy", "execution", "communication", "integrations", "memory", "interaction", "work", "transactions", "collaboration", "reliability", "privacy_security"];
  const row0 = page.locator("table.data tbody tr").first();
  const name0 = (await row0.locator("a").first().textContent())?.trim();
  const p0 = prods.find((p) => p.name === name0);
  const want = DOMS.filter((d) => ["verified", "documented"].includes(p0?.domains?.[d])).length;
  check(p0 && (await row0.getByText(`${want}/${DOMS.length}`, { exact: true }).count()) === 1 && (await row0.locator("span[title][class*='rounded-[3px]']").count()) === DOMS.length,
    `Competitor Explorer: ${name0} shows ${want}/${DOMS.length} domains documented, with one square per domain`);

  const evo = await (await fetch(BASE + "/api/evolution")).json();
  await page.goto(BASE + "/evolution", { waitUntil: "networkidle" });
  await page.getByRole("tab", { name: "Velocity" }).click();
  await page.waitForSelector('svg[aria-label^="Heatmap of dated events"]', { timeout: 10000 });
  check((await page.locator(`svg[aria-label="Heatmap of dated events: ${evo.heatmap.rows.length} products by ${evo.heatmap.weeks.length} weeks"]`).count()) === 1, `Product Evolution heatmap draws ${evo.heatmap.rows.length} products by ${evo.heatmap.weeks.length} weeks`);
  check((await page.locator("table.data, table").filter({ hasText: "Accel." }).locator("tbody tr").count()) === evo.velocity.length, `Velocity ranking lists every product with dated events (${evo.velocity.length})`);
  await page.locator('svg[aria-label^="Heatmap of dated events"] text.cursor-pointer').first().click();
  check(page.url().includes("products=") && (await page.getByRole("tab", { selected: true }).textContent()) === "Timeline", "Product Evolution: clicking a heatmap name opens that product's timeline");
  await page.goto(BASE + "/evolution", { waitUntil: "networkidle" });
  await page.getByRole("tab", { name: "Convergence" }).click();
  await page.waitForSelector('button[aria-label*="%"]', { timeout: 10000 });
  check((await page.locator('button[aria-label*="%"]').count()) === evo.convergence.length, `Convergence draws one bar per domain (${evo.convergence.length})`);
  await page.locator('button[aria-label*="%"]').first().click();
  check(page.url().endsWith("/capabilities"), "Convergence: clicking a row opens the capability matrix");
}

// Agent Builders and Consumer Intelligence: the hero, the bars and the filters must agree with the API
{
  const ab = await (await fetch(BASE + "/api/landscapes/agent_builders")).json();
  await page.goto(BASE + "/agent-builders", { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="builder-kpis"]', { timeout: 10000 });
  const abHero = (await page.locator('[data-testid="builder-kpis"] .viz-rise').first().textContent())?.trim();
  check(abHero === String(ab.companies.length), `Agent Builders hero shows the number of companies (${abHero} vs ${ab.companies.length})`);
  const stating = (id) => ab.companies.filter((c) => c.cells[id]?.stated && !c.cells[id]?.testimonial_only).length;
  const abBars = page.locator("button[aria-pressed]").filter({ has: page.locator("span.viz-growx") });
  check((await abBars.count()) === ab.dimensions.length, `Agent Builders draws one bar per dimension (${ab.dimensions.length})`);
  const nums = (await abBars.locator(".num").allTextContents()).map((t) => Number(t.trim()));
  const want = ab.dimensions.map((x) => stating(x.id));
  check(JSON.stringify(nums) === JSON.stringify(want), `Agent Builders: every bar's number is the count of companies that state it (${want.join(", ")})`);
  const firstBar = abBars.first();
  const firstId = ab.dimensions[0].id;
  await firstBar.click();
  check((await firstBar.getAttribute("aria-pressed")) === "true" && (await page.locator('[data-testid="builder-matrix"] tbody tr').count()) === stating(firstId),
    `Agent Builders: clicking a bar keeps only the ${stating(firstId)} companies that state it`);

  const ci = await (await fetch(BASE + "/api/consumer")).json();
  await page.goto(BASE + "/consumers", { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="consumer-kpis"]', { timeout: 10000 });
  const ciHero = (await page.locator('[data-testid="consumer-kpis"] .viz-rise').first().textContent())?.trim();
  check(ciHero === String(ci.reports), `Consumer Intelligence hero shows the selected reports (${ciHero} vs ${ci.reports})`);
  const polRows = page.locator('button[aria-label*=" reports ("]');
  check((await polRows.count()) === ci.clusters.length + Object.keys(ci.by_product).length, `Consumer Intelligence draws one bar per theme (${ci.clusters.length}) and per product (${Object.keys(ci.by_product).length})`);
  const c0 = [...ci.clusters].sort((a, b) => b.total - a.total)[0];
  await polRows.first().click();
  const fb = await (await fetch(BASE + "/api/feedback?" + new URLSearchParams({ theme: c0.theme }))).json();
  await page.waitForTimeout(500);
  check(page.url().includes("theme=" + encodeURIComponent(c0.theme)) && (await page.getByText(`${fb.length} matching`).count()) === 1, `Consumer Intelligence: clicking the top theme lists its ${fb.length} reports`);
}

// Failure Atlas, Open-Source Radar and Architecture Intelligence: hero, bars and filters must agree with the API
{
  const fa = await (await fetch(BASE + "/api/failures")).json();
  await page.goto(BASE + "/failures", { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="failure-kpis"]', { timeout: 10000 });
  const total = fa.modes.reduce((n, m) => n + m.reports, 0);
  const faHero = (await page.locator('[data-testid="failure-kpis"] .viz-rise').first().textContent())?.trim();
  check(faHero === String(total), `Failure Atlas hero shows the report tags (${faHero} vs ${total})`);
  const faRows = page.locator("button[aria-expanded]").filter({ has: page.locator("span.viz-growx") });
  check((await faRows.count()) === fa.modes.length, `Failure Atlas draws one row per failure mode (${fa.modes.length})`);
  const sorted = [...fa.modes].sort((a, b) => b.reports - a.reports);
  const faNums = (await faRows.locator(".num").allTextContents()).map((t) => Number(t.trim()));
  check(JSON.stringify(faNums) === JSON.stringify(sorted.map((m) => m.reports)), `Failure Atlas: every row's number is the mode's report count, largest first (${sorted.slice(0, 4).map((m) => m.reports).join(", ")}, …)`);
  const withNone = fa.modes.filter((m) => m.reports === 0).length;
  check((await page.getByText(`No selected report yet · ${withNone}`).count()) === (withNone ? 1 : 0), `Failure Atlas lists the ${withNone} mode(s) with no report apart, as empty bars`);
  await faRows.first().click();
  check((await faRows.first().getAttribute("aria-expanded")) === "true" && (await page.getByText("Root causes", { exact: true }).count()) === 1, "Failure Atlas: a row opens its root causes");
  const exShown = await page.locator('a[href^="/consumers?focus="]').count();
  check(exShown === sorted[0].examples.length, `Failure Atlas: the open mode shows its ${sorted[0].examples.length} example reports`);
  const hashId = sorted[sorted.length - 1].id;
  await page.goto(BASE + "/failures#" + hashId, { waitUntil: "networkidle" });
  await page.waitForTimeout(400);
  check((await page.locator(`#fm-${hashId} button`).first().getAttribute("aria-expanded")) === "true", `Failure Atlas: /failures#${hashId} opens that mode`);

  const os = await (await fetch(BASE + "/api/opensource")).json();
  await page.goto(BASE + "/open-source", { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="oss-kpis"]', { timeout: 10000 });
  const osHero = (await page.locator('[data-testid="oss-kpis"] .viz-rise').first().textContent())?.trim();
  check(osHero === String(os.repos.length), `Open-Source Radar hero shows the projects (${osHero} vs ${os.repos.length})`);
  const PERM = /^(MIT|Apache|BSD|ISC|0BSD|Unlicense|CC0|Zlib|MPL)/i, COPY = /^(GPL|AGPL|LGPL|EUPL|SSPL|OSL)/i;
  const lc = (l) => (!l ? "unknown" : l === "NOASSERTION" || l === "Other" ? "other" : COPY.test(l) ? "copyleft" : PERM.test(l) ? "permissive" : "other");
  const repos = os.repos.filter((r) => r.attrs?.meta?.stars !== undefined);
  const licWant = ["permissive", "copyleft", "other", "unknown"].map((k) => repos.filter((r) => lc(r.attrs.meta.license) === k).length);
  const licBars = page.locator('[data-testid="oss-licence"] button');
  const licNums = (await licBars.locator(".num").allTextContents()).map((t) => Number(t.trim()));
  check(JSON.stringify(licNums) === JSON.stringify(licWant), `Open-Source Radar: licence bars count the projects per class (${licWant.join(", ")})`);
  const langWant = {};
  for (const r of repos) { const l = r.attrs.meta.language ?? "unknown"; langWant[l] = (langWant[l] ?? 0) + 1; }
  const langNums = (await page.locator('[data-testid="oss-language"] button .num').allTextContents()).map((t) => Number(t.trim()));
  check(langNums.reduce((a, b) => a + b, 0) === repos.length && langNums.length === Object.keys(langWant).length, `Open-Source Radar: language bars add up to the ${repos.length} projects with metadata`);
  const maintNums = (await page.locator('[data-testid="oss-maintenance"] button .num').allTextContents()).map((t) => Number(t.trim()));
  check(maintNums.reduce((a, b) => a + b, 0) === repos.length, `Open-Source Radar: maintenance bars add up to the ${repos.length} projects with metadata`);
  const rowsOf = async () => Number(((await page.getByTestId("oss-count").textContent()) ?? "").split(" of ")[0]);
  check((await rowsOf()) === os.repos.length, `Open-Source Radar lists all ${os.repos.length} projects before filtering`);
  await licBars.nth(3).click();
  check((await rowsOf()) === licWant[3] && (await page.locator('[data-testid="oss-table"] tbody tr').count()) === licWant[3], `Open-Source Radar: clicking "none detected" keeps exactly the ${licWant[3]} projects without a licence`);
  await licBars.nth(3).click();
  await page.locator('[data-testid="oss-language"] button').first().click();
  const topLang = Object.entries(langWant).filter(([k]) => k !== "unknown").sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0];
  check((await rowsOf()) === topLang[1], `Open-Source Radar: clicking ${topLang[0]} keeps its ${topLang[1]} projects`);

  const ar = await (await fetch(BASE + "/api/architecture")).json();
  const dd = await (await fetch(BASE + "/api/doddy")).json();
  const comps = dd.inventory?.architecture ?? [];
  await page.goto(BASE + "/architecture", { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="arch-kpis"]', { timeout: 10000 });
  const arHero = (await page.locator('[data-testid="arch-kpis"] .viz-rise').first().textContent())?.trim();
  check(arHero === String(ar.patterns.length), `Architecture hero shows the patterns (${arHero} vs ${ar.patterns.length})`);
  const areaWant = {};
  for (const p of ar.patterns) areaWant[p.area] = (areaWant[p.area] ?? 0) + 1;
  const areaBars = page.locator('[data-testid="arch-areas"] button');
  check((await areaBars.count()) === Object.keys(areaWant).length, `Architecture draws one bar per area (${Object.keys(areaWant).length})`);
  const topArea = Object.entries(areaWant).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0];
  check(((await areaBars.first().locator(".num").textContent()) ?? "").trim() === String(topArea[1]), `Architecture: the top area bar counts its ${topArea[1]} patterns`);
  await areaBars.first().click();
  check((await page.getByTestId("arch-count").textContent()) === `${topArea[1]} of ${ar.patterns.length} patterns`, `Architecture: clicking an area keeps its ${topArea[1]} patterns`);
  await page.getByRole("button", { name: "Clear filters" }).click();
  const compWant = comps.map((c) => ar.patterns.filter((p) => p.doddy_components.some((x) => x.id === c.id)).length);
  const compBars = page.locator('[data-testid="arch-components"] button');
  check((await compBars.count()) === comps.length, `Architecture draws one bar per DODDY component (${comps.length})`);
  const compNums = (await compBars.locator(".num").allTextContents()).map((t) => Number(t.trim()));
  check(JSON.stringify([...compNums].sort((a, b) => b - a)) === JSON.stringify([...compWant].sort((a, b) => b - a)), `Architecture: component bars count the patterns that reference each one (${[...compWant].sort((a, b) => b - a).slice(0, 5).join(", ")}, …)`);
  const unmapped = compWant.filter((n) => n === 0).length;
  check((await page.locator('[data-testid="arch-kpis"]').getByText(`${unmapped} with no pattern`).count()) === 1, `Architecture says ${unmapped} component(s) have no pattern`);
  await compBars.first().click();
  check((await page.getByTestId("arch-count").textContent()) === `${Math.max(...compWant)} of ${ar.patterns.length} patterns`, `Architecture: clicking the top component keeps its ${Math.max(...compWant)} patterns`);
  await page.getByRole("button", { name: "Clear filters" }).click();
  const fmWant = {};
  for (const p of ar.patterns) for (const f of new Set(p.failure_modes)) fmWant[f] = (fmWant[f] ?? 0) + 1;
  const fmBars = page.locator('[data-testid="arch-failure-modes"] button');
  const fmNums = (await fmBars.locator(".num").allTextContents()).map((t) => Number(t.trim()));
  check(fmNums.filter((n) => n > 0).reduce((a, b) => a + b, 0) === Object.values(fmWant).reduce((a, b) => a + b, 0), `Architecture: failure-mode bars add up to the ${Object.values(fmWant).reduce((a, b) => a + b, 0)} pattern-to-mode links`);
  await fmBars.first().click();
  check((await page.getByTestId("arch-count").textContent()) === `${Math.max(...Object.values(fmWant))} of ${ar.patterns.length} patterns`, `Architecture: clicking the top failure mode keeps its ${Math.max(...Object.values(fmWant))} patterns`);
}

// Memory Lab, Unit Economics, Benchmark Lab, Research Library: figures and bars must agree with the API
{
  const mem = await (await fetch(BASE + "/api/topics/memory")).json();
  await page.goto(BASE + "/memory-lab", { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="memory-kpis"]', { timeout: 10000 });
  const memHero = (await page.locator('[data-testid="memory-kpis"] .viz-rise').first().textContent())?.trim();
  check(memHero === String(mem.records.length), `Memory Lab hero shows the capability records (${memHero} vs ${mem.records.length})`);
  const stWant = {};
  for (const r of mem.records) stWant[r.status ?? "unknown"] = (stWant[r.status ?? "unknown"] ?? 0) + 1;
  const stNums = (await page.locator('[data-testid="memory-status"] button .num').allTextContents()).map((t) => Number(t.trim()));
  check(stNums.length === Object.keys(stWant).length && stNums.reduce((a, b) => a + b, 0) === mem.records.length, `Memory Lab: status bars add up to the ${mem.records.length} records`);
  const topSt = Object.entries(stWant).sort((a, b) => b[1] - a[1])[0];
  const stBtns = page.locator('[data-testid="memory-status"] button');
  let clicked = false;
  for (let i = 0; i < (await stBtns.count()); i++) {
    if (Number(((await stBtns.nth(i).locator(".num").textContent()) ?? "").trim()) === topSt[1]) { await stBtns.nth(i).click(); clicked = true; break; }
  }
  check(clicked && (await page.getByTestId("memory-count").textContent())?.startsWith(`${topSt[1]} of ${mem.records.length}`), `Memory Lab: clicking the biggest status keeps its ${topSt[1]} records`);
  const tracks = Object.entries(mem.paper_tracks ?? {});
  check((await page.locator('[data-testid="memory-tracks"] button').count()) === tracks.length, `Memory Lab draws one bar per paper track (${tracks.length})`);

  await page.goto(BASE + "/economics", { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="econ-kpis"]', { timeout: 10000 });
  const costRows = await page.locator('[data-testid="econ-cost"] li').count();
  check(costRows === 6, `Unit Economics lists revenue, four costs and the remainder (${costRows} rows)`);
  check((await page.locator('[data-testid="econ-sens"] svg[role="img"]').count()) === 2, "Unit Economics: price sensitivity draws margin and LTV/CAC (cost per task does not move with price)");
  await page.getByRole("button", { name: "Success rate" }).click();
  await page.waitForTimeout(300);
  check((await page.locator('[data-testid="econ-sens"] svg[role="img"]').count()) === 3, "Unit Economics: success-rate sensitivity adds cost per successful task");
  const heroBefore = (await page.locator('[data-testid="econ-kpis"] .viz-rise').first().textContent())?.trim();
  const priceBox = page.locator("label", { hasText: "Price" }).locator("input").first();
  await priceBox.fill("30");
  await page.waitForTimeout(300);
  const heroAfter = (await page.locator('[data-testid="econ-kpis"] .viz-rise').first().textContent())?.trim();
  check(heroBefore !== heroAfter, `Unit Economics: the hero follows the inputs (${heroBefore} → ${heroAfter})`);

  const bm = await (await fetch(BASE + "/api/benchmarks")).json();
  await page.goto(BASE + "/benchmarks", { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="bench-kpis"]', { timeout: 10000 });
  const bmHero = (await page.locator('[data-testid="bench-kpis"] .viz-rise').first().textContent())?.trim();
  check(bmHero === String(bm.leaderboards.length), `Benchmark Lab hero counts the evaluators (${bmHero} vs ${bm.leaderboards.length})`);
  const figNums = (await page.locator('[data-testid="bench-kpis"] .num').allTextContents()).map((t) => Number(t.trim()));
  check(JSON.stringify(figNums) === JSON.stringify(bm.leaderboards.map((l) => l.rows.length)), `Benchmark Lab: each evaluator keeps its own product count (${bm.leaderboards.map((l) => l.rows.length).join(", ")}), no total`);

  const lib = await (await fetch(BASE + "/api/library?size=40")).json();
  await page.goto(BASE + "/library", { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="library-kpis"]', { timeout: 10000 });
  const libHero = ((await page.locator('[data-testid="library-kpis"] .viz-rise').first().textContent()) ?? "").replace(/[^0-9]/g, "");
  check(libHero === String(lib.total), `Research Library hero shows the documents (${libHero} vs ${lib.total})`);
  const kindNums = (await page.locator('[data-testid="facet-kind"] button .num').allTextContents()).map((t) => Number(t.trim()));
  check(JSON.stringify(kindNums) === JSON.stringify(Object.values(lib.facets.kind).sort((a, b) => b - a)), `Research Library: kind bars show the facet counts (${kindNums.join(", ")})`);
  const kindBtn = page.locator('[data-testid="facet-kind"] button').nth(1);
  const kindWant = Number(((await kindBtn.locator(".num").textContent()) ?? "").trim());
  await kindBtn.click();
  await page.waitForTimeout(600);
  const heroFiltered = ((await page.locator('[data-testid="library-kpis"] .viz-rise').first().textContent()) ?? "").replace(/[^0-9]/g, "");
  check(heroFiltered === String(kindWant), `Research Library: picking a kind narrows the documents to its ${kindWant}`);
}

// Evaluation Lab, Engineering Proposals, DODDY Engineering: figures and bars must agree with the API
{
  const heroNum = async (testid) => ((await page.locator(`[data-testid="${testid}"] .viz-rise`).first().textContent()) ?? "").replace(/[^0-9]/g, "");
  const suites = await (await fetch(BASE + "/api/engineering/eval/suites")).json();
  await page.goto(BASE + "/eval-lab", { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="evallab-kpis"]', { timeout: 10000 });
  const taskSum = suites.suites.reduce((a, s) => a + s.tasks, 0);
  check((await heroNum("evallab-kpis")) === String(taskSum), `Evaluation Lab hero shows the catalogue's tasks (${taskSum})`);
  const runSum = suites.suites.reduce((a, s) => a + s.runs, 0);
  check((await page.locator('[data-testid="evallab-kpis"]').getByText(`${suites.suites.length}`, { exact: true }).count()) >= 1 && (runSum > 0 || (await page.locator('[data-testid="evallab-kpis"]').getByText("no metric values yet").count()) === 1), `Evaluation Lab: ${runSum} recorded runs, and it says so when there are none`);

  const props = await (await fetch(BASE + "/api/engineering/proposals?include_stale=true")).json();
  const liveWant = props.proposals.filter((p) => !p.stale).length;
  await page.goto(BASE + "/engineering", { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="proposal-kpis"]', { timeout: 10000 });
  check((await heroNum("proposal-kpis")) === String(liveWant), `Engineering Proposals hero shows the current proposals (${liveWant})`);
  const vBtns = page.locator('[data-testid="proposal-verdicts"] button');
  const vNums = (await vBtns.locator(".num").allTextContents()).map((t) => Number(t.trim()));
  check(vNums.length === props.verdicts.length && vNums.reduce((a, b) => a + b, 0) === liveWant, `Engineering Proposals: verdict bars add up to the ${liveWant} current proposals`);
  const topV = Math.max(...vNums);
  for (let i = 0; i < vNums.length; i++) if (vNums[i] === topV) { await vBtns.nth(i).click(); break; }
  await page.waitForTimeout(600);
  const rowCount = await page.locator("main ul.divide-y > li").count();
  check(rowCount === topV, `Engineering Proposals: picking the biggest verdict lists its ${topV} proposals (${rowCount})`);
  await vBtns.nth(vNums.indexOf(topV)).click();

  const dd = await (await fetch(BASE + "/api/doddy")).json();
  await page.goto(BASE + "/doddy", { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="doddy-kpis"]', { timeout: 10000 });
  const capN = dd.inventory.capabilities.length;
  check((await heroNum("doddy-kpis")) === String(capN), `DODDY Engineering hero shows the capabilities (${capN})`);
  check((await page.locator('[data-testid="repo-bars"] ul, [data-testid="repo-bars"] > div').count()) >= 3, "DODDY Engineering: three repo-snapshot bar charts are drawn");
  await page.getByRole("tab", { name: /Capabilities/ }).click();
  await page.waitForSelector('[data-testid="doddy-coverage"]', { timeout: 10000 });
  const covN = Object.keys(dd.coverage ?? {}).length;
  check((await page.locator('[data-testid="doddy-coverage"] li').count()) === covN, `DODDY Engineering: one coverage bar per domain (${covN})`);
  await page.getByRole("tab", { name: /Limitations/ }).click();
  await page.waitForSelector('[data-testid="risk-severity"]', { timeout: 10000 });
  const riskWant = [dd.inventory.limitations ?? [], dd.inventory.tech_debt ?? [], dd.inventory.reliability_risks ?? []].map((x) => x.length);
  const riskGot = (await page.locator('[data-testid="risk-severity"] li .num').allTextContents()).map((t) => Number(t.trim()));
  check(JSON.stringify(riskGot) === JSON.stringify(riskWant), `DODDY Engineering: risk totals match the inventory (${riskWant.join(", ")})`);
}

// Batch C: Command Centre, Research Operations, Predictions, Timeline and Product Detail must agree with the API
{
  const hn = async (id) => ((await page.locator(`[data-testid="${id}"] .viz-rise`).first().textContent()) ?? "").replace(/[^0-9]/g, "");
  const digits = (t) => Number((t ?? "").replace(/[^0-9]/g, ""));

  const ov = await (await fetch(BASE + "/api/overview")).json();
  await page.goto(BASE + "/", { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="cc-kpis"]', { timeout: 10000 });
  check((await hn("cc-kpis")) === String(ov.counts.products), `Command Centre hero shows the tracked products (${ov.counts.products})`);

  const rm = await (await fetch(BASE + "/api/research/metrics")).json();
  await page.goto(BASE + "/research-ops", { waitUntil: "networkidle" });
  await page.getByRole("tab", { name: "Metrics" }).click();
  await page.waitForSelector('[data-testid="ro-kpis"]', { timeout: 10000 });
  check((await hn("ro-kpis")) === String(rm.current?.research_runs ?? 0), `Research Ops › Metrics hero shows the research runs (${rm.current?.research_runs ?? 0})`);
  const eqRows = await page.locator('[data-testid="evidence-quality"] li').count();
  check(eqRows === rm.evidence_quality.length + 1, `Research Ops › Metrics: one evidence-quality row per source kind (${rm.evidence_quality.length})`);
  const catSum = (await page.locator('[data-testid="obs-categories"] ul li .num').allTextContents()).reduce((a, t) => a + digits(t), 0);
  check(catSum === Object.values(rm.categories).reduce((a, b) => a + b, 0), `Research Ops › Metrics: category counts add up to the current observations (${catSum})`);
  const histKeys = ["information_gain", "duplicate_rate", "mean_source_quality", "unsupported_claim_rate"];
  const histWant = rm.history.length > 1 ? histKeys.filter((k) => rm.history.filter((h) => typeof h.metrics?.[k] === "number").length >= 2).length : 0;
  const histGot = await page.locator('[data-testid="ro-history"] svg[role="img"]').count();
  check(histGot === histWant, `Research Ops › Metrics: one small chart per metric that has two or more runs (${histWant})`);

  await page.getByRole("tab", { name: "Provider yield" }).click();
  await page.waitForSelector('[data-testid="provider-yield"]', { timeout: 10000 });
  const prov = await (await fetch(BASE + "/api/research/providers")).json();
  check((await page.locator('[data-testid="provider-yield"] li').count()) === prov.items.length, `Research Ops › Provider yield: one bar per provider (${prov.items.length})`);

  await page.getByRole("tab", { name: "Monitors" }).click();
  await page.waitForSelector('[data-testid="monitor-kinds"]', { timeout: 10000 });
  const mon = await (await fetch(BASE + "/api/monitors")).json();
  const kindBtns = page.locator('[data-testid="monitor-kinds"] button');
  check((await kindBtns.count()) === mon.summary.length, `Research Ops › Monitors: one tile per monitor kind (${mon.summary.length})`);
  const pickKind = mon.summary.reduce((a, b) => (b.total < a.total ? b : a));
  const pickIdx = mon.summary.findIndex((x) => x.kind === pickKind.kind);
  await kindBtns.nth(pickIdx).click();
  await page.waitForTimeout(700);
  check((await page.locator("table.data tbody tr").count()) === pickKind.total, `Research Ops › Monitors: picking "${pickKind.kind}" lists its ${pickKind.total} monitors`);
  await kindBtns.nth(pickIdx).click();

  const fc = await (await fetch(BASE + "/api/forecasts")).json();
  await page.goto(BASE + "/evolution", { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="tl-kpis"]', { timeout: 10000 });
  const ev = await (await fetch(BASE + "/api/evolution")).json();
  check((await hn("tl-kpis")) === String(ev.timeline.length), `Product Evolution › Timeline hero shows the dated events (${ev.timeline.length})`);
  await page.getByRole("tab", { name: "Predictions" }).click();
  await page.waitForSelector('[data-testid="pred-kpis"]', { timeout: 10000 });
  check((await hn("pred-kpis")) === String(fc.items.length), `Predictions hero shows the logged predictions (${fc.items.length})`);
  // the calibration card only exists once something has resolved; before that it must not be drawn at all (nothing to compare)
  const calWant = fc.resolved > 0 ? fc.calibration.length : 0;
  check((await page.locator('[data-testid="pred-calibration"] li').count()) === calWant, `Predictions: ${calWant ? `one calibration row per bin (${calWant})` : "no calibration chart before any prediction has resolved"}`);

  const slug = profileUrl.split("/competitors/")[1];
  const pd = await (await fetch(BASE + `/api/products/${slug}`)).json();
  const capN = pd.current.filter((o) => o.attribute.startsWith("capability:")).length;
  await page.goto(profileUrl, { waitUntil: "networkidle" });
  await page.waitForSelector('[data-testid="product-kpis"]', { timeout: 10000 });
  check((await hn("product-kpis")) === String(capN), `Product Detail hero shows the capability records (${capN})`);
}

// theme toggle persists
const before = await page.evaluate(() => document.documentElement.dataset.theme);
await page.getByRole("button", { name: /theme/i }).first().click();
const after = await page.evaluate(() => document.documentElement.dataset.theme);
check(before !== after, `theme toggles (${before} → ${after})`);

// findings whose cited claim changed are flagged, not silently shown as current
await page.goto(BASE + "/research-ops", { waitUntil: "networkidle" });
await page.getByRole("tab", { name: "Findings" }).click();
await page.waitForTimeout(600);
const staleApi = await page.evaluate(async () => (await (await fetch("/api/findings")).json()).filter((f) => f.stale_reason).length);
const staleUi = await page.getByText("stale citation").count();
check(staleApi === 0 || staleUi > 0, `stale findings are badged (${staleUi} badge(s), ${staleApi} stale in API)`);

// model status: the sidebar and Research Operations say whether the model works and, if not, why.
// The real backend here has no key, so that state is the real one; the other states are served by the browser
// (the backend side of each state is pinned by pytest) to check the page words and the failure reason.
await page.goto(BASE + "/", { waitUntil: "networkidle" });
const realModel = await page.evaluate(async () => (await (await fetch("/api/model/status")).json()).state);
check(await page.getByText("Model: off (no key)").first().isVisible().catch(() => false) === (realModel === "no_key"),
  `sidebar shows the real model state (${realModel})`);
const ms = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const failing = { state: "failing", configured: true, message: "The last model call failed: HTTP 401 authentication_error: invalid x-api-key.",
  budget: { daily_usd: 5, spent_today_usd: 0.12, remaining_usd: 4.88 }, last_success_at: null, routing: {},
  last_call: { created_at: new Date().toISOString(), purpose: "chat", model: "claude-sonnet-5-5", ok: 0, error: "HTTP 401 authentication_error: invalid x-api-key" },
  last_error: { created_at: new Date().toISOString(), purpose: "chat", model: "claude-sonnet-5-5", error: "HTTP 401 authentication_error: invalid x-api-key" },
  last_24h: { calls: 3, ok: 0, failed: 3, cache_hits: 1, cost_usd: 0 } };
await ms.route("**/api/model/status", (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(failing) }));
await ms.route("**/api/research/metrics", async (r) => { const resp = await r.fetch(); const j = await resp.json(); j.llm = { ...j.llm, status: failing }; await r.fulfill({ response: resp, json: j }); });
await ms.goto(BASE + "/research-ops", { waitUntil: "networkidle" });
const side = ms.getByRole("link", { name: /Model: last call failed/ });
check(await side.isVisible().catch(() => false), "sidebar says the last model call failed");
check((await side.getAttribute("title"))?.includes("authentication_error"), "sidebar tooltip carries the reason");
await ms.getByRole("tab", { name: "Metrics" }).click();
await ms.waitForTimeout(600);
check(await ms.getByText(/The last model call failed: HTTP 401 authentication_error/).first().isVisible().catch(() => false), "Research Operations shows the failure and its reason");
check(await ms.getByText("Last success").first().isVisible().catch(() => false), "Research Operations shows when the model last worked (never, here)");
await ms.close();

// a deployment with DOS_API_TOKEN answers 401: the app asks for the token instead of showing broken pages
const t = await browser.newPage();
await t.route("**/api/products**", (r) => r.fulfill({ status: 401, contentType: "application/json", body: '{"detail":"this deployment requires an access token"}' }));
await t.goto(BASE + "/competitors", { waitUntil: "networkidle" });
const dlg = t.getByRole("dialog", { name: "Access token required" });
check(await dlg.isVisible().catch(() => false), "401 opens the access-token dialog");
await dlg.getByLabel("Token").fill("test-token");
await dlg.getByRole("button", { name: "Save token" }).click();
const saved = await t.evaluate(() => localStorage.getItem("dos-token"));
check(saved === "test-token", "token is saved to this browser and sent as a bearer token");
await t.evaluate(() => localStorage.removeItem("dos-token"));
await t.close();

// mobile layout
const m = await browser.newPage({ viewport: { width: 390, height: 844 } });
// /open-source and /memory-lab hold tables with bookmark buttons: their hidden labels once made the whole page scroll sideways
for (const r of ["/", "/open-source", "/memory-lab", "/failures", "/architecture", "/economics", "/benchmarks", "/library", "/eval-lab", "/engineering", "/doddy", "/strategy", "/research-ops", "/evolution", "/opportunities", "/consumers", "/competitors/openclaw"]) {
  await m.goto(BASE + r, { waitUntil: "networkidle" });
  const overflow = await m.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  check(overflow <= 2, `no horizontal overflow on mobile at ${r} (${overflow}px)`);
}

await browser.close();
console.log(failures.length ? `\n${failures.length} FAILED` : "\nall e2e checks passed");
process.exit(failures.length ? 1 : 0);
