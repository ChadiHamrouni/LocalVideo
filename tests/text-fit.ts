/**
 * Text-fit stress test: every built-in template x every design x every aspect, filled with worst-case text (every
 * string at its maximum length, made of long words), checked by the layout check (render/geometry.ts: every word's
 * box at every 0.1 s, camera and entrances included). Passing means no text leaves the frame or its box, ever.
 *
 *   npm run test:text-fit                  # everything (~600 pages, one Chrome)
 *   npm run test:text-fit -- --quick       # 16:9 only
 *   npm run test:text-fit -- --nofit       # with the page's text fit off: proves the check catches overflow
 *   npm run test:text-fit -- --contrast    # also checks every text against what is behind it (WCAG contrast)
 *   npm run test:text-fit -- --only=type   # one template
 */
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import sharp from "sharp";
import { z } from "zod";
import { BLOCKS, type BlockDef } from "../src/backend/catalog/blocks.js";
import { ASPECT_SIZE, Project, type Aspect } from "../src/backend/model.js";
import { buildSceneDoc } from "../src/backend/render/compose.js";
import { DESIGNS } from "../src/backend/render/design.js";
import { checkTextLayout, describeLayout } from "../src/backend/render/geometry.js";

const args = process.argv.slice(2);
const quick = args.includes("--quick");
const noFit = args.includes("--nofit");
const only = args.find((a) => a.startsWith("--only="))?.slice(7);

// Two worst cases. "long": every field at its maximum length in long words (templates size long text down, so
// this tests wrapping). "short": one or two short words of wide letters, which templates set huge ("ORBIT LOCKS",
// "MOMENTUM" overflowed exactly like this).
const PROFILES = {
  long: ["Responsibilities", "Synchronization", "Transformation", "Extraordinary", "Accountability", "Infrastructure", "Visualization"],
  short: ["MOMENTUM", "WORKFLOW", "MAXIMUM", "WOMBAT", "MEMORY"],
} as const;
type Profile = keyof typeof PROFILES;
let profile: Profile = "long";
let wordAt = 0;
function text(max: number): string {
  if (profile === "short") max = Math.min(max, 17);
  let out = "";
  for (;;) {
    const w = PROFILES[profile][wordAt++ % PROFILES[profile].length];
    const next = out ? `${out} ${w}` : w;
    if (next.length > max) return out || w.slice(0, max);
    out = next;
  }
}

type JS = { type?: string | string[]; enum?: unknown[]; maxLength?: number; minLength?: number; minimum?: number; maximum?: number; items?: JS; minItems?: number; maxItems?: number; properties?: Record<string, JS>; anyOf?: JS[]; default?: unknown };

/** Worst-case props from a template's JSON Schema. Enum fields take the `pick`-th value, so runs cycle through them. */
function worst(s: JS, key: string, pick: number): unknown {
  if (s.anyOf?.length) return worst(s.anyOf.find((x) => x.type !== "null") ?? s.anyOf[0], key, pick);
  if (s.enum) return s.enum[pick % s.enum.length];
  const t = Array.isArray(s.type) ? s.type.find((x) => x !== "null") : s.type;
  if (/^assets?\d*$/.test(key)) return t === "array" ? ["img1", "img1", "img1"] : "img1";
  if (t === "string") return text(Math.min(s.maxLength ?? 60, 120));
  if (t === "number" || t === "integer") return s.maximum ?? 999999;
  if (t === "boolean") return true;
  if (t === "array") {
    const n = Math.max(s.minItems ?? 1, Math.min(s.maxItems ?? 4, 6));
    return Array.from({ length: n }, (_, i) => worst(s.items ?? {}, key, pick + i));
  }
  if (t === "object" || s.properties) {
    return Object.fromEntries(Object.entries(s.properties ?? {}).map(([k, v]) => [k, worst(v, k, pick)]));
  }
  return s.default ?? "";
}

// Icons (~2,000 names) don't change how text is sized: they don't add variants.
const enumCount = (s: JS): number =>
  Math.max(
    s.enum?.length ?? 1,
    ...Object.entries(s.properties ?? {}).filter(([k]) => k !== "icon").map(([, v]) => enumCount(v)),
    ...(s.items ? [enumCount(s.items)] : []),
    ...(s.anyOf ?? []).map(enumCount),
  );

