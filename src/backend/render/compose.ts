import path from "node:path";
import { themeInks } from "./contrast.js";
import { activity } from "./activity.js";
import { projectDir } from "../paths.js";
import { getBlock, esc, type RenderCtx } from "../catalog/blocks.js";
import { ASPECT_SIZE, TRANSITIONS, type Project, type Scene, type TransitionId } from "../model.js";
import { FONT_WEIGHTS, designOf, entranceCss, type Background } from "./design.js";

/**
 * Looks: whole-film styles, so two videos don't share one aesthetic. Each sets a color grade (CSS
 * filter on the picture), film overlays, a display typeface for headlines and the music tempo
 * (shots are cut on its beat).
 */
export const LOOKS = {
  clean: { bpm: 104, grade: "none", display: "", track: 1, cams: ["orbit-left", "push", "tilt-up", "orbit-right"], camEase: "cubic-bezier(.35,.1,.65,.9)", letterbox: false, grain: 0.075, leaks: false, scanlines: false, bloom: false, vignette: 0.55 },
  cinematic: { bpm: 92, grade: "contrast(1.14) saturate(1.06) brightness(.97)", display: "Oswald", track: 0.15, cams: ["orbit-left", "crane-down", "push-through", "orbit-right"], camEase: "cubic-bezier(.35,.1,.65,.9)", letterbox: true, grain: 0.12, leaks: true, scanlines: false, bloom: false, vignette: 0.7 },
  hype: { bpm: 128, grade: "contrast(1.22) saturate(1.38)", display: "Anton", track: 0, cams: ["push-through", "dutch", "orbit-right", "tilt-up", "orbit-left"], camEase: "cubic-bezier(.25,.4,.5,1)", letterbox: false, grain: 0.1, leaks: true, scanlines: false, bloom: false, vignette: 0.5 },
  noir: { bpm: 84, grade: "grayscale(1) contrast(1.35) brightness(.95)", display: "Playfair Display", track: 0.35, cams: ["dutch", "push", "crane-down"], camEase: "cubic-bezier(.35,.1,.65,.9)", letterbox: true, grain: 0.18, leaks: false, scanlines: false, bloom: false, vignette: 0.8 },
  dreamy: { bpm: 88, grade: "saturate(1.12) brightness(1.05) contrast(.95)", display: "Fraunces", track: 0.4, cams: ["drift", "orbit-left", "drift-back", "orbit-right"], camEase: "cubic-bezier(.35,.1,.65,.9)", letterbox: false, grain: 0.08, leaks: true, scanlines: false, bloom: true, vignette: 0.45 },
  retro: { bpm: 112, grade: "saturate(1.3) contrast(1.08) sepia(.18) hue-rotate(-8deg)", display: "Archivo Black", track: 0.1, cams: ["tilt-up", "push-through", "orbit-left", "crane-down"], camEase: "cubic-bezier(.25,.4,.5,1)", letterbox: false, grain: 0.14, leaks: false, scanlines: true, bloom: false, vignette: 0.65 },
  editorial: { bpm: 96, grade: "contrast(1.06) saturate(.92)", display: "Playfair Display", track: 0.35, cams: ["drift", "push", "orbit-right"], camEase: "cubic-bezier(.35,.1,.65,.9)", letterbox: false, grain: 0.06, leaks: false, scanlines: false, bloom: false, vignette: 0.4 },
} as const;
export type CameraId = (typeof LOOKS)[keyof typeof LOOKS]["cams"][number];

/**
 * Stage cameras: the whole scene moves in 3D under a perspective (orbit, tilt, crane, push-through), so a frame of
 * words still feels shot, not slid. Each look has its own set, used in turn so consecutive scenes differ. Moves are
 * large enough to read as camera work (up to ~15 degrees, ~150-360px of depth; the earlier few-degree moves read as a
 * still frame) while text stays inside the safe area. Eases keep moving to the cut (an ease-out spent the move in half
 * a second, then the frame sat frozen under the voice).
 */
const CAMERAS: Record<CameraId, string> = {
  push: "from{transform:translateZ(-30px)}to{transform:translateZ(150px)}",
  "orbit-left": "from{transform:translateZ(-80px) rotateY(14deg)}to{transform:translateZ(70px) rotateY(-6deg)}",
  "orbit-right": "from{transform:translateZ(-80px) rotateY(-14deg)}to{transform:translateZ(70px) rotateY(6deg)}",
  "tilt-up": "from{transform:translateY(5%) translateZ(-90px) rotateX(16deg)}to{transform:translateY(-1%) translateZ(50px) rotateX(-2deg)}",
  "crane-down": "from{transform:translateY(-5%) translateZ(-40px) rotateX(-14deg)}to{transform:translateY(1%) translateZ(80px) rotateX(2deg)}",
  "push-through": "from{transform:translateZ(-360px)}to{transform:translateZ(130px)}",
  dutch: "from{transform:rotateZ(-3.5deg) rotateY(7deg) translateZ(-40px)}to{transform:translateZ(110px) rotateZ(1.5deg) rotateY(-4deg)}",
  drift: "from{transform:translate3d(-4%,1.5%,0) rotateY(6deg)}to{transform:translate3d(3%,-1.5%,70px) rotateY(-5deg)}",
  "drift-back": "from{transform:translate3d(3%,-1.5%,70px) rotateY(-5deg)}to{transform:translate3d(-4%,1.5%,0) rotateY(6deg)}",
};
export type LookId = keyof typeof LOOKS;
/** Weights each display family actually ships (Google Fonts rejects the whole request otherwise). */
const DISPLAY_WEIGHTS: Record<string, string> = { Oswald: ":wght@400;700", "Playfair Display": ":wght@400;700;900", Fraunces: ":wght@400;700;900" };
const lookOf = (p: Project) => LOOKS[(p.theme.look as LookId) ?? "clean"] ?? LOOKS.clean;

