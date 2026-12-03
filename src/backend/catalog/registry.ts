import fs from "node:fs";
import path from "node:path";
import { CACHE_DIR } from "../paths.js";

/**
 * The HyperFrames registry (Apache-2.0, ~450 blocks and components by HeyGen) as a LocalReel animation library.
 * Items are installed once into <data>/cache/hf-registry (`npx hyperframes add ...`) and mounted into scenes
 * with typed variables, so a model picks an item and fills its values while the item's own code draws it.
 *
 * Render rules:
 * - An item and every local file it references are copied into the scene's render folder, keeping the
 *   registry's folder structure, so relative paths keep working.
 * - GSAP from the CDN is rewritten to a local copy (renders work offline).
 * - Items needing WebGPU, or media files that aren't installed, are not offered.
 */

export const REG_DIR = path.join(CACHE_DIR, "hf-registry");
const GSAP_CDN = /https:\/\/cdn\.jsdelivr\.net\/npm\/gsap@[\d.]+\/dist\/gsap\.min\.js/g;
const FILE_EXT = /\.(png|jpe?g|webp|gif|svg|mp4|webm|mov|mp3|wav|m4a|json|js|mjs|css|woff2?|ttf|otf|glb|gltf|bin|hdr|ktx2)$/i;

export interface RegVar {
  id: string;
  type: "string" | "number" | "boolean" | "enum" | "color" | "image" | string;
  role?: string;
  label?: string;
  description?: string;
  default?: unknown;
  options?: string[];
  min?: number;
  max?: number;
}
export interface RegItem {
  name: string;
  /** Composition id inside the file (the key its timeline registers under). */
  compId: string;
  kind: "block" | "component";
  title: string;
  description: string;
  tags: string[];
  /** Authored length in seconds (items stretch or compress their hold to the scene). */
  duration: number;
  /** Fixed frame size for blocks (components fill whatever box they get: null). */
  width: number | null;
  height: number | null;
  file: string;
  vars: RegVar[];
  /** Local files the item references (absolute paths inside REG_DIR). */
  deps: string[];
  /** Why it can't be used here, or "" when it can. */
  blocked: string;
}

let cache: { at: number; items: Map<string, RegItem> } | null = null;

function htmlFiles(dir: string, out: string[] = []): string[] {
  if (!fs.existsSync(dir)) return out;
  for (const f of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, f.name);
    if (f.isDirectory()) htmlFiles(p, out);
    else if (f.name.endsWith(".html")) out.push(p);
  }
  return out;
}

