// Builds what each library item looks like to a viewer, for visual search (catalog/visuals.ts):
// one still per usable item through the real HyperFrames runtime, on a LIGHT theme, then
//   - a CLIP image vector (the AI service's /clip/embed), so a beat's pictured idea can match what items show;
//   - its mean brightness: an item that still paints a dark page on a light theme is marked darkOnly
//     (left out of light designs, where it would sit as a black box on a white page).
// Writes <cache>/item-looks.json. Needs the AI service running (aiUrl in Settings).
//   npx tsx scripts/item-looks.mts [parallel=4]
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import { Project, Scene } from "../src/backend/model.js";
import { buildSceneDoc } from "../src/backend/render/compose.js";
import { fitsAspect, registryIncluder, usableItems } from "../src/backend/catalog/registry.js";
import { snapshot } from "../src/backend/render/hyperframes.js";
import { ai } from "../src/backend/ai.js";
import { LOOKS_FILE, type ItemLook } from "../src/backend/catalog/candidates.js";

const FFMPEG: string = createRequire(import.meta.url)("ffmpeg-static");
const parallel = Number(process.argv[2] ?? 4);
const DARK_LUMA = 105; // mean brightness (0-255) under which a frame on the light theme is the item's own dark page
// Only items that take content are ever offered (the rest show their own fixed demo words).
const items = usableItems().filter((it) => fitsAspect(it, 1920, 1080) && it.vars.some((v) => v.role === "content"));
const p = Project.parse({
  id: "itemlooks", name: "item looks", createdAt: 0, updatedAt: 0, aspect: "16:9",
  brief: { product: "Item looks", description: "library item stills", features: [], audience: "all", tone: "clear", durationSec: 10, voiceover: false },
  // A light page (the swiss preset's palette): items that honour the theme tokens render light.
  theme: { background: "#f6f1f2", surface: "#ffffff", text: "#1d1517", muted: "#5e4f53", primary: "#c8103e", accent: "#541a28", glow: 0.28, look: "clean", design: "swiss", mode: "light" },
  scenes: items.map((it, i) => Scene.parse({ id: `s${i}`, purpose: "point", message: it.name, block: "hf", props: { item: it.name, values: {} }, duration: Math.min(5, Math.max(2.5, (it.duration ?? 4) * 0.9)) })),
});
const work = fs.mkdtempSync(path.join(os.tmpdir(), "item-looks-"));
const stills: Record<string, string> = {};
let next = 0;
let done = 0;
const t0 = Date.now();
async function one(i: number) {
  const it = items[i];
  const dir = path.join(work, `doc-${i}`);
  fs.mkdirSync(dir, { recursive: true });
  const lib = registryIncluder();
  fs.writeFileSync(path.join(dir, "index.html"), buildSceneDoc(p, i, { fps: 30, transitionSec: 0, include: lib.include, assetUrl: () => null }));
  lib.copyTo(dir);
  try {
    const [f] = await snapshot(dir, [p.scenes[i].duration * 0.62], path.join(work, `frames-${i}`));
    stills[it.name] = f;
  } catch (e) {
    console.log(`no still for ${it.name}: ${(e as Error).message.slice(0, 160)}`);
  }
  if (++done % 20 === 0) console.log(`${done}/${items.length} stills (${Math.round((Date.now() - t0) / 1000)}s)`);
}
await Promise.all(Array.from({ length: parallel }, async () => {
  while (next < items.length) await one(next++);
}));
// Brightness: the frame scaled to one gray pixel.
const luma = (f: string) => execFileSync(FFMPEG, ["-loglevel", "error", "-i", f, "-vf", "scale=1:1:flags=area,format=gray", "-f", "rawvideo", "-"])[0];
const names = Object.keys(stills);
const looks: Record<string, ItemLook> = fs.existsSync(LOOKS_FILE) ? JSON.parse(fs.readFileSync(LOOKS_FILE, "utf8")) : {};
for (let i = 0; i < names.length; i += 24) {
  const batch = names.slice(i, i + 24);
  const { images } = await ai.clipEmbed([], batch.map((n) => stills[n]));
  batch.forEach((n, k) => {
    const l = luma(stills[n]);
    looks[n] = { v: images[k].map((x) => Math.round(x * 1e5) / 1e5), luma: l, darkOnly: l < DARK_LUMA };
  });
}
fs.mkdirSync(path.dirname(LOOKS_FILE), { recursive: true });
fs.writeFileSync(LOOKS_FILE, JSON.stringify(looks));
const dark = names.filter((n) => looks[n].darkOnly).length;
console.log(`done: ${names.length}/${items.length} items, ${dark} dark-only, in ${Math.round((Date.now() - t0) / 1000)}s -> ${LOOKS_FILE}`);
// Keep the stills for inspection (contact sheets); the temp folder is this script's own.
console.log(`stills in ${work}`);