/** Film overlays for a look (above the picture, below nothing). Deterministic CSS only. */
function lookOverlay(p: Project, dur: string, index: number) {
  const L = lookOf(p);
  const parts: string[] = [];
  if (L.leaks)
    parts.push(`<div class="lr-leak" data-layout-ignore style="animation:lr-leak-${index % 2} ${dur}s ease-in-out both"></div>`);
  if (L.bloom) parts.push(`<div class="lr-bloom" data-layout-ignore></div>`);
  if (L.scanlines) parts.push(`<div class="lr-scan" data-layout-ignore></div>`);
  // data-cover: the layout check treats these as the edge of the picture (text under them is hidden).
  if (L.letterbox) parts.push(`<div class="lr-bar top" data-layout-ignore data-cover></div><div class="lr-bar bot" data-layout-ignore data-cover></div>`);
  return parts.join("");
}

/** Shared design system for every composition. */
/**
 * The stage's padding: where templates lay out, inside the visible picture. A look's 2.39:1 letterbox bars (landscape
 * only: on a vertical or square frame they'd cover most of the picture) push it past them.
 */
export function stageBox(p: Project, width: number, height: number) {
  const barH = lookOf(p).letterbox && width > height ? Math.max(0, Math.round((height - width / 2.39) / 2)) : 0;
  const pad = { x: Math.round(width * 0.05), y: Math.max(Math.round(height * 0.06), barH ? barH + Math.round(height * 0.03) : 0) };
  return { barH, pad, safe: { width: width - 2 * pad.x, height: height - 2 * pad.y } };
}

