import fs from "node:fs";
import path from "node:path";
import { CACHE_DIR } from "../paths.js";
import { BLOCKS } from "./blocks.js";
import { fitsAspect, itemSummary, usableItems } from "./registry.js";
import { fits, slots, type Have } from "./tags.js";

/**
 * The visuals a video COULD use, by structure only: built-in templates and library items that fit the frame, can
 * hold the video's content (slots vs the user's images and numbers) and suit its page (light designs leave out items
 * measured as painting their own dark page). No meaning, ranking or wording here: the AI service decides what fits a
 * beat (sidecar/ai/context/visuals.py) from its own descriptions, tags and embeddings.
 */

export const LOOKS_FILE = path.join(CACHE_DIR, "item-looks.json");

/** A rendered frame of an item: its CLIP vector and whether it paints its own dark page on a light theme. */
export interface ItemLook {
  v: number[];
  luma: number;
  darkOnly: boolean;
}

let looksCache: { mtime: number; looks: Record<string, ItemLook> } | null = null;
export function itemLooks(): Record<string, ItemLook> {
  if (!fs.existsSync(LOOKS_FILE)) return {};
  const mtime = fs.statSync(LOOKS_FILE).mtimeMs;
  if (!looksCache || looksCache.mtime !== mtime) looksCache = { mtime, looks: JSON.parse(fs.readFileSync(LOOKS_FILE, "utf8")) };
  return looksCache.looks;
}

/** A built-in template that shows the user's media or figures is offered only when the user gave some (its flags). */
const templateFits = (b: { media?: readonly string[]; numbers?: boolean }, have: Have) => (!b.media?.length || have.images > 0) && (!b.numbers || have.numbers);

export function candidates(opts: { frame: { w: number; h: number }; light: boolean; have: Have; closing: boolean; content: boolean }) {
  const looks = itemLooks();
  return {
    templates: BLOCKS.filter((b) => !b.internal && (!b.closing || opts.closing) && templateFits(b, opts.have)).map((b) => ({
      id: b.id, closing: !!b.closing, numbers: !!b.numbers,
    })),
    items: usableItems()
      .filter((it) => fitsAspect(it, opts.frame.w, opts.frame.h))
      .filter((it) => !opts.content || it.vars.some((v) => v.role === "content"))
      .filter((it) => !(opts.light && looks[it.name]?.darkOnly) && fits(it, opts.have))
      .map((it) => ({ ...itemSummary(it), slots: slots(it), content: it.vars.some((v) => v.role === "content") })),
  };
}
