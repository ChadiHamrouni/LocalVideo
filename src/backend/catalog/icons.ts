/**
 * Line icons (24x24, stroke-based): the Lucide set (icon-set.json, built by scripts/build-icons.mjs; ISC license in
 * icon-set.LICENSE). Blocks never render emoji: a scene stores an icon *name* and we draw crisp SVG in the theme's
 * colors. Which icon suits a scene is the AI service's choice (it narrows the set by meaning, sidecar/ai/context/icons.py);
 * here a name is only checked to exist. Every shape carries pathLength="1", so a stroke-dashoffset animation draws it on.
 */
import SET from "./icon-set.json";

const ICONS: Record<string, string> = SET.icons;
/** Names of the earlier hand-drawn set that Lucide spells differently (saved projects keep working). */
const ALIASES: Record<string, string> = { waveform: "audio-waveform", chart: "chart-column", sliders: "sliders-horizontal" };

export const ICON_NAMES = [...Object.keys(ICONS), ...Object.keys(ALIASES)] as [string, ...string[]];

export function iconBody(name: string): string {
  return ICONS[name] ?? ICONS[ALIASES[name] ?? ""] ?? ICONS.sparkles;
}

export function iconSvg(name: string, size: number, strokeWidth = 1.8, cls = ""): string {
  return `<svg xmlns="http://www.w3.org/2000/svg"${cls ? ` class="${cls}"` : ""} width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${strokeWidth}" stroke-linecap="round" stroke-linejoin="round">${iconBody(name)}</svg>`;
}
