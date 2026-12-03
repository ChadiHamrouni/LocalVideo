/**
 * Legible color, by measurement. WCAG 2 contrast (relative luminance) decides whether text reads; colors are moved
 * in OKLCH (perceptual lightness, chroma, hue) so a too-light lime on cream becomes a deep olive of the same hue rather
 * than black. Theme colors are "paint" (glows, bars, rules) and get "ink" versions for words (render/compose.ts).
 * Measured before this existed: lime accent words on a cream page at 1.2:1, cyan at 1.3:1 (WCAG asks 4.5:1 for text).
 */

type RGB = [number, number, number];

const clamp01 = (x: number) => Math.min(1, Math.max(0, x));

export function hexToRgb(hex: string): RGB {
  let h = hex.trim().replace(/^#/, "");
  if (h.length === 3) h = [...h].map((c) => c + c).join("");
  const n = parseInt(h.slice(0, 6), 16);
  return Number.isFinite(n) ? [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255] : [0, 0, 0];
}

export function rgbToHex([r, g, b]: RGB): string {
  return `#${[r, g, b].map((x) => Math.round(clamp01(x) * 255).toString(16).padStart(2, "0")).join("")}`;
}

const toLinear = (c: number) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
const toGamma = (c: number) => (c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055);

/** WCAG relative luminance of an sRGB color (0 black .. 1 white). */
export function luminance(hex: string): number {
  const [r, g, b] = hexToRgb(hex).map(toLinear);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** WCAG contrast ratio, 1 (none) .. 21 (black on white). */
export function contrast(a: string, b: string): number {
  const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}

// OKLab (Björn Ottosson). L 0..1, chroma ~0..0.37, hue in radians.
function toOklch(hex: string): [number, number, number] {
  const [r, g, b] = hexToRgb(hex).map(toLinear);
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  const L = 0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s;
  const A = 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s;
  const B = 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s;
  return [L, Math.hypot(A, B), Math.atan2(B, A)];
}

/** sRGB of an OKLCH color, or null outside the sRGB gamut. */
function fromOklch(L: number, C: number, H: number): RGB | null {
  const A = C * Math.cos(H);
  const B = C * Math.sin(H);
  const l = (L + 0.3963377774 * A + 0.2158037573 * B) ** 3;
  const m = (L - 0.1055613458 * A - 0.0638541728 * B) ** 3;
  const s = (L - 0.0894841775 * A - 1.291485548 * B) ** 3;
  const lin: RGB = [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ];
  if (lin.some((c) => c < -1e-4 || c > 1 + 1e-4)) return null;
  return lin.map((c) => toGamma(clamp01(c))) as RGB;
}

/** The color at lightness L with as much of the wanted chroma as sRGB allows (same hue). */
function atLightness(L: number, C: number, H: number): string {
  let lo = 0;
  let hi = C;
  let best = fromOklch(L, 0, H) ?? ([L, L, L] as RGB);
  for (let i = 0; i < 18; i++) {
    const mid = (lo + hi) / 2;
    const rgb = fromOklch(L, mid, H);
    if (rgb) [best, lo] = [rgb, mid];
    else hi = mid;
  }
  const full = fromOklch(L, C, H);
  return rgbToHex(full ?? best);
}

/**
 * `color` made legible on every one of `backgrounds` (at least `min`:1), keeping its hue and as much chroma as fits:
 * lightness moves away from the backgrounds (darker on light pages, lighter on dark ones). Unchanged if it passes.
 */
export function ink(color: string, backgrounds: string[], min = 4.5): string {
  const worst = (c: string) => Math.min(...backgrounds.map((b) => contrast(c, b)));
  if (worst(color) >= min) return color;
  const [L, C, H] = toOklch(color);
  const bgLum = backgrounds.reduce((s, b) => s + luminance(b), 0) / Math.max(1, backgrounds.length);
  const first = bgLum > 0.18 ? -1 : 1; // light pages: darker ink first; dark pages: lighter ink first
  let best = color;
  for (const dir of [first, -first]) {
    for (let step = 1; step <= 100; step++) {
      const l2 = L + dir * step * 0.01;
      if (l2 < 0 || l2 > 1) break;
      const c = atLightness(l2, C, H);
      if (worst(c) >= min) return c;
      if (worst(c) > worst(best)) best = c;
    }
  }
  return best; // backgrounds too different for any shade to pass on all: the one that reads best on the worst of them
}

/** Text color for words on a solid fill (a button in the brand color): near-white or near-black, whichever reads. */
export function onFill(fill: string, dark = "#111111", light = "#ffffff"): string {
  return contrast(light, fill) >= contrast(dark, fill) ? light : dark;
}

/** `top` laid over `base` at opacity `k`, as the page composites it (sRGB). */
export function over(base: string, top: string, k: number): string {
  const [a, b] = [hexToRgb(base), hexToRgb(top)];
  return rgbToHex(a.map((x, i) => x * (1 - k) + b[i] * k) as RGB);
}

type Theme = { background: string; surface: string; text: string; muted: string; primary: string; accent: string };

/** Where the page's glows peak (render/compose.ts backgrounds: primary fields at the glow, accent ones at under half). */
const glowPeaks = (t: Theme, glow: number) => [over(t.background, t.primary, glow), over(t.background, t.accent, glow * 0.45)];

/**
 * Ink versions of a theme's colors for words, each legible on the page, on cards and on the brightest point of the
 * page's glow (bare or under a glass card). A glow is atmosphere, not a backdrop for words: it is dimmed (`glow`) until body text still reads 7:1
 * where it peaks, and secondary inks are made to read there too.
 */
export function themeInks(t: Theme, glow = 0) {
  const on = [t.background, t.surface];
  const text = ink(t.text, on, 7);
  let g = Math.max(0, glow);
  while (g > 0 && Math.min(...glowPeaks(t, g).map((p) => contrast(text, p))) < 7) g = Math.max(0, +(g - 0.01).toFixed(2));
  // Glass cards (a few percent of the ink over whatever is behind) lighten or darken the glow a little more.
  const glass = luminance(t.background) > 0.18 ? "#11111a" : "#ffffff";
  const behind = [...on, ...glowPeaks(t, g).flatMap((p) => [p, over(p, glass, 0.08)])];
  return {
    text,
    muted: ink(t.muted, behind, 4.5),
    primaryInk: ink(t.primary, behind, 4.5),
    accentInk: ink(t.accent, behind, 4.5),
    onPrimary: onFill(t.primary),
    onAccent: onFill(t.accent),
    glow: g,
  };
}
