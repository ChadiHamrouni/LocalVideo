import fs from "node:fs";
import path from "node:path";
import { CACHE_DIR } from "../paths.js";
import { modelVars, type RegItem } from "./registry.js";

/**
 * Structure of library items (what content they can hold) and storage for the AI service's tags. What kind of
 * visual an item is and what a viewer sees in it are written by the AI service (sidecar/ai/context/catalog.py);
 * Node stores them as given and never interprets them.
 */

export const TAGS_FILE = path.join(CACHE_DIR, "item-tags.json");
let tagCache: { mtime: number; tags: Record<string, unknown> } | null = null;

export function itemTags(): Record<string, unknown> {
  if (!fs.existsSync(TAGS_FILE)) return {};
  const mtime = fs.statSync(TAGS_FILE).mtimeMs;
  if (!tagCache || tagCache.mtime !== mtime) tagCache = { mtime, tags: JSON.parse(fs.readFileSync(TAGS_FILE, "utf8")) };
  return tagCache.tags;
}

export function saveItemTags(add: Record<string, unknown>) {
  const all = { ...itemTags(), ...add };
  fs.mkdirSync(path.dirname(TAGS_FILE), { recursive: true });
  fs.writeFileSync(TAGS_FILE, JSON.stringify(all, null, 1));
  return Object.keys(all).length;
}

/** What content an item can hold, read from its own content variables. */
export function slots(it: RegItem) {
  const vars = modelVars(it).filter((v) => v.role === "content");
  const texts = vars.filter((v) => v.type === "string");
  // Numbered groups (f1 f2 f3, bullet1..bullet4) are a list of that many points.
  const groups = new Map<string, number>();
  for (const v of texts) {
    const m = v.id.match(/^(.*?)[-_]?(\d+)$/);
    if (m) groups.set(m[1], (groups.get(m[1]) ?? 0) + 1);
  }
  return {
    texts: texts.length,
    list: Math.max(0, ...[...groups.values()].filter((n) => n >= 2)),
    images: vars.filter((v) => v.type === "image").length,
    data: texts.some((v) => /^(data|values|series|points)$/i.test(v.id)),
  };
}

/** What the video can put into a visual. */
export interface Have {
  images: number;
  numbers: boolean;
}

/** Can this item be filled honestly with what the video has? (Structure only.) */
export function fits(it: RegItem, have: Have): boolean {
  const s = slots(it);
  if (s.images > 0 && s.texts === 0 && have.images === 0) return false; // a gallery with nothing to show
  if (s.images >= 3 && have.images < 2) return false; // a wall of images from one picture repeats itself
  if (s.data && !have.numbers) return false; // a chart needs the user's numbers
  return true;
}
