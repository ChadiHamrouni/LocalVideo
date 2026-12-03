/**
 * Every theme a video can get must read: for each mood color x design preset (the palettes the AI service builds,
 * sidecar/ai/context/designs.py) and a sweep of hues on light and dark pages, the colors words are drawn in (text,
 * muted, primary/accent ink, text on brand fills) are checked against the page, the cards and the glow's peak, by WCAG contrast.
 *   npm run test:contrast
 */
import { execFileSync } from "node:child_process";
import path from "node:path";
import { contrast, over, themeInks } from "../src/backend/render/contrast.js";

const ROOT = path.resolve(import.meta.dirname, "..");
type Theme = { background: string; surface: string; text: string; muted: string; primary: string; accent: string; mode: string };

const py = `
import json
from ai.context.colors import COLOR_PRESETS, theme_from_color
from ai.context.designs import DESIGNS
out = []
for c in COLOR_PRESETS:
    for d in DESIGNS:
        t = theme_from_color(c, d)
        if t: out.append({"name": f"{c}/{d}", **t})
print(json.dumps(out))
`;
const palettes: Array<Theme & { name: string }> = JSON.parse(
  execFileSync("uv", ["run", "--quiet", "python", "-c", py], { cwd: path.join(ROOT, "sidecar"), encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }),
);

// A sweep the presets may not cover: every 15 degrees of hue, vivid and pale, on a light and a dark page.
const hsl = (h: number, s: number, l: number) => {
  const a = s * Math.min(l, 1 - l);
  const f = (n: number) => { const k = (n + h / 30) % 12; return l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1)); };
  return `#${[f(0), f(8), f(4)].map((x) => Math.round(x * 255).toString(16).padStart(2, "0")).join("")}`;
};
for (let h = 0; h < 360; h += 15)
  for (const [s, l] of [[0.95, 0.55], [0.6, 0.75]] as const) {
    palettes.push({ name: `sweep ${h}/${s}/${l} light`, mode: "light", background: hsl(h, 0.35, 0.955), surface: "#ffffff", text: hsl(h, 0.25, 0.09), muted: hsl(h, 0.12, 0.36), primary: hsl(h, s, l), accent: hsl((h + 180) % 360, s, l) });
    palettes.push({ name: `sweep ${h}/${s}/${l} dark`, mode: "dark", background: hsl(h, 0.45, 0.05), surface: hsl(h, 0.25, 0.11), text: "#f5f7fa", muted: hsl(h, 0.12, 0.74), primary: hsl(h, s, 0.3), accent: hsl((h + 180) % 360, s, 0.3) });
  }

const GLOW = 0.55; // the default glow (model.ts); presets ask for less
const glows: number[] = [];
let fails = 0;
let worst = { ratio: 99, what: "" };
for (const t of palettes) {
  const k = themeInks(t, GLOW);
  glows.push(k.glow);
  const peaks = [over(t.background, t.primary, k.glow), over(t.background, t.accent, k.glow * 0.45)];
  const checks: Array<[string, string, string[], number]> = [
    ["text", k.text, [t.background, t.surface, ...peaks], 7],
    ["muted", k.muted, [t.background, t.surface, ...peaks], 4.5],
    ["primary ink", k.primaryInk, [t.background, t.surface, ...peaks], 4.5],
    ["accent ink", k.accentInk, [t.background, t.surface, ...peaks], 4.5],
    ["on primary", k.onPrimary, [t.primary], 3],
    ["on accent", k.onAccent, [t.accent], 3],
  ];
  for (const [what, color, backs, min] of checks)
    for (const b of backs) {
      const r = contrast(color, b);
      if (r < worst.ratio) worst = { ratio: r, what: `${t.name} ${what} ${color} on ${b}` };
      if (r < min - 0.01) {
        fails++;
        console.log(`FAIL ${t.name}: ${what} ${color} on ${b} = ${r.toFixed(2)}:1 (needs ${min})`);
      }
    }
}
console.log(`${palettes.length} palettes, ${fails} failing pairs; weakest ${worst.ratio.toFixed(2)}:1 (${worst.what})`);
glows.sort((a, b) => a - b);
console.log(`glow ${GLOW} kept as is in ${glows.filter((g) => g >= GLOW).length}; dimmed to median ${glows[Math.floor(glows.length / 2)]}, lowest ${glows[0]}`);
process.exit(fails ? 1 : 0);
