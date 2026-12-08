// Browser end-to-end smoke test against the FastAPI-served build.
// Usage: BASE=http://127.0.0.1:8000 node e2e/smoke.mjs   (exit code 1 on any failure)
import { createRequire } from "module";
const { chromium } = createRequire(import.meta.url)("playwright"); // globally installed in CI/dev images

const BASE = process.env.BASE ?? "http://127.0.0.1:8000";
const ROUTES = ["/", "/market", "/competitors", "/capabilities", "/evolution", "/consumers", "/architecture", "/memory-lab",
  "/failures", "/library", "/open-source", "/benchmarks", "/graph", "/opportunities", "/doddy", "/strategy", "/economics",
  "/research-ops", "/bookmarks"];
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
await page.goto(BASE + "/capabilities", { waitUntil: "networkidle" });
await page.locator("table.data tbody td button").first().click();
await page.waitForTimeout(800);
check(await page.getByRole("dialog").count() > 0, "capability cell opens the evidence drawer");
await page.keyboard.press("Escape");

// global search (⌘K)
await page.goto(BASE + "/", { waitUntil: "networkidle" });
await page.keyboard.press("Control+k");
await page.keyboard.type("memory");
await page.waitForTimeout(1500);
check(await page.locator('[role="option"]').count() > 0, "⌘K search returns results for 'memory'");
await page.keyboard.press("Escape");

// chat (⌘J)
await page.keyboard.press("Control+j");
const box = page.getByLabel("Question");
await box.fill("What are users complaining about?");
await box.press("Enter");
await page.waitForTimeout(2500);
check((await page.locator("aside a[href^='http']").count()) > 0, "chat answer shows source citations");
await page.keyboard.press("Escape");
check((await page.locator('aside[aria-label="Ask the intelligence base"]').count()) === 0, "Escape closes the chat panel");

// theme toggle persists
const before = await page.evaluate(() => document.documentElement.dataset.theme);
await page.getByRole("button", { name: /theme/i }).first().click();
const after = await page.evaluate(() => document.documentElement.dataset.theme);
check(before !== after, `theme toggles (${before} → ${after})`);

// mobile layout
const m = await browser.newPage({ viewport: { width: 390, height: 844 } });
await m.goto(BASE + "/", { waitUntil: "networkidle" });
const overflow = await m.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
check(overflow <= 2, `no horizontal overflow on mobile (${overflow}px)`);

await browser.close();
console.log(failures.length ? `\n${failures.length} FAILED` : "\nall e2e checks passed");
process.exit(failures.length ? 1 : 0);