function baseCss(p: Project, width: number, height: number) {
  const t = p.theme;
  const L = lookOf(p);
  const D = designOf(p);
  const light = t.mode === "light";
  // The preset's typefaces win over the look's display face; the look keeps its grade, camera and pace.
  const body = D?.body ?? t.font;
  const display = D?.display ?? L.display;
  const track = D ? D.track : L.display ? L.track : 1;
  const ink = light ? "17,17,26" : "255,255,255";
  const vignette = light ? Math.min(0.22, L.vignette * 0.3) : L.vignette;
  const { barH, pad } = stageBox(p, width, height);
  // Words never take a theme color as is: --primary/--accent are paint (glows, bars, rules), their -ink versions are
  // the same hues moved until they read on the page and on cards (render/contrast.ts), --on-* sit on solid fills.
  const k = themeInks(t, t.glow);
  return `
:root{--bg:${t.background};--surface:${t.surface};--text:${k.text};--muted:${k.muted};--primary:${t.primary};--accent:${t.accent};
  --primary-ink:${k.primaryInk};--accent-ink:${k.accentInk};--on-primary:${k.onPrimary};--on-accent:${k.onAccent};
  --font:"${body}",system-ui,sans-serif;--mono:"${t.monoFont}",ui-monospace,Consolas,monospace;--ease:cubic-bezier(.16,1,.3,1);
  --display:${display ? `"${display}",` : ""}"${body}",system-ui,sans-serif;--track:${track};--ink:${ink};
  --display-lib:${display && track >= 0.3 ? `"${display}",` : ""}"${body}",system-ui,sans-serif}
h1,h2,.lr-display{font-family:var(--display)}
.lr-graded{position:absolute;inset:0;${L.grade !== "none" ? `filter:${L.grade}` : ""}}
.lr-leak{position:absolute;inset:-30%;pointer-events:none;mix-blend-mode:screen;opacity:.55;background:radial-gradient(40% 35% at 20% 30%,rgba(255,140,60,.55),transparent 70%),radial-gradient(35% 30% at 80% 70%,rgba(255,60,110,.35),transparent 70%)}
@keyframes lr-leak-0{0%{transform:translate(-12%,-6%) rotate(0);opacity:.15}45%{opacity:.6}100%{transform:translate(14%,8%) rotate(8deg);opacity:.25}}
@keyframes lr-leak-1{0%{transform:translate(12%,8%) rotate(4deg);opacity:.2}55%{opacity:.55}100%{transform:translate(-10%,-6%) rotate(-6deg);opacity:.2}}
.lr-bloom{position:absolute;inset:0;pointer-events:none;mix-blend-mode:screen;opacity:.22;background:radial-gradient(70% 60% at 50% 45%,rgba(255,240,220,.7),transparent 70%)}
.lr-scan{position:absolute;inset:0;pointer-events:none;opacity:.22;mix-blend-mode:multiply;background:repeating-linear-gradient(0deg,rgba(0,0,0,.55) 0 2px,transparent 2px 5px)}
.lr-bar{position:absolute;left:0;right:0;height:${barH}px;background:#000;z-index:50}
.lr-bar.top{top:0}.lr-bar.bot{bottom:0}
html,body{margin:0;background:#000}
#root{position:relative;width:${width}px;height:${height}px;overflow:hidden;background:var(--bg);color:var(--text);font-family:var(--font);-webkit-font-smoothing:antialiased}
.clip{position:absolute;inset:0}
.lr-scene{position:absolute;inset:0;overflow:hidden;background:var(--bg)}
.lr-bg{position:absolute;inset:-20%;pointer-events:none;--v:oklch(from var(--primary) calc(l * .72) c calc(h + 38));--deep:color-mix(in oklab,var(--primary) 30%,#000)}
.lr-blob{position:absolute;border-radius:50%;filter:blur(120px);opacity:.55}
.lr-grain{position:absolute;inset:0;pointer-events:none;opacity:${light ? L.grain * 0.8 : L.grain};mix-blend-mode:${light ? "multiply" : "overlay"};background-image:url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='240' height='240'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='3' stitchTiles='stitch' seed='4'/></filter><rect width='100%' height='100%' filter='url(%23n)'/></svg>")}
.lr-vignette{position:absolute;inset:0;pointer-events:none;background:radial-gradient(ellipse 85% 75% at 50% 50%,transparent 55%,rgba(0,0,0,${vignette}) 100%)}
.lr-beam{position:absolute;filter:blur(90px);border-radius:50%}
.lr-horizon{position:absolute;left:-10%;right:-10%;height:28%;filter:blur(70px);border-radius:50%}
.lr-gridlines{position:absolute;left:-20%;right:-20%;bottom:-10%;height:55%;opacity:.16;transform:perspective(900px) rotateX(62deg);transform-origin:50% 100%;
  background-image:linear-gradient(color-mix(in srgb,var(--accent) 60%,transparent) 1px,transparent 1px),linear-gradient(90deg,color-mix(in srgb,var(--accent) 60%,transparent) 1px,transparent 1px);background-size:120px 120px;
  -webkit-mask-image:linear-gradient(to top,#000 10%,transparent 85%);mask-image:linear-gradient(to top,#000 10%,transparent 85%)}
.lr-stage{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;padding:${pad.y}px ${pad.x}px;box-sizing:border-box}
.lr-col{display:flex;flex-direction:column;width:100%}
.lr-center{align-items:center;text-align:center}
.lr-eyebrow{font-size:28px;font-weight:700;letter-spacing:.18em;text-transform:uppercase;color:var(--accent-ink);margin-bottom:28px}
.lr-h2{font-size:${width < height ? 64 : 72}px;font-weight:780;letter-spacing:calc(-.03em * var(--track,1));line-height:1.08;margin:0;max-width:86%;text-wrap:balance}
.lr-sub{font-size:${width < height ? 38 : 40}px;color:var(--muted);line-height:1.35;margin:30px 0 0;max-width:${width < height ? 88 : 64}%;text-wrap:balance}
.lr-grad{background:linear-gradient(120deg,var(--primary-ink),var(--accent-ink));-webkit-background-clip:text;background-clip:text;color:transparent}
.lr-in{animation:lr-rise .8s var(--ease) both;animation-delay:var(--d,0s)}
.lr-pop{animation:lr-pop .7s var(--ease) both;animation-delay:var(--d,0s)}
.lr-grow{transform-origin:left;animation:lr-sweep .7s var(--ease) both;animation-delay:var(--d,0s)}
.lr-growy{transform-origin:bottom;animation:lr-growy .7s var(--ease) both;animation-delay:var(--d,0s)}
@keyframes lr-rise{from{opacity:0;transform:translateY(42px);filter:blur(10px)}to{opacity:1;transform:none;filter:blur(0)}}
@keyframes lr-pop{from{opacity:0;transform:scale(.86) translateY(20px)}to{opacity:1;transform:none}}
@keyframes lr-sweep{from{transform:scaleX(0)}to{transform:scaleX(1)}}
@keyframes lr-growy{from{transform:scaleY(0)}to{transform:scaleY(1)}}
@keyframes lr-type{from{clip-path:inset(0 100% 0 0)}to{clip-path:inset(0 0 0 0)}}
@keyframes lr-xin{from{opacity:0}to{opacity:1}}
@keyframes lr-in-left{from{transform:translateX(100%)}to{transform:none}}
@keyframes lr-out-left{from{transform:none}to{transform:translateX(-100%)}}
@keyframes lr-in-up{from{transform:translateY(100%)}to{transform:none}}
@keyframes lr-out-up{from{transform:none}to{transform:translateY(-100%)}}
@keyframes lr-in-zoom{from{opacity:0;transform:scale(1.25)}to{opacity:1;transform:none}}
@keyframes lr-out-zoom{from{transform:none}to{transform:scale(1.25)}}
@keyframes lr-in-black{0%,50%{opacity:0}100%{opacity:1}}
@keyframes lr-in-right{from{transform:translateX(-100%)}to{transform:none}}
@keyframes lr-out-right{from{transform:none}to{transform:translateX(100%)}}
@keyframes lr-in-flash{0%{opacity:0;filter:brightness(4)}60%{opacity:1;filter:brightness(2.2)}100%{opacity:1;filter:none}}
@keyframes lr-out-black{0%{opacity:1}50%,100%{opacity:0}}
.lr-push{width:100%;height:100%;display:flex;align-items:center;justify-content:center;transform-origin:50% 50%;will-change:transform}
.lr-stage{perspective:1600px;perspective-origin:50% 45%}
${Object.entries(CAMERAS).map(([k, v]) => `@keyframes lr-cam-${k}{${v}}`).join(" ")}
@keyframes lr-blur-in{from{transform:scale(.955);filter:blur(16px)}to{transform:none;filter:blur(0)}}
@keyframes lr-blur-out{from{transform:none;filter:blur(0)}to{transform:scale(1.06);filter:blur(18px)}}
@keyframes lr-settle{from{transform:scale(.985);filter:blur(4px)}to{transform:scale(1);filter:blur(0)}}
@keyframes lr-out{from{opacity:1;transform:none;filter:blur(0)}to{opacity:0;transform:scale(.97);filter:blur(8px)}}
@keyframes lr-drift-a{from{transform:translate(0,0) scale(1)}to{transform:translate(9%,7%) scale(1.18)}}
@keyframes lr-drift-b{from{transform:translate(0,0) scale(1.1)}to{transform:translate(-8%,-6%) scale(.92)}}
@keyframes lr-orbit-1{0%{transform:translate(0,0)}50%{transform:translate(12%,8%)}100%{transform:translate(4%,16%)}}
@keyframes lr-orbit-2{0%{transform:translate(0,0)}50%{transform:translate(-10%,10%)}100%{transform:translate(-16%,2%)}}
@keyframes lr-orbit-3{0%{transform:translate(0,0) scale(1)}100%{transform:translate(6%,-12%) scale(1.25)}}
@keyframes lr-sweep-beam{from{transform:translateX(-18%) rotate(-8deg)}to{transform:translateX(18%) rotate(8deg)}}
@keyframes lr-rise-horizon{from{transform:translateY(8%) scaleX(.9)}to{transform:translateY(-6%) scaleX(1.05)}}
@keyframes lr-hue{from{filter:hue-rotate(-14deg) saturate(1)}to{filter:hue-rotate(16deg) saturate(1.15)}}
@keyframes lr-grid-move{from{background-position:0 0,0 0}to{background-position:0 240px,0 0}}
.lr-flatgrid{position:absolute;inset:0;background-image:linear-gradient(rgba(var(--ink),.07) 1px,transparent 1px),linear-gradient(90deg,rgba(var(--ink),.07) 1px,transparent 1px);background-size:${Math.round(width / 16)}px ${Math.round(width / 16)}px}
.lr-dots{position:absolute;inset:0;background-image:radial-gradient(rgba(var(--ink),.16) 2.2px,transparent 2.6px);background-size:44px 44px}
.lr-slab{position:absolute;background:color-mix(in srgb,var(--primary) ${light ? 16 : 22}%,var(--bg))}
.lr-rays{position:absolute;left:50%;top:-30%;width:180%;aspect-ratio:1;translate:-50% 0;background:repeating-conic-gradient(from 0deg at 50% 50%,color-mix(in srgb,var(--primary) 26%,transparent) 0deg 4deg,transparent 4deg 18deg);-webkit-mask-image:radial-gradient(closest-side,#000,transparent 75%);mask-image:radial-gradient(closest-side,#000,transparent 75%)}
.lr-paper{position:absolute;inset:0;background:radial-gradient(120% 90% at 20% 10%,rgba(255,255,255,${light ? 0.55 : 0.04}),transparent 60%),radial-gradient(90% 80% at 90% 100%,color-mix(in srgb,var(--accent) 14%,transparent),transparent 70%)}
@keyframes lr-pan-a{from{transform:translate(0,0)}to{transform:translate(-3%,-2%)}}
@keyframes lr-slab-in{from{transform:translateX(18%) rotate(-12deg)}to{transform:translateX(0) rotate(-12deg)}}
@keyframes lr-spin{from{transform:rotate(0)}to{transform:rotate(14deg)}}
${D ? entranceCss(D.entrance) : ""}
${D?.css ?? ""}
`;
}

