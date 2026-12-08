// Write flows: save an economics scenario and track an experiment in the decision journal, then reload and check
// that both persisted. They write, so they never run against the live store: this script copies it (SQLite online
// backup, safe while the live server runs), serves the copy on its own port and deletes it afterwards.
// Usage: node e2e/flows.mjs   (needs a built web/dist and server/.venv; exit code 1 on any failure)
//   DOS_DB_PATH  store to copy (default data/intel.db)     FLOWS_PORT  port for the throwaway server (default 8010)
import { createRequire } from "module";
import { execFileSync, spawn } from "child_process";
import { mkdtempSync, rmSync } from "fs";
import { tmpdir } from "os";
import path from "path";
import { fileURLToPath } from "url";

const { chromium } = createRequire(import.meta.url)("playwright");
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const PY = path.join(ROOT, "server/.venv/bin/python");
const SRC = process.env.DOS_DB_PATH ?? path.join(ROOT, "data/intel.db");
const PORT = process.env.FLOWS_PORT ?? "8010";
const BASE = `http://127.0.0.1:${PORT}`;

const failures = [];
const check = (ok, msg) => { if (!ok) failures.push(msg); console.log(`${ok ? "✓" : "✗"} ${msg}`); };

const dir = mkdtempSync(path.join(tmpdir(), "dos-flows-"));
const db = path.join(dir, "intel.db");
execFileSync(PY, ["-c", "import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); s.backup(d); d.close(); s.close()", SRC, db]);
const env = { ...process.env, DOS_DB_PATH: db, PORT, DOS_HOST: "127.0.0.1" };
delete env.DOS_API_TOKEN; // loopback writes need no token; the copy is never exposed
const server = spawn(PY, ["-m", "doddy_os", "serve"], { cwd: path.join(ROOT, "server"), env, stdio: ["ignore", "ignore", "pipe"] });
let serverErr = "";
server.stderr.on("data", (d) => { serverErr = (serverErr + d).slice(-2000); });

let browser;
try {
  let up = false;
  for (let i = 0; i < 60 && !up; i++) {
    up = await fetch(BASE + "/api/health").then((r) => r.ok).catch(() => false);
    if (!up) await new Promise((r) => setTimeout(r, 500));
  }
  if (!up) throw new Error(`throwaway server did not start on ${BASE}: ${serverErr}`);

  browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const stamp = Date.now().toString(36);

  // ---------------------------------------------------------------- scenario: save, reload, load, delete
  const name = `flow scenario ${stamp}`;
  await page.goto(BASE + "/economics", { waitUntil: "networkidle" });
  const price = page.locator("label").filter({ hasText: /^Price \(/ }).locator('input[type="number"]');
  await price.fill("23.5");
  await page.getByLabel("View name").fill(name);
  await page.getByRole("button", { name: "Save" }).click();
  const saved = page.locator('select[aria-label="Load saved view"] option', { hasText: name });
  await saved.waitFor({ state: "attached", timeout: 10000 });
  await page.reload({ waitUntil: "networkidle" });
  check(await saved.count() === 1, "a saved scenario is still listed after a reload");
  await page.getByRole("button", { name: "Defaults" }).click();
  const reset = await price.inputValue();
  await page.locator('select[aria-label="Load saved view"]').selectOption({ label: name });
  check(reset !== "23.5" && await price.inputValue() === "23.5", `loading the scenario restores its inputs (price ${reset} → ${await price.inputValue()})`);
  await page.getByRole("button", { name: `Delete saved view ${name}` }).click();
  await saved.waitFor({ state: "detached", timeout: 10000 }).catch(() => {});
  await page.reload({ waitUntil: "networkidle" });
  check(await saved.count() === 0, "a deleted scenario is gone after a reload");

  // ---------------------------------------------------------------- experiment: track, reload, edit, reload
  await page.goto(BASE + "/strategy", { waitUntil: "networkidle" });
  const track = page.locator('[data-testid="track-experiment"]').first();
  const tracked = await track.waitFor({ timeout: 15000 }).then(() => true).catch(() => false);
  check(tracked, "strategic question 10 offers to track a proposed experiment");
  if (tracked) {
    await track.click();
    const dialog = page.locator('[role="dialog"]');
    const titleBox = dialog.getByLabel("Title *");
    const title = await titleBox.inputValue();
    check(title.startsWith("Experiment: "), "tracking opens a prefilled decision for the experiment");
    await dialog.getByLabel("Success criteria").fill("At least 7 of 10 tasks completed and trusted");
    await dialog.getByLabel("Review date").fill("2027-01-15");
    await dialog.getByRole("button", { name: "Create decision" }).click();
    await dialog.waitFor({ state: "detached", timeout: 10000 }).catch(() => {});
    await page.reload({ waitUntil: "networkidle" });
    await page.getByRole("tab", { name: "Decision journal" }).click();
    const card = page.locator("section").filter({ has: page.locator("h2", { hasText: title }) }).last();
    const found = await card.waitFor({ timeout: 10000 }).then(() => true).catch(() => false);
    check(found && /review 1[45] Jan 2027|review 2027-01-1[45]|review Jan 1[45], 2027/.test(await card.innerText()),
      "the tracked experiment is in the journal after a reload, with its review date");
    if (found) {
      await card.getByRole("button", { name: "Edit" }).first().click();
      const edit = page.locator('[role="dialog"]');
      await edit.getByLabel("Status").selectOption("accepted");
      await edit.getByRole("button", { name: "Save changes" }).click();
      await edit.waitFor({ state: "detached", timeout: 10000 }).catch(() => {});
      await page.reload({ waitUntil: "networkidle" });
      await page.getByRole("tab", { name: "Decision journal" }).click();
      await card.waitFor({ timeout: 10000 });
      check(/accepted/.test(await card.locator("h2").innerText()), "the journal shows the new status after a reload");
      const api = await (await page.request.get(BASE + "/api/decisions")).json();
      const row = api.find((d) => d.title === title);
      check(row?.status === "accepted" && row?.success_criteria?.startsWith("At least 7"), "an edited status and success criteria persist");
    }
  }
  const bad = await page.request.post(BASE + "/api/decisions", { data: { title: "Experiment: bad status", status: "maybe" } });
  check(bad.status() === 400, `a decision with an unknown status is refused (HTTP ${bad.status()})`);
  check(errors.length === 0, `no page errors during the flows${errors.length ? ": " + errors.join(" | ") : ""}`);
} catch (e) {
  check(false, `flows crashed: ${e.message}`);
} finally {
  await browser?.close();
  server.kill();
  rmSync(dir, { recursive: true, force: true });
}
console.log(failures.length ? `\n${failures.length} flow check(s) failed` : "\nall flow checks passed");
process.exit(failures.length ? 1 : 0);