const root = path.join(os.tmpdir(), "localreel-text-fit");
fs.rmSync(root, { recursive: true, force: true });
fs.mkdirSync(root, { recursive: true });
const image = await sharp({ create: { width: 1600, height: 1000, channels: 3, background: "#3a4a5a" } }).png().toBuffer();

const templates = BLOCKS.filter((b) => !b.internal && (!only || b.id === only));
const designs = ["", ...Object.keys(DESIGNS)];
const aspects: Aspect[] = quick ? ["16:9"] : ["16:9", "9:16", "1:1"];
const cases: Array<{ id: string; file: string; length: number }> = [];

for (const b of templates as BlockDef[]) {
  const schema = z.toJSONSchema(b.schema, { target: "draft-7", io: "input", unrepresentable: "any" }) as JS;
  // Every enum value (styles, layouts, cameras) with every design: a style's sizing meets each design's typeface.
  const variants = Math.max(1, enumCount(schema));
  for (const aspect of aspects) {
    for (let v = 0; v < variants * designs.length * 2; v++) {
      profile = v % 2 ? "short" : "long";
      const design = designs[Math.floor(v / 2 / variants) % designs.length];
      let props = worst(schema, "", (v >> 1) % variants) as Record<string, unknown>;
      props = (b.repair?.(props) as Record<string, unknown>) ?? props;
      const duration = Math.max(3.5, Number(b.minDuration(props)) || 0);
      const project = Project.parse({
        id: "textfit",
        name: "text fit",
        createdAt: 0,
        updatedAt: 0,
        aspect,
        brief: { product: "Text fit", description: "stress test" },
        theme: { design, mode: "dark", look: "cinematic" },
        assets: [{ id: "img1", file: "asset.png", kind: "image", width: 1600, height: 1000 }],
        scenes: [{ id: "s1", purpose: "test", message: "", block: b.id, props, duration }],
      });
      const id = `${b.id}|${design || "classic"}|${aspect}|${profile}|v${(v >> 1) % variants}`;
      const dir = path.join(root, id.replace(/[|:]/g, "_"));
      fs.mkdirSync(dir, { recursive: true });
      fs.writeFileSync(path.join(dir, "asset.png"), image);
      const html = buildSceneDoc(project, 0, { fps: 30, transitionSec: 0, assetUrl: (a) => (a === "img1" ? "asset.png" : null) });
      fs.writeFileSync(path.join(dir, "index.html"), html);
      cases.push({ id, file: path.join(dir, "index.html"), length: duration });
    }
  }
}

console.log(`${cases.length} pages: ${templates.length} templates x ${designs.length} designs x ${aspects.length} aspects x 2 text profiles${noFit ? " (text fit OFF)" : ""}`);
const t0 = Date.now();
const errors: string[] = [];
const res = await checkTextLayout(cases, {
  noFit,
  contrast: process.argv.includes("--contrast"),
  onDone: (d, n) => d % 25 === 0 && process.stdout.write(`  ${d}/${n}\n`),
  onError: (id, m) => errors.push(`${id}: ${m}`),
});
const failed = cases.filter((c) => (res.get(c.id) ?? []).length);
for (const c of failed) console.log(`FAIL ${c.id}: ${res.get(c.id)!.map(describeLayout).join(" | ")}`);
for (const e of errors) console.log(`ERROR ${e}`);
const byTemplate = new Map<string, number>();
for (const c of failed) byTemplate.set(c.id.split("|")[0], (byTemplate.get(c.id.split("|")[0]) ?? 0) + 1);
console.log(`\n${cases.length - failed.length - errors.length}/${cases.length} pages pass in ${((Date.now() - t0) / 1000).toFixed(0)}s` +
  (byTemplate.size ? `; failing by template: ${[...byTemplate].map(([k, n]) => `${k} ${n}`).join(", ")}` : ""));
process.exit(failed.length || errors.length ? 1 : 0);