/**
 * Backgrounds rotate between four compositions so consecutive scenes never look identical, and each
 * one moves and slowly shifts hue over the scene. Grain avoids gradient banding; a vignette focuses the eye.
 */
function backgroundHtml(p: Project, variant: number, dur: string, glow: number) {
  const D = designOf(p);
  if (D) {
    const kind = D.backgrounds[variant % D.backgrounds.length];
    const html = presetBackground(kind, variant, dur, glow);
    if (html !== null)
      return `<div class="lr-bg" data-layout-ignore>${html}</div>
  <div class="lr-vignette" data-layout-ignore></div><div class="lr-grain" data-layout-ignore></div>`;
    variant = ["aurora", "spotlight", "mesh", "horizon"].indexOf(kind);
  }
  const g = glow.toFixed(2);
  const g2 = (glow * 0.7).toFixed(2);
  const hue = `animation:lr-hue ${dur}s linear both`;
  const layers = [
    // 0 aurora: two large soft fields drifting diagonally
    `<div class="lr-blob" style="width:60%;height:65%;left:-8%;top:-12%;background:var(--primary);opacity:${g};animation:lr-drift-a ${dur}s ease-in-out both"></div>
     <div class="lr-blob" style="width:55%;height:60%;right:-10%;bottom:-14%;background:var(--v);opacity:${g2};animation:lr-drift-b ${dur}s ease-in-out both"></div>`,
    // 1 spotlight: a beam sweeping from above, warm floor glow
    `<div class="lr-beam" style="width:46%;height:95%;left:27%;top:-35%;background:radial-gradient(closest-side,var(--primary),transparent);opacity:${g};animation:lr-sweep-beam ${dur}s ease-in-out both"></div>
     <div class="lr-blob" style="width:70%;height:30%;left:15%;bottom:-6%;background:var(--accent);opacity:${(glow * 0.35).toFixed(2)};filter:blur(110px)"></div>`,
    // 2 mesh: three hues orbiting
    `<div class="lr-blob" style="width:42%;height:48%;left:2%;top:8%;background:var(--primary);opacity:${g};animation:lr-orbit-1 ${dur}s ease-in-out both"></div>
     <div class="lr-blob" style="width:40%;height:46%;right:4%;top:18%;background:var(--v);opacity:${g2};animation:lr-orbit-2 ${dur}s ease-in-out both"></div>
     <div class="lr-blob" style="width:36%;height:40%;left:34%;bottom:0%;background:var(--accent);opacity:${(glow * 0.45).toFixed(2)};animation:lr-orbit-3 ${dur}s ease-in-out both"></div>`,
    // 3 horizon: glowing horizon band rising over a faint moving grid
    `<div class="lr-gridlines" style="animation:lr-grid-move ${dur}s linear both"></div>
     <div class="lr-horizon" style="top:68%;height:18%;background:linear-gradient(90deg,var(--deep),var(--v),var(--primary),var(--deep));opacity:${(glow * 0.55).toFixed(2)};animation:lr-rise-horizon ${dur}s ease-in-out both"></div>`,
  ];
  return `<div class="lr-bg" data-layout-ignore style="${hue}">${layers[variant % layers.length]}</div>
  <div class="lr-vignette" data-layout-ignore></div><div class="lr-grain" data-layout-ignore></div>`;
}

/** Backgrounds only presets use (null: one of the four classic compositions, drawn by backgroundHtml). */
function presetBackground(kind: Background, variant: number, dur: string, glow: number): string | null {
  const side = variant % 2 ? "left:-12%" : "right:-12%";
  switch (kind) {
    case "solid":
      return `<div class="lr-blob" style="width:50%;height:55%;${side};top:-20%;background:var(--primary);opacity:${(glow * 0.35).toFixed(2)};animation:lr-drift-a ${dur}s ease-in-out both"></div>`;
    case "paper":
      return `<div class="lr-paper" style="animation:lr-pan-a ${dur}s ease-in-out both"></div>`;
    case "grid":
      return `<div class="lr-flatgrid" style="inset:-6%;animation:lr-pan-a ${dur}s linear both"></div>
        <div class="lr-blob" style="width:44%;height:50%;${side};bottom:-18%;background:var(--primary);opacity:${(glow * 0.4).toFixed(2)}"></div>`;
    case "dots":
      return `<div class="lr-dots" style="inset:-6%;animation:lr-pan-a ${dur}s linear both"></div>`;
    case "slab":
      return `<div class="lr-slab" style="width:62%;height:160%;top:-30%;${variant % 2 ? "left:-26%" : "right:-26%"};animation:lr-slab-in ${dur}s cubic-bezier(.16,1,.3,1) both"></div>
        <div class="lr-dots" style="opacity:.6"></div>`;
    case "rays":
      return `<div class="lr-rays" style="animation:lr-spin ${dur}s linear both;opacity:${Math.min(1, glow * 1.6).toFixed(2)}"></div>
        <div class="lr-blob" style="width:60%;height:50%;left:20%;bottom:-25%;background:var(--accent);opacity:${(glow * 0.35).toFixed(2)}"></div>`;
    default:
      return null;
  }
}

