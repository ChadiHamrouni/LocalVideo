import type { Project } from "../model.js";

/**
 * Design presets: the visual system a video is built in. The palette comes from sidecar/ai/context/designs.py
 * (same ids); here is how each preset renders: a typeface pairing, the background systems its scenes rotate
 * through, how elements enter (every template's `.lr-in` uses it) and preset-specific CSS. Videos differ in
 * kind, not only in hue: a Swiss light grid, a serif magazine page and a neon night share no element.
 */

export type Background = "aurora" | "spotlight" | "mesh" | "horizon" | "solid" | "paper" | "grid" | "dots" | "slab" | "rays";
export type Entrance = "rise" | "mask" | "wipe" | "scale" | "pop" | "type" | "slam";

export interface Design {
  display: string;
  body: string;
  /** Tracking factor for display type (multiplies the templates' negative letter-spacing; 0 = none). */
  track: number;
  backgrounds: Background[];
  entrance: Entrance;
  /** Extra CSS for this preset (selectors are global to the film). */
  css?: string;
}

export const DESIGNS: Record<string, Design> = {
  swiss: { display: "Space Grotesk", body: "Inter", track: 1.2, backgrounds: ["grid", "solid", "paper"], entrance: "mask" },
  neon: { display: "Syne", body: "Manrope", track: 0.5, backgrounds: ["aurora", "rays", "mesh", "horizon"], entrance: "scale" },
  editorial: { display: "Fraunces", body: "Instrument Sans", track: 0.4, backgrounds: ["paper", "solid"], entrance: "wipe" },
  brutal: {
    display: "Archivo Black", body: "Archivo", track: 0.2, backgrounds: ["slab", "dots", "solid"], entrance: "slam",
    css: `.fg-card,.fd-node,.sc-cell,.lr-card{border:4px solid var(--text)!important;border-radius:0!important;box-shadow:12px 12px 0 var(--text)!important;background:var(--surface)!important}`,
  },
  luxe: { display: "Playfair Display", body: "DM Sans", track: 0.4, backgrounds: ["spotlight", "rays", "solid"], entrance: "rise" },
  pop: { display: "Bricolage Grotesque", body: "Plus Jakarta Sans", track: 0.8, backgrounds: ["mesh", "dots", "slab"], entrance: "pop" },
  terminal: { display: "Space Mono", body: "IBM Plex Sans", track: 0, backgrounds: ["grid", "solid", "horizon"], entrance: "type" },
  studio: { display: "Sora", body: "Inter", track: 1, backgrounds: ["solid", "spotlight"], entrance: "wipe" },
};

/** Weights each family ships on Google Fonts (a weight it lacks makes the whole stylesheet request fail). */
export const FONT_WEIGHTS: Record<string, string> = {
  Inter: ":wght@400;500;600;700;800", "JetBrains Mono": ":wght@400;500;600;700;800", "Space Grotesk": ":wght@400;500;700",
  Syne: ":wght@600;700;800", Manrope: ":wght@400;500;600;700;800", Fraunces: ":wght@400;700;900", "Instrument Sans": ":wght@400;500;600;700",
  "Archivo Black": "", Archivo: ":wght@400;500;600;700;800", "Playfair Display": ":wght@400;700;900", "DM Sans": ":wght@400;500;600;700;800",
  "Bricolage Grotesque": ":wght@500;700;800", "Plus Jakarta Sans": ":wght@400;500;600;700;800", "Space Mono": ":wght@400;700",
  "IBM Plex Sans": ":wght@400;500;600;700", Sora: ":wght@400;500;600;700;800", Oswald: ":wght@400;700", Anton: "", "Archivo Narrow": ":wght@400;700",
};

export const designOf = (p: Project): Design | null => DESIGNS[p.theme.design ?? ""] ?? null;

/** How `.lr-in` elements enter, per entrance style (keyframes named lr-rise, which every template uses). */
export function entranceCss(e: Entrance): string {
  switch (e) {
    case "mask":
      return `@keyframes lr-rise{from{opacity:1;clip-path:inset(0 0 100% 0);transform:translateY(38%)}to{opacity:1;clip-path:inset(-12% -12% -25% -12%);transform:none}}`;
    case "wipe":
      return `@keyframes lr-rise{from{opacity:1;clip-path:inset(-12% 100% -25% -12%);transform:translateX(-28px)}to{opacity:1;clip-path:inset(-12% -12% -25% -12%);transform:none}}`;
    case "scale":
      return `@keyframes lr-rise{from{opacity:0;transform:scale(1.16);filter:blur(14px)}to{opacity:1;transform:none;filter:blur(0)}}`;
    case "pop":
      return `@keyframes lr-rise{0%{opacity:0;transform:scale(.55) rotate(-4deg)}65%{opacity:1;transform:scale(1.05) rotate(.6deg)}100%{opacity:1;transform:none}}
.lr-in{animation-timing-function:cubic-bezier(.3,1.4,.5,1)!important;animation-duration:.7s!important}`;
    case "type":
      return `@keyframes lr-rise{from{opacity:1;clip-path:inset(-12% 100% -25% -12%)}to{opacity:1;clip-path:inset(-12% -12% -25% -12%)}}
.lr-in{animation-timing-function:steps(22,end)!important;animation-duration:.9s!important}`;
    case "slam":
      return `@keyframes lr-rise{0%{opacity:0;transform:scale(2.1);filter:blur(16px)}55%{opacity:1;filter:blur(0)}100%{opacity:1;transform:none;filter:blur(0)}}
.lr-in{animation-timing-function:cubic-bezier(.2,1,.3,1)!important;animation-duration:.55s!important}`;
    default:
      return ""; // "rise": the base keyframes
  }
}
