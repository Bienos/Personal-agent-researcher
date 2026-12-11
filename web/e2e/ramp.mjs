// Checks the heat ramp (--h1..--hN and their label inks) in web/src/index.css, in both themes. No browser needed.
// Usage: node e2e/ramp.mjs   (exit code 1 on any failure)
// It pins what was validated on 2026-12-11 with the dataviz skill's `validate_palette.js --ordinal` (monotone lightness,
// adjacent ΔL >= 0.06 in OKLCH, lightest step >= 2:1 on the surface, one hue) plus APCA for the cell labels. The same
// rules are re-checked here with WCAG relative luminance only, so a colour edit that breaks them is caught without the skill.
import { readFileSync } from "node:fs";

const css = readFileSync(new URL("../src/index.css", import.meta.url), "utf8");
const block = (sel) => { const i = css.indexOf(sel); return css.slice(i, css.indexOf("}", i)); };
const tokens = (b) => Object.fromEntries([...b.matchAll(/--([a-z0-9-]+):\s*(#[0-9a-fA-F]{6})/g)].map((m) => [m[1], m[2].toLowerCase()]));
const themes = { light: tokens(block(":root, [data-theme=light]")), dark: tokens(block("\n[data-theme=dark] {")) };

const lin = (c) => { const v = c / 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
const lum = (h) => { const n = parseInt(h.slice(1), 16); return 0.2126 * lin(n >> 16) + 0.7152 * lin((n >> 8) & 255) + 0.0722 * lin(n & 255); };
const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };

let bad = 0;
const check = (ok, msg) => { if (!ok) bad++; console.log(`${ok ? "✓" : "✗"} ${msg}`); };

for (const [name, t] of Object.entries(themes)) {
  const steps = Object.keys(t).filter((k) => /^h\d+$/.test(k)).sort((a, b) => Number(a.slice(1)) - Number(b.slice(1)));
  check(steps.length === 5, `${name}: the ramp has five steps (${steps.join(", ")})`);
  const L = steps.map((k) => lum(t[k]));
  // the ramp must run one way: dark theme goes dark to light (low bins sit near the surface and brighten), light theme goes light to dark
  const dir = name === "dark" ? 1 : -1;
  check(L.every((v, i) => i === 0 || dir * (v - L[i - 1]) > 0.02), `${name}: lightness is monotone ${dir > 0 ? "upward" : "downward"} with visible gaps between steps`);
  const surface = t.panel;
  check(contrast(t.h1, surface) >= 2.0, `${name}: the first step (one event) is ≥ 2:1 on the surface (${contrast(t.h1, surface).toFixed(2)}:1)`);
  check(contrast(t.h1, t["viz-empty"]) >= 1.5, `${name}: the first step is clearly different from an empty cell (${contrast(t.h1, t["viz-empty"]).toFixed(2)}:1)`);
  for (const k of steps) check(contrast(t[`${k}-ink`], t[k]) >= 3.4, `${name}: the label on ${k} reads (${contrast(t[`${k}-ink`], t[k]).toFixed(2)}:1)`);
  check(!("h6" in t), `${name}: no leftover sixth step`);
}
if (bad) { console.log(`\n${bad} ramp check(s) failed`); process.exit(1); }
console.log("\nheat ramp checks passed");