/** Prefix every non-at-rule selector with `#sceneId`, keep @keyframes/@property global. */
function scopeCss(css: string, scope: string): string {
  const out: string[] = [];
  let i = 0;
  while (i < css.length) {
    const open = css.indexOf("{", i);
    if (open < 0) break;
    const selector = css.slice(i, open).trim();
    let depth = 1;
    let j = open + 1;
    while (j < css.length && depth > 0) {
      if (css[j] === "{") depth++;
      else if (css[j] === "}") depth--;
      j++;
    }
    const body = css.slice(open, j);
    if (selector.startsWith("@")) out.push(selector + body);
    else if (selector) out.push(selector.split(",").map((s) => `${scope} ${s.trim()}`).join(",") + body);
    i = j;
  }
  return out.join("\n");
}

export interface SceneFragment {
  html: string;
  css: string;
}

export interface SceneOpts {
  start: number;
  isLast: boolean;
  /** Length of the incoming transition (film doc only; per-scene renders get transitions from ffmpeg xfade). */
  T: number;
  /** Length of the outgoing transition (into the next scene). */
  outSec?: number;
  /** How this scene enters / how the next scene enters (drives the outgoing half of slides). */
  inT: TransitionId | null;
  outT: TransitionId | null;
  /** Fade/blur the content out at the end. Off when a transition carries the cut. */
  exit: boolean;
  z: number;
  /** Scene index in the film: picks the background composition. */
  index: number;
  /**
   * Blur-dissolve halves, baked into the scene itself (so standalone renders and the preview match):
   * the incoming scene settles out of soft focus, the outgoing one drifts forward and defocuses.
   */
  blurIn: boolean;
  blurOut: boolean;
  blurSec: number;
}

/** CSS approximations of the ffmpeg xfade transitions, for the live preview (others cross-fade). */
const IN_ANIM: Partial<Record<TransitionId, string>> = {
  blur: "lr-xin",
  fade: "lr-xin",
  swoosh: "lr-in-left",
  "whip-left": "lr-in-left",
  "whip-right": "lr-in-right",
  "whip-up": "lr-in-up",
  cover: "lr-in-left",
  zoom: "lr-in-zoom",
  "fade-black": "lr-in-black",
  flash: "lr-in-flash",
  cut: "lr-xin",
};
const OUT_ANIM: Partial<Record<TransitionId, string>> = {
  swoosh: "lr-out-left",
  "whip-left": "lr-out-left",
  "whip-right": "lr-out-right",
  "whip-up": "lr-out-up",
  zoom: "lr-out-zoom",
  "fade-black": "lr-out-black",
};

/** Length of the transition into scene i (0 for the first scene; `base` is the dissolve length, 0 = all cuts). */
export function transitionInSec(project: Project, i: number, base: number): number {
  if (i <= 0 || base <= 0) return 0;
  const t = TRANSITIONS[project.scenes[i].transition] ?? TRANSITIONS.blur;
  return t.sec ?? base;
}

/** Words of the narration with times in *scene* seconds (for syncing visuals to the voice). */
function speechTimes(scene: Scene): Array<{ word: string; start: number; end: number }> {
  return (scene.audio?.words ?? []).map((w) => ({ word: w.word, start: w.start + VO_OFFSET, end: w.end + VO_OFFSET }));
}

export function renderScene(
  project: Project,
  scene: Scene,
  o: SceneOpts,
  assetUrl: (id: string) => string | null,
  include?: (absFile: string) => string,
): SceneFragment {
  const { start, isLast } = o;
  const { width, height } = ASPECT_SIZE[project.aspect];
  const block = getBlock(scene.block);
  const ctx: RenderCtx = {
    sceneId: scene.id,
    start,
    width,
    height,
    ...(({ pad, safe }) => ({ pad, safe }))(stageBox(project, width, height)),
    duration: scene.duration,
    theme: project.theme,
    portrait: height > width,
    assetUrl,
    assetCredit: (id) => project.assets.find((a) => a.id === id)?.credit ?? "",
    assetSize: (id) => {
      const a = project.assets.find((x) => x.id === id);
      return a?.width && a?.height ? { width: a.width, height: a.height } : null;
    },
    assetActivity: (id) => {
      const a = project.assets.find((x) => x.id === id && x.kind === "video");
      return a ? activity(path.join(projectDir(project.id), a.file)) : null;
    },
    isLast,
    speech: speechTimes(scene),
    spokenUntil: scene.audio ? VO_OFFSET + scene.audio.duration : 0,
    outSec: o.outSec ?? 0,
    include,
  };
  const r = block.render(scene.props as any, ctx);
  const sid = `sc-${scene.id}`;
  const exitAt = Math.max(0.5, scene.duration - (isLast ? 0.8 : 0.45));
  const dur = scene.duration.toFixed(2);
  const glow = themeInks(project.theme, project.theme.glow).glow; // dimmed where it would wash out words
  // Entrances: blur-settle when a blur dissolve brings the scene in, otherwise a gentle camera settle.
  const still = !!block.still;
  const look = lookOf(project);
  const camera = look.cams[o.index % look.cams.length];
  const stageAnims = still && !o.blurIn ? [] : [o.blurIn ? `lr-blur-in ${(o.blurSec + 0.5).toFixed(2)}s cubic-bezier(.16,1,.3,1) 0s both` : "lr-settle 1.4s cubic-bezier(.16,1,.3,1) 0s both"];
  // A film ends by fading to black (fading the stage out would reveal the theme-colored background instead).
  const filmEnd = isLast && project.audioStyle === "film";
  if (o.blurOut) stageAnims.push(`lr-blur-out ${o.blurSec.toFixed(2)}s cubic-bezier(.55,0,.8,.4) ${(scene.duration - o.blurSec).toFixed(3)}s forwards`);
  else if (o.exit && !filmEnd) stageAnims.push(`lr-out ${isLast ? 0.8 : 0.45}s ease-in ${exitAt.toFixed(2)}s forwards`);
  const secAnims: string[] = [];
  const ease = "cubic-bezier(.7,0,.3,1)";
  if (o.T > 0 && o.inT) secAnims.push(`${IN_ANIM[o.inT] ?? "lr-xin"} ${o.T.toFixed(2)}s ${o.inT === "fade" ? "linear" : ease} 0s both`);
  if ((o.outSec ?? 0) > 0 && o.outT && OUT_ANIM[o.outT])
    secAnims.push(`${OUT_ANIM[o.outT]} ${o.outSec!.toFixed(2)}s ${ease} ${(scene.duration - o.outSec!).toFixed(3)}s forwards`);
  const sectionStyle = [`z-index:${o.z}`, secAnims.length ? `animation:${secAnims.join(",")}` : ""].filter(Boolean).join(";");
  const html = `<section id="${sid}" class="clip lr-scene" style="${sectionStyle}" data-start="${start.toFixed(3)}" data-duration="${scene.duration.toFixed(3)}" data-track-index="1" data-label="${esc(block.name)}">
  <div class="lr-graded">
  ${backgroundHtml(project, o.index, dur, glow)}
  <div class="lr-stage" style="${stageAnims.length ? `animation:${stageAnims.join(",")}` : ""}"><div class="lr-push" style="${still ? "" : `animation:lr-cam-${camera} ${dur}s ${look.camEase} 0s both`}">${r.html}</div></div>
  </div>
  ${lookOverlay(project, dur, o.index)}
  ${filmEnd ? `<div data-layout-ignore style="position:absolute;inset:0;background:#000;z-index:50;animation:lr-xin .9s ease-in ${Math.max(0.5, scene.duration - 0.9).toFixed(2)}s both"></div>` : ""}
</section>`;
  return { html, css: scopeCss(r.css, `#${sid}`) };
}