const unescapeHtml = (s: string) => s.replace(/&#39;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">");

/** Relative file references inside an item (src/href/url() and string literals that look like files). */
function localRefs(html: string, itemFile: string): string[] {
  const base = path.dirname(itemFile);
  const found = new Set<string>();
  for (const m of html.matchAll(/["'(]([^"'()\s<>]+?\.[a-z0-9]{2,5})["')]/gi)) {
    const ref = m[1];
    if (/^(https?:|data:|#|\/\/)/i.test(ref) || !FILE_EXT.test(ref)) continue;
    const abs = path.resolve(base, ref.replace(/[?#].*$/, ""));
    if (abs.startsWith(REG_DIR) && fs.existsSync(abs) && fs.statSync(abs).isFile()) found.add(abs);
  }
  return [...found];
}

/** All installed items, indexed (re-read when the registry folder changes). */
export function registry(): Map<string, RegItem> {
  const stamp = fs.existsSync(REG_DIR) ? fs.statSync(REG_DIR).mtimeMs : 0;
  if (cache && cache.at === stamp) return cache.items;
  const meta = new Map<string, any>();
  const catalogFile = path.join(REG_DIR, "catalog.raw.json");
  if (fs.existsSync(catalogFile)) {
    const raw = fs.readFileSync(catalogFile, "utf8");
    for (const it of JSON.parse(raw.slice(raw.indexOf("[")))) meta.set(it.name, it);
  }
  const items = new Map<string, RegItem>();
  for (const file of htmlFiles(path.join(REG_DIR, "compositions"))) {
    const html = fs.readFileSync(file, "utf8");
    const id = path.basename(file, ".html"); // one file per item, named after it
    // The id the item registers its timeline under (mounts must use it); attribute quoting varies.
    const compId = html.match(/data-composition-id\s*=\s*["']([^"']+)["']/)?.[1] ?? id;
    const m = meta.get(id) ?? {};
    let vars: RegVar[] = [];
    const vm = html.match(/data-composition-variables='([^']*)'/);
    try {
      vars = vm ? (JSON.parse(vm[1]) as any[]).map((v) => ({ ...v, options: v.options?.map((o: any) => o.value ?? o) })) : [];
    } catch {
      vars = [];
    }
    const deps = localRefs(html, file);
    const missing = [...html.matchAll(/(?:src|href)="(assets\/[^"]+)"/g)].map((x) => x[1]).filter((r) => !fs.existsSync(path.resolve(path.dirname(file), r)));
    const mountable = /data-composition-id\s*=/.test(html);
    const blocked = !mountable
      ? "paste-only snippet (no mountable composition)"
      : /navigator\.gpu|webgpu/i.test(html)
        ? "needs WebGPU"
        : missing.length
          ? `missing media: ${missing[0]}`
          : "";
    items.set(id, {
      name: id,
      compId,
      kind: m.type === "block" || !file.includes(`${path.sep}components${path.sep}`) ? "block" : "component",
      title: m.title ?? id,
      description: m.description ?? html.match(/<title>([^<]+)<\/title>/)?.[1] ?? "",
      tags: m.tags ?? [],
      duration: Number(m.duration ?? html.match(/data-composition-duration="([\d.]+)"/)?.[1] ?? 4),
      width: m.dimensions?.width ?? null,
      height: m.dimensions?.height ?? null,
      file,
      vars: vars.map((v) => ({ ...v, default: typeof v.default === "string" ? unescapeHtml(v.default) : v.default })),
      deps,
      blocked,
    });
  }
  cache = { at: stamp, items };
  return items;
}

export const usableItems = () => [...registry().values()].filter((i) => !i.blocked);

/**
 * Does the item show a figure (a counter, a chart, a progress ring)? Read from its content variables: a number
 * default above 1 (not a word index) or a string default made of digits. Such items need a real number from the facts.
 */
export const showsNumbers = (it: RegItem) =>
  it.vars.some((v) => v.role === "content" && ((typeof v.default === "number" && v.default > 1) || (typeof v.default === "string" && /\d/.test(v.default) && /^[\s\d.,%$+\-]+$/.test(v.default))));

/** Does the item fit a frame of this aspect ratio? (Components fill any box; blocks have a fixed frame.) */
export const fitsAspect = (it: RegItem, w: number, h: number) => !it.width || !it.height || Math.abs(it.width / it.height - w / h) < 0.05;

/** What a model needs to use an item: its job, length and settable variables (theme tokens left out). */
export const itemSummary = (it: RegItem) => ({
  name: it.name,
  kind: it.kind,
  title: it.title,
  description: it.description,
  tags: it.tags.slice(0, 8),
  seconds: it.duration,
  variables: modelVars(it).map((v) => ({ id: v.id, type: v.type, role: v.role, label: v.label, description: v.description, default: v.default, options: v.options })),
  numbers: showsNumbers(it),
});

// Searching the library by meaning (embeddings, ranking, wording) is the AI service's job
// (sidecar/ai/context/visuals.py); Node serves the items and their structure.

/**
 * Variables named like HyperFrames design tokens. The runtime exposes every variable as `--<id>` on the mount,
 * so a value for one of these overwrites the theme color the item reads (accent "blue" became literal CSS blue).
 * The theme drives these; they're never passed and never shown to the model.
 */
export const TOKEN_VARS = new Set(["accent", "brand", "fg", "bg", "surface", "muted", "accent-2", "font-display", "font-body"]);
export const modelVars = (item: RegItem) => item.vars.filter((v) => !TOKEN_VARS.has(v.id));

/** Problems with values for an item (empty = fine). Unknown keys and wrong types are refused, not guessed. */
export function valueProblems(item: RegItem, values: Record<string, unknown>): string[] {
  const out: string[] = [];
  const byId = new Map(item.vars.map((v) => [v.id, v]));
  for (const [k, v] of Object.entries(values ?? {})) {
    const d = byId.get(k);
    if (!d) {
      out.push(`${item.name} has no variable "${k}" (it has: ${item.vars.map((x) => x.id).join(", ") || "none"})`);
      continue;
    }
    if (d.type === "number" && typeof v !== "number") out.push(`${k} must be a number`);
    else if (d.type === "boolean" && typeof v !== "boolean") out.push(`${k} must be true or false`);
    else if (d.type === "enum" && d.options?.length && !d.options.includes(String(v))) out.push(`${k} must be one of ${d.options.join(", ")}`);
    else if ((d.type === "string" || d.type === "color" || d.type === "image") && typeof v !== "string") out.push(`${k} must be text`);
    else if (d.type === "color" && typeof v === "string" && !/^#[0-9a-f]{3,8}$|^(rgb|hsl)a?\(/i.test(v)) out.push(`${k} must be a color like #22d3ee`);
  }
  return out;
}

/** An item's HTML for a render folder: CDN GSAP replaced by the local copy at `gsapRel` (relative to the item). */
export function itemHtml(file: string, gsapRel: string | null): string {
  const html = fs.readFileSync(file, "utf8");
  return gsapRel ? html.replace(GSAP_CDN, gsapRel) : html;
}

/**
 * Collects the registry files a document uses while it is built (`include` returns each file's URL,
 * "hf/<path in the registry>"), then copies them into a render folder with `copyTo`. Item HTML gets
 * its CDN GSAP pointed at the local copy, which is included alongside.
 */
export function registryIncluder() {
  const files = new Set<string>();
  const include = (abs: string): string => {
    files.add(abs);
    return `hf/${regRel(abs)}`;
  };
  const copyTo = (destDir: string) => {
    const gsap = localGsap();
    for (const abs of files) {
      const rel = `hf/${regRel(abs)}`;
      const dest = path.join(destDir, ...rel.split("/"));
      fs.mkdirSync(path.dirname(dest), { recursive: true });
      if (abs.endsWith(".html")) {
        let gsapRel: string | null = null;
        if (gsap) {
          const g = `hf/${regRel(gsap)}`;
          const gd = path.join(destDir, ...g.split("/"));
          fs.mkdirSync(path.dirname(gd), { recursive: true });
          if (!fs.existsSync(gd)) fs.copyFileSync(gsap, gd);
          gsapRel = path.posix.relative(path.posix.dirname(rel), g);
        }
        fs.writeFileSync(dest, itemHtml(abs, gsapRel));
      } else if (!fs.existsSync(dest)) fs.copyFileSync(abs, dest);
    }
  };
  return { include, copyTo, names: () => [...files].map(regRel).sort() };
}

/** A local GSAP build shipped inside the registry (some items bundle one), or null. */
export function localGsap(): string | null {
  for (const it of registry().values()) {
    const g = it.deps.find((d) => /gsap-[\d.]+\.min\.js$/.test(d));
    if (g) return g;
  }
  return null;
}

/** Path of a registry file relative to the registry root, with forward slashes (its place in a render folder). */
export const regRel = (abs: string) => path.relative(REG_DIR, abs).split(path.sep).join("/");