/**
 * Fits text to the frame once the real fonts are in, measured with those fonts. Registered as a HyperFrames
 * build-ready promise, so no frame is captured before the fit.
 * - Display text: any text (12px or larger, outside library items) shrinks until its longest word fits its room (its
 *   block, at most 86% of the frame width, which leaves margin for the stage camera's push-ins) and it stays under
 *   80% of the frame height. Templates size type from character counts, but a wide display face (Syne, Archivo
 *   Black) needs far more width per letter than a narrow one; measuring is right for every design. `data-fit-group`
 *   shrinks a set of lines together (one size); `data-nofit` exempts text that is meant to run off (marquees).
 * - Library items (.hfm mounts) often split text into one box per letter, so a long word in a wider brand font can
 *   wrap mid-word ("MOTIO / N"): shrink any such block until no word breaks.
 */
const FIT_SCRIPT = String.raw`<script>(function () {
  var root = document.getElementById("root");
  var W = +(root && root.getAttribute("data-width")) || window.innerWidth;
  var H = +(root && root.getAttribute("data-height")) || window.innerHeight;
  var mounts = function () { return Array.prototype.slice.call(document.querySelectorAll(".hfm")); };
  var letter = function (el) { return el.nodeType === 1 && el.children.length === 0 && (el.textContent || "").length === 1; };

  // ---- display text
  var ruler = null;
  function wordWidth(el, word) {
    if (!ruler) {
      ruler = document.createElement("span");
      ruler.style.cssText = "position:absolute;left:-99999px;top:0;visibility:hidden;white-space:nowrap;padding:0;margin:0;border:0";
      document.body.appendChild(ruler);
    }
    var s = getComputedStyle(el);
    ["fontFamily", "fontWeight", "fontStyle", "fontSize", "fontStretch", "letterSpacing", "textTransform", "fontVariationSettings", "fontFeatureSettings", "wordSpacing"].forEach(function (k) { ruler.style[k] = s[k]; });
    ruler.textContent = word;
    return ruler.getBoundingClientRect().width;
  }
  function blockOf(el) {
    for (var e = el; e && e !== document.body; e = e.parentElement) {
      var d = getComputedStyle(e).display;
      if (d !== "inline" && d !== "inline-block" && d !== "contents") return e;
    }
    return root || document.body;
  }
  function room(el) {
    var b = blockOf(el), s = getComputedStyle(b);
    var inner = b.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight);
    return Math.min(W * 0.86, inner > 0 ? inner : W * 0.86);
  }
  function ownText(el) {
    var t = "";
    for (var c = el.firstChild; c; c = c.nextSibling) if (c.nodeType === 3) t += c.textContent;
    return t.trim();
  }
  function fitText() {
    var groups = new Map();
    Array.prototype.slice.call(document.querySelectorAll("#root *")).forEach(function (el) {
      if (el.closest(".hfm,[data-nofit],script,style,svg")) return;
      var text = ownText(el);
      if (!text) return;
      var fs = parseFloat(getComputedStyle(el).fontSize);
      if (!(fs >= 12)) return;
      var widest = 0;
      text.split(/\s+/).forEach(function (w) { if (w) widest = Math.max(widest, wordWidth(el, w)); });
      var r = widest > 0 ? room(el) / widest : 1;
      var b = blockOf(el);
      if (b.scrollHeight > H * 0.8) r = Math.min(r, (H * 0.8) / b.scrollHeight);
      if (r >= 1) return;
      var target = el.closest("[data-fit-group]") || el;
      groups.set(target, Math.min(groups.has(target) ? groups.get(target) : 1, r));
    });
    // A group also fits as a whole: a row of stats or a chart's value can outgrow its room without any single word
    // being too wide (several numbers side by side, a counter that counts up to its reserved width).
    Array.prototype.slice.call(document.querySelectorAll("#root [data-fit-group]")).forEach(function (g) {
      if (g.closest(".hfm,[data-nofit]")) return;
      var r = Math.min(1, Math.min(W * 0.86, g.clientWidth) / g.scrollWidth, (H * 0.86) / Math.max(1, g.scrollHeight));
      if (r < 1) groups.set(g, Math.min(groups.has(g) ? groups.get(g) : 1, r));
    });
    // data-fit-group="name": every element of a named set takes the set's smallest size (a chart's values, its labels).
    var sets = {};
    Array.prototype.slice.call(document.querySelectorAll("#root [data-fit-group]")).forEach(function (g) {
      var name = g.getAttribute("data-fit-group");
      if (!name) return;
      var r = groups.has(g) ? groups.get(g) : 1;
      (sets[name] = sets[name] || { r: 1, els: [] }).els.push(g);
      sets[name].r = Math.min(sets[name].r, r);
    });
    Object.keys(sets).forEach(function (k) { if (sets[k].r < 1) sets[k].els.forEach(function (g) { groups.set(g, sets[k].r); }); });
    groups.forEach(function (r, el) {
      var fs = parseFloat(getComputedStyle(el).fontSize);
      el.style.setProperty("font-size", (fs * r * 0.97).toFixed(2) + "px", "important");
    });
    return groups.size;
  }

  // ---- library items
  function breaksWord(p) {
    var top = null, inWord = false;
    for (var c = p.firstChild; c; c = c.nextSibling) {
      if (c.nodeType === 8 || (c.nodeType === 3 && c.textContent === "")) continue;
      if (letter(c) && /\S/.test(c.textContent)) {
        if (inWord && c.offsetTop !== top) return true;
        top = c.offsetTop; inWord = true;
      } else inWord = false;
    }
    return false;
  }
  // Components paint --bg full-frame (their own backdrop) but also use it as ink on accent chips: keep the token,
  // clear only the large backdrop layers so the scene background shows through.
  function clearBackdrops(m) {
    var r = m.querySelector("[data-composition-id]");
    if (!r) return;
    var probe = document.createElement("div");
    probe.style.background = "var(--bg)";
    r.appendChild(probe);
    var bg = getComputedStyle(probe).backgroundColor;
    r.removeChild(probe);
    var area = m.offsetWidth * m.offsetHeight;
    [r].concat(Array.prototype.slice.call(r.querySelectorAll("*"))).forEach(function (el) {
      if (!(el.offsetWidth * el.offsetHeight >= 0.8 * area)) return; // also skips SVG nodes (no offsetWidth)
      var s = getComputedStyle(el);
      if (s.backgroundColor === bg && s.backgroundImage === "none") el.style.setProperty("background-color", "transparent", "important");
    });
  }
  function fitMounts() {
    mounts().forEach(function (m) {
      if (m.hasAttribute("data-clear-bg")) clearBackdrops(m);
      var parents = new Set();
      m.querySelectorAll("*").forEach(function (el) { if (letter(el) && el.parentElement) parents.add(el.parentElement); });
      parents.forEach(function (p) {
        for (var i = 0; i < 16 && breaksWord(p); i++) {
          var fs = parseFloat(getComputedStyle(p).fontSize);
          p.style.setProperty("font-size", (fs * 0.92).toFixed(2) + "px", "important");
        }
      });
    });
  }
  // ---- whole scenes: a template's in-flow content (a grid of cards, a flow, a title over a window) taller or wider
  // than the visible picture is scaled down to fit it. CSS zoom scales the layout itself (fonts, pixel sizes,
  // gaps), so it stays centred and reflows. Full-bleed and positioned layers (media, kinetic type, library items)
  // fill the frame on purpose and are left alone.
  function fitScenes() {
    Array.prototype.forEach.call(document.querySelectorAll("#root .lr-stage"), function (st) {
      var s = getComputedStyle(st);
      var aw = st.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight);
      var ah = st.clientHeight - parseFloat(s.paddingTop) - parseFloat(s.paddingBottom);
      Array.prototype.forEach.call(st.querySelectorAll(":scope > .lr-push > *"), function (c) {
        var cs = getComputedStyle(c);
        if (cs.position === "absolute" || cs.position === "fixed" || c.classList.contains("hfm") || c.closest("[data-nofit]")) return;
        var z = Math.min(1, aw / Math.max(1, c.scrollWidth), ah / Math.max(1, c.scrollHeight));
        if (z < 0.995) c.style.zoom = (z * 0.98).toFixed(3);
      });
    });
  }
  function fit() {
    try { fitMounts(); } catch (e) {}
    // window.__lrNoFit: the layout check's own test turns the fit off to prove it catches what the fit prevents.
    if (window.__lrNoFit) return;
    // A second pass settles text whose room changed when a neighbour shrank; then whole scenes fit the picture.
    try { if (fitText()) fitText(); } catch (e) {}
    try { fitScenes(); } catch (e) {}
  }
  window.__hf = window.__hf || {};
  window.__hf.buildReady = window.__hf.buildReady || {};
  window.__hf.buildReady["lr-fit"] = (document.fonts ? document.fonts.ready : Promise.resolve()).then(function () {
    return new Promise(function (done) {
      var n = 0;
      (function wait() {
        // An item has built its DOM once it registers its timeline (letters are created before that).
        var tl = window.__timelines || {};
        var built = mounts().every(function (m) { var c = m.querySelector("[data-composition-id]"); return !c || !!tl[c.getAttribute("data-composition-id")]; });
        if (built || n++ > 80) { fit(); done(); } else setTimeout(wait, 50);
      })();
    });
  });
})();</script>`;

function doc(project: Project, body: string, css: string, duration: number, opts: { fps: number; runtimeSrc?: string }) {
  const { width, height } = ASPECT_SIZE[project.aspect];
  const D = designOf(project);
  const display = D?.display ?? lookOf(project).display;
  const fam = (f: string) => `family=${encodeURIComponent(f).replace(/%20/g, "+")}${FONT_WEIGHTS[f] ?? DISPLAY_WEIGHTS[f] ?? ":wght@400;500;600;700;800"}`;
  const fonts = [...new Set([D?.body ?? project.theme.font, project.theme.monoFont, ...(display ? [display] : [])])].map(fam).join("&");
  return `<!doctype html>
<html lang="en"><head><meta charset="UTF-8"/>
<meta name="viewport" content="width=${width}, height=${height}"/>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?${fonts}&display=block"/>
<style>${baseCss(project, width, height)}
${css}</style>
${opts.runtimeSrc ? `<script src="${opts.runtimeSrc}"></script>` : ""}
</head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="${duration.toFixed(3)}" data-width="${width}" data-height="${height}" data-fps="${opts.fps}" data-no-timeline>
${body}
</div>
${FIT_SCRIPT}
</body></html>`;
}

/** Delay between a scene's start and its narration. */
export const VO_OFFSET = 0.15;

/**
 * Scene start times. With a cross-fade of T seconds, scene i+1 starts T before scene i ends,
 * so the film is sum(durations) - (n-1)*T long. The preview and the ffmpeg export share this.
 */
export function filmTimeline(project: Project, transitionSec: number) {
  let t = 0;
  return project.scenes.map((s, i) => {
    const start = i === 0 ? 0 : t - transitionInSec(project, i, transitionSec);
    t = start + s.duration;
    return { id: s.id, start, end: start + s.duration };
  });
}

/** Whole film, with narration audio, for the in-app player and for full renders. */
export function buildFilmDoc(
  project: Project,
  opts: {
    fps: number;
    transitionSec: number;
    runtimeSrc?: string;
    assetUrl: (id: string) => string | null;
    audioUrl: (file: string) => string;
    /** URL of the whoosh sound placed at swoosh/zoom cuts, if any. */
    whooshUrl?: string;
    /** URL of the music bed (preview only; the export mixes it with ducking). */
    musicUrl?: string;
    /** Sound-design cues for the preview (film-style projects). */
    sfx?: Array<{ url: string; at: number; dur: number; gain: number }>;
    /** Bring library files into the render (see RenderCtx.include). */
    include?: (absFile: string) => string;
  },
) {
  const T = opts.transitionSec;
  const tl = filmTimeline(project, T);
  const parts: string[] = [];
  const css: string[] = [];
  project.scenes.forEach((s, i) => {
    const isLast = i === project.scenes.length - 1;
    const next = project.scenes[i + 1];
    const f = renderScene(
      project,
      s,
      {
        start: tl[i].start,
        isLast,
        T: transitionInSec(project, i, T),
        outSec: next ? transitionInSec(project, i + 1, T) : 0,
        inT: i > 0 ? s.transition : null,
        outT: next ? next.transition : null,
        exit: T === 0 || isLast,
        z: i + 1,
        index: i,
        ...blurFlags(project, i, T),
      },
      opts.assetUrl,
      opts.include,
    );
    parts.push(f.html);
    css.push(f.css);
    for (const w of whooshCues(project, T).filter((c) => c.sceneIndex === i)) {
      if (opts.whooshUrl)
        parts.push(`<audio id="sfx-${s.id}" src="${opts.whooshUrl}" data-start="${w.at.toFixed(3)}" data-duration="${WHOOSH_SEC}" data-volume="0.8" data-track-index="11"></audio>`);
    }
    if (s.audio) {
      const len = s.voSpill ? s.audio.duration : Math.min(s.audio.duration, s.duration);
      parts.push(
        `<audio id="vo-${s.id}" src="${opts.audioUrl(s.audio.file)}" data-start="${(tl[i].start + VO_OFFSET).toFixed(3)}" data-duration="${len.toFixed(3)}" data-track-index="10"></audio>`,
      );
    }
  });
  const duration = tl.length ? tl[tl.length - 1].end : 0;
  (opts.sfx ?? []).forEach((c, k) =>
    parts.push(`<audio id="fx-${k}" src="${c.url}" data-start="${c.at.toFixed(3)}" data-duration="${c.dur.toFixed(3)}" data-volume="${c.gain.toFixed(2)}" data-track-index="${13 + (k % 6)}"></audio>`),
  );
  if (opts.musicUrl)
    parts.push(`<audio id="music" src="${opts.musicUrl}" data-start="0" data-duration="${duration.toFixed(3)}" data-volume="0.35" data-track-index="12"></audio>`);
  return { html: doc(project, parts.join("\n"), css.join("\n"), duration, opts), duration };
}

function blurFlags(project: Project, i: number, T: number) {
  const s = project.scenes[i];
  const next = project.scenes[i + 1];
  return { blurIn: T > 0 && i > 0 && s.transition === "blur", blurOut: T > 0 && !!next && next.transition === "blur", blurSec: T };
}

/** One scene, visuals only, starting at t=0. Used for cached per-scene renders (ffmpeg adds the cross-fade). */
export function buildSceneDoc(
  project: Project,
  index: number,
  opts: { fps: number; transitionSec: number; assetUrl: (id: string) => string | null; include?: (absFile: string) => string },
) {
  const scene = project.scenes[index];
  const isLast = index === project.scenes.length - 1;
  const f = renderScene(
    project,
    scene,
    {
      start: 0,
      isLast,
      T: 0,
      outSec: index + 1 < project.scenes.length ? transitionInSec(project, index + 1, opts.transitionSec) : 0,
      inT: null,
      outT: null,
      exit: opts.transitionSec === 0 || isLast,
      z: 1,
      index,
      ...blurFlags(project, index, opts.transitionSec),
    },
    opts.assetUrl,
    opts.include,
  );
  return doc(project, f.html, f.css, scene.duration, { fps: opts.fps });
}

export const WHOOSH_SEC = 0.75;

/** Whoosh sound cues: one per swoosh/zoom cut, peaking mid-transition. Shared by preview and export. */
export function whooshCues(project: Project, T: number) {
  if (T <= 0) return [];
  const tl = filmTimeline(project, T);
  return project.scenes
    .map((s, i) => ({ s, i }))
    .filter(({ s, i }) => i > 0 && TRANSITIONS[s.transition].sfx)
    .map(({ i }) => ({ sceneIndex: i, at: Math.max(0, tl[i].start + transitionInSec(project, i, T) / 2 - WHOOSH_SEC / 2) }));
}
